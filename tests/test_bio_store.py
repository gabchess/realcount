import json
import os
import subprocess
import sysconfig
from pathlib import Path

import pytest
import relate
from typer.testing import CliRunner

from realcount import graph
from realcount.cli import app
from realcount.demo_data import SCHEMA_VERSION, SOURCE


def change(path, query, **params):
    with relate.connect(str(path)) as db:
        db.execute(query, {"tag": {"synthetic": True, "provenance": SOURCE}, **params})


def rows(path, query):
    with relate.connect(str(path), read_only=True) as db:
        return [dict(row) for row in db.execute(query)]


@pytest.fixture
def audit(tmp_path):
    path = tmp_path / "audit.rl"
    change(path, "CREATE (d:DemoMeta),(m:Me) SET d=$tag,d.id=$id,d.schema_version=$schema,"
           "d.reference_time='2026-11-28T12:00:00Z',m=$tag,m.id='synthetic-me'",
           id=SOURCE, schema=SCHEMA_VERSION)
    change(path, "MATCH (m:Me) UNWIND $accounts AS row CREATE (a:Account) SET a=$tag,a += row "
           "CREATE (a)-[f:FOLLOWS]->(m) SET f=$tag", accounts=[
               {"id": "a", "bio": "Ｒio STRAẞE 2026 sea walk", "template": "wrong"},
               {"id": "b", "bio": "rio strasse 2026, SEA WALK!", "template": "other"},
               {"id": "c", "bio": "rio strasse 2027 sea walk", "template": "wrong"},
               {"id": "d", "bio": "  "}, {"id": "e"}, {"id": "f", "bio": 12},
               {"id": "g", "bio": "sea walk"}, {"id": "h", "bio": ""},
           ])
    return path


def invoke(path, *args):
    return CliRunner().invoke(app, [*args, "--database", str(path)])


@pytest.fixture(scope="module")
def bio_consumers():
    cli = Path(sysconfig.get_path("scripts")) / ("realcount.exe" if os.name == "nt" else "realcount")
    help_text = subprocess.run(
        [cli, "--help"], env={**os.environ, "TYPER_USE_RICH": "0"},
        capture_output=True, text=True, check=True,
    ).stdout
    command_section = help_text.partition("\nCommands:\n")[2]
    commands = [line.split()[0] for line in command_section.splitlines() if line.strip()]
    independent = {
        "demo",     # Builds or refreshes the entire demo.
        "inspect",  # Reads raw fixture counts.
        "bios",     # Repairs stale bio evidence.
        "protect",  # Uses protection observations independently of bio evidence.
        "live",     # Uses the authenticated owner's separate store.
    }
    arguments = {"explain": ("a",), "search-bios": ("water",)}
    consumers = [(name, *arguments.get(name, ())) for name in commands if name not in independent]
    assert consumers, f"No bio consumers found in realcount --help:\n{help_text}"
    return consumers


def test_bios_uses_observations_and_preserves_distinct_coverage(audit):
    result = invoke(audit, "bios")
    assert result.exit_code == 0, result.output
    summary = json.loads(result.output)
    assert summary["denominator"] == 8 and summary["threshold"] == 0.8
    assert summary["coverage"] == {"eligible": 3, "empty": 2, "invalid": 1, "missing": 1, "too_short": 1}
    assert rows(audit, "MATCH (a:Account)-[:BIO_TEMPLATE]->(t:Template) "
                "RETURN a.id AS member,t.size AS size ORDER BY member") == [
                    {"member": "a", "size": 2}, {"member": "b", "size": 2}]
    before = audit.read_bytes()
    assert json.loads(invoke(audit, "bios").output)["action"] == "unchanged"
    assert audit.read_bytes() == before


def test_refresh_preserves_annotated_physical_records_and_repairs_duplicates(audit):
    graph.bios_store(audit)
    get_ids = ("MATCH (:Account {id:'a'})-[e:BIO_TEMPLATE]->(t:Template),(m:BioAnalysis) "
               "WHERE e.note='keep' AND t.note='keep' AND m.note='keep' "
               "RETURN elementId(e) AS e,elementId(t) AS t,elementId(m) AS m")
    change(audit, "MATCH (:Account {id:'a'})-[e:BIO_TEMPLATE]->(t),(m:BioAnalysis) "
           "SET e.note='keep',t.note='keep',m.note='keep',e.token_count=0,t.size=400,m.denominator=0")
    original = rows(audit, get_ids)
    change(audit, "MATCH (a:Account {id:'a'})-[e:BIO_TEMPLATE]->(t),(m:BioAnalysis) "
           "CREATE (extra:Template),(copy:BioAnalysis),(a)-[dup:BIO_TEMPLATE]->(t) "
           "SET extra=$tag,extra.managed_by=t.managed_by,extra.id=t.id,copy=$tag,copy.managed_by=m.managed_by,"
           "dup=$tag,dup.managed_by=e.managed_by")
    assert graph.bios_store(audit)["membership_count"] == 2
    assert len(original) == 1 and rows(audit, get_ids) == original
    assert rows(audit, "MATCH (:Account {id:'a'})-[e:BIO_TEMPLATE]->(t:Template),(m:BioAnalysis) "
                "RETURN e.token_count AS tokens,t.size AS members,m.denominator AS followers") == [
                    {"tokens": 5, "members": 2, "followers": 8}]


@pytest.mark.parametrize("annotation", [
    "MATCH (a:Account {id:'a'})-[e:BIO_TEMPLATE]->() SET e.note='keep'",
    "MATCH (t:Template) SET t.note='keep'",
    "MATCH (t:Template) SET t:Reviewed",
    "MATCH (t:Template) CREATE (p:Decision)-[r:TARGETS]->(t) SET p=$tag,r=$tag",
])
def test_obsolete_independent_evidence_refuses_atomically(audit, annotation):
    graph.bios_store(audit)
    change(audit, annotation)
    change(audit, "MATCH (a:Account {id:'a'}) SET a.bio='gone'")
    before = audit.read_bytes()
    result = invoke(audit, "bios")
    assert result.exit_code == 1 and "Cannot retire" in result.output
    assert audit.read_bytes() == before


def test_demo_records_computed_follower_templates_and_reports_coverage(tmp_path):
    path = tmp_path / "demo.rl"
    demo = invoke(path, "demo")
    assert demo.exit_code == 0, demo.output
    assert json.loads(demo.output)["bios"]["membership_count"] == 25
    report = json.loads(invoke(path, "report", "--json").output)
    assert report["bios"]["coverage"]["empty"] == 200
    fan = json.loads(invoke(path, "explain", "synthetic-0501", "--json").output)
    assert fan["bio"]["status"] == "eligible" and len(fan["bio"]["templates"]) == 1
    assert rows(path, "MATCH ()-[e:BIO_TEMPLATE]->(t:Template) RETURN DISTINCT e.managed_by AS e,t.managed_by AS t") == [
        {"e": "realcount.bios", "t": "realcount.bios"}]


@pytest.mark.parametrize("mutation", [
    "MATCH (a:Account {id:'a'}) SET a.bio='edited'",
    "MATCH (a:Account {id:'b'})-[r:FOLLOWS]->() DELETE r",
    "MATCH (a:Account {id:'b'})-[r:BIO_TEMPLATE]->() SET r.normalized='other'",
    "MATCH (t:Template) SET t.min_similarity=0",
    "MATCH (m:BioAnalysis) DELETE m",
])
def test_stale_bio_consumers_report_complete_recovery_without_writes(audit, mutation, bio_consumers):
    for args in (("bios",), ("cluster",), ("protect",), ("score",)):
        assert invoke(audit, *args).exit_code == 0
    review_token = graph.plan_review(audit)["review_token"]
    change(audit, mutation)
    before = audit.read_bytes()
    for args in bio_consumers:
        if args == ("approve",):
            args = (*args, "a", "--review-token", review_token)
        result = invoke(audit, *args)
        assert result.exit_code == 1, result.output
        for command in ("bios", "cluster", "protect", "score"):
            assert f"realcount {command}" in result.output
        assert "original --database argument" in result.output
    assert audit.read_bytes() == before


def test_only_computed_templates_supply_one_family_and_status_is_inspectable(audit):
    change(audit, "CREATE (t:Template {id:'legacy'}) SET t += $tag WITH t MATCH (a:Account) "
           "CREATE (a)-[e:BIO_TEMPLATE]->(t) SET e=$tag")
    graph.bios_store(audit)
    assert graph.cluster_store(audit)["pair_count"] == 0
    graph.protect_store(audit)
    graph.score_store(audit)
    for account, status in (("d", "empty"), ("e", "missing"), ("f", "invalid"), ("g", "too_short")):
        assert graph.explain_account(audit, account)["bio"] == {"status": status, "templates": []}
    assert rows(audit, "MATCH ()-[e:BIO_TEMPLATE]->(:Template {id:'legacy'}) RETURN count(e) AS n") == [{"n": 8}]


def test_fulltext_reopens_filters_before_limit_and_tracks_edits_and_departures(audit):
    change(audit, "UNWIND $ids AS id CREATE (x:Account) SET x=$tag,x.id=id,x.bio='water water water water'",
           ids=[f"outside-{i}" for i in range(20)])
    change(audit, "MATCH (m:Me),(a:Account {id:'c'}) UNWIND [1,2,3] AS i "
           "CREATE (a)-[r:FOLLOWS]->(m) SET r=$tag")
    change(audit, "MATCH (a:Account) WHERE a.id IN ['b','c'] SET a.bio='City water park'")
    graph.bios_store(audit)
    before = audit.read_bytes()
    search = invoke(audit, "search-bios", "water", "--json", "--limit", "1")
    assert search.exit_code == 0, search.output
    hit, = json.loads(search.output)["results"]
    assert hit["id"] == "b" and hit["bio"] == "City water park" and hit["score"] > 0
    assert [r["id"] for r in graph.search_bios(audit, "water", 10)["results"]] == ["b", "c"]
    assert audit.read_bytes() == before
    change(audit, "MATCH (:Account {id:'b'})-[r:FOLLOWS]->() DELETE r")
    change(audit, "MATCH (a:Account {id:'c'}) SET a.bio='Orchard apple'")
    graph.bios_store(audit)
    assert graph.search_bios(audit, "water")["results"] == []
    assert [r["id"] for r in graph.search_bios(audit, "apple")["results"]] == ["c"]
    before = audit.read_bytes()
    for query in ("", "   ", "(apple)"):
        failure = invoke(audit, "search-bios", query)
        assert failure.exit_code == 1 and "query" in failure.output.lower()
    assert audit.read_bytes() == before


def test_missing_and_incompatible_fulltext_index_preserved(audit):
    graph.bios_store(audit)
    change(audit, "DROP INDEX realcount_bio_text")
    before = audit.read_bytes()
    assert invoke(audit, "search-bios", "water").exit_code == 1
    assert audit.read_bytes() == before
    change(audit, "CREATE FULLTEXT INDEX realcount_bio_text FOR (a:Account) ON EACH [a.username]")
    before = audit.read_bytes()
    for args in (("search-bios", "water"), ("bios",)):
        result = invoke(audit, *args)
        assert result.exit_code == 1 and "incompatible" in result.output.lower()
    assert audit.read_bytes() == before


def test_non_string_arrays_cannot_supply_search_results_or_consume_the_limit(audit):
    change(audit, "MATCH (a:Account {id:'f'}) SET a.bio=['pears','pears','pears']")
    change(audit, "MATCH (a:Account {id:'c'}) SET a.bio='a little garden of pears'")
    graph.bios_store(audit)
    hits = graph.search_bios(audit, "pears", limit=1)["results"]
    assert [r["id"] for r in hits] == ["c"]


def test_search_freshness_depends_only_on_current_follower_ids_and_original_bios(audit):
    graph.bios_store(audit)
    change(audit, "MATCH (m:DemoMeta),(a:Account {id:'b'}),(me:Me) "
           "SET m.reference_time='2026-11-29T00:00:00Z',a.username='renamed',a.template='irrelevant' "
           "CREATE (a)-[f:FOLLOWS]->(me) SET f=$tag")
    before = audit.read_bytes()
    assert graph.bios_store(audit)["action"] == "unchanged"
    hits = graph.search_bios(audit, "strasse")["results"]
    assert any(r["id"] == "b" and r["username"] == "renamed" for r in hits)
    assert audit.read_bytes() == before


def test_explaining_a_departure_gives_recovery_before_resolving_the_old_identity(audit):
    graph.bios_store(audit)
    change(audit, "MATCH (:Account {id:'b'})-[f:FOLLOWS]->() DELETE f")
    result = invoke(audit, "explain", "b")
    assert result.exit_code == 1 and "realcount bios" in result.output


def test_duplicate_template_retains_its_annotated_membership_and_endpoint(audit):
    graph.bios_store(audit)
    change(audit, "MATCH (a:Account {id:'a'})-[e:BIO_TEMPLATE]->(t:Template) "
           "CREATE (copy:Template),(a)-[dup:BIO_TEMPLATE]->(copy) "
           "SET copy=properties(t),dup=properties(e),dup.note='keep'")
    snapshot = ("MATCH ()-[e:BIO_TEMPLATE]->(t:Template) WHERE e.note='keep' "
                "RETURN elementId(e) AS edge,elementId(t) AS node")
    before = rows(audit, snapshot)
    assert graph.bios_store(audit)["action"] == "computed"
    assert len(before) == 1 and rows(audit, snapshot) == before


def test_failed_bio_transaction_rolls_back_evidence_and_index(audit, monkeypatch):
    verify = graph._bio_current

    def fail_after_writes(db, demo_meta, meta):
        if demo_meta.get("bio_owner"):
            raise RuntimeError("injected before commit")
        return verify(db, demo_meta, meta)

    with monkeypatch.context() as scoped:
        scoped.setattr(graph, "_bio_current", fail_after_writes)
        with pytest.raises(RuntimeError, match="injected before commit"):
            graph.bios_store(audit)
    assert rows(audit, "MATCH (t:Template) RETURN t.id") == []
    assert rows(audit, "MATCH (m:BioAnalysis) RETURN m.version") == []
    assert all(r["name"] != "realcount_bio_text" for r in rows(audit, "SHOW INDEXES"))
    assert graph.bios_store(audit)["membership_count"] == 2
