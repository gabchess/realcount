import hashlib
import json
from pathlib import Path
import shutil

import pytest
from typer.testing import CliRunner

from realcount import graph
from realcount.cli import app
from realcount.demo_data import SOURCE
from realcount.graph import AnalysisError, DemoStoreError, build_demo, read_account, read_analysis, score_store
from realcount.report import build_report, render_text


@pytest.fixture(scope="module")
def scored_store(tmp_path_factory):
    path = tmp_path_factory.mktemp("analysis") / "demo.rl"
    build_demo(path)
    graph.protect_store(path)
    assert score_store(path)["action"] == "scored"
    return path


@pytest.fixture
def copy_store(scored_store, tmp_path):
    return Path(shutil.copy2(scored_store, tmp_path / "copy.rl"))


def mutate(path, query, params=None):
    with graph._connect(path, read_only=False) as db:
        db.execute(query, params or {})


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def graph_contents(path):
    with graph._connect(path) as db:
        nodes = [dict(r) for r in db.execute(
            "MATCH (n) RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS properties")]
        edges = [dict(r) for r in db.execute(
            "MATCH (a)-[r]->(b) RETURN elementId(a) AS source, elementId(b) AS target, "
            "type(r) AS kind, properties(r) AS properties")]
    return sorted(json.dumps(r, sort_keys=True) for r in nodes + edges)


def test_round_trip_counts_overlap_and_examples(scored_store):
    accounts, metadata = read_analysis(scored_store)
    report = build_report(accounts, metadata)
    assert metadata["denominator"] == 2000
    assert metadata["as_of"] == "2026-11-28T12:00:00Z"
    assert {k: (g["count"], g["percent"]) for k, g in report["tiers"].items()} == {
        "protected": (100, 5), "ring": (0, 0), "low_signal": (194, 9.7),
        "dormant": (300, 15), "healthy": (1406, 70.3)}
    assert {k: g["count"] for k, g in report["signals"].items()} == {
        "dormant_90d": 300, "never_posted": 0, "default_avatar": 40, "empty_bio": 200,
        "spam_bio": 25, "digit_handle": 40, "follow_farm": 215, "brand_new": 0, "ring_member": 0}
    assert sum(g["count"] for g in report["tiers"].values()) == 2000
    assert sum(g["count"] for g in report["signals"].values()) == 820
    assert report["unknown_activity"]["count"] == 20
    assert report["unknown_activity"]["percent"] == 1
    assert report == build_report(tuple(reversed(accounts)), metadata)
    for group in [*report["tiers"].values(), *report["signals"].values(), report["unknown_activity"]]:
        assert len(group["examples"]) == min(3, group["count"])
        assert [e["username"] for e in group["examples"]] == sorted(e["username"] for e in group["examples"])
    fan = read_account(scored_store, "synthetic-0461")
    flags = [e for e in fan["edges"] if e["kind"] == "FLAGGED"]
    assert len(flags) == 4
    assert all(e["properties"]["synthetic"] is True and e["target"]["provenance"] == SOURCE for e in flags)
    ratio = next(e for e in flags if e["target"]["code"] == "follow_farm")
    evidence = json.loads(ratio["properties"]["evidence"])
    assert evidence["following"] == fan["account"]["following"]
    assert evidence["followers"] == fan["account"]["followers"]
    assert "groups have not been computed" in render_text(report)
    assert report["protection_rules"]["counts"] == {"engaged":60, "mutual":20, "verified":12, "allowlist":8}


def test_idempotence_and_read_only_report_preserve_bytes(copy_store):
    before = file_hash(copy_store)
    assert score_store(copy_store)["action"] == "unchanged"
    assert file_hash(copy_store) == before
    runner = CliRunner()
    result = runner.invoke(app, ["report", "--database", str(copy_store)])
    assert result.exit_code == 0, result.output
    assert "Denominator: 2000" in result.output
    result = runner.invoke(app, ["report", "--json", "--database", str(copy_store)])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["metadata"]["denominator"] == 2000
    assert file_hash(copy_store) == before


def test_report_without_scores_refuses_and_never_writes(tmp_path):
    path = tmp_path / "unscored.rl"
    build_demo(path)
    graph.protect_store(path)
    before = file_hash(path)
    result = CliRunner().invoke(app, ["report", "--database", str(path)])
    assert result.exit_code == 1
    assert "realcount score" in result.output
    assert "original --database argument" in result.output
    assert "realcount protect" not in result.output and "realcount cluster" not in result.output
    assert file_hash(path) == before


@pytest.mark.parametrize("query", [
    "MATCH (a:Account {id:'synthetic-0301'}) SET a.bio = 'changed'",
    "MATCH (a:Account {id:'synthetic-0301'}) SET a.posts = 0",
    "MATCH (a:Account {id:'synthetic-0301'}) SET a.last_post_at = '2026-01-01T00:00:00Z'",
    "MATCH (a:Account {id:'synthetic-0301'}) SET a.followers = 90000",
    "MATCH (a:Account {id:'synthetic-0301'}) SET a.default_avatar = true",
    "MATCH (a:Account {id:'synthetic-0301'}) SET a.created_at = '2026-11-28T00:00:00Z'",
    "MATCH (a:Account {id:'synthetic-0301'}) SET a.username = 'Changed123456'",
    "MATCH (a:Account {id:'synthetic-0301'}) REMOVE a.score",
    "MATCH (a:Account {id:'synthetic-0301'}) SET a.tier = 'healthy'",
    "MATCH (a:Account {id:'synthetic-0301'})-[f:FLAGGED]->() DELETE f",
    "MATCH (a:Account {id:'synthetic-0301'})-[f:FLAGGED]->() SET f.evidence = '{}'",
    "MATCH (a:Account {id:'synthetic-0301'})-[f:FOLLOWS]->(:Me) DELETE f",
    "MATCH (m:DemoMeta) SET m.reference_time = '2026-11-29T12:00:00Z'",
    "MATCH (m:AnalysisMeta) SET m.version = 'old-version'",
    "MATCH (m:AnalysisMeta) SET m.threshold = 3",
    "MATCH (m:AnalysisMeta) SET m.min_dimensions = 1",
    "MATCH (m:AnalysisMeta) SET m.as_of = '2000-01-01T00:00:00Z'",
    "MATCH (s:Signal {code:'spam_bio'}) SET s.label = 'unsupported claim'",
])
def test_stale_or_incomplete_analysis_is_rejected(copy_store, query):
    mutate(copy_store, query)
    before = file_hash(copy_store)
    with pytest.raises(AnalysisError, match="realcount score"):
        read_analysis(copy_store)
    assert file_hash(copy_store) == before
    graph.protect_store(copy_store)
    assert score_store(copy_store)["action"] == "scored"
    read_analysis(copy_store)


def test_clears_obsolete_flags_and_departed_account_fields(copy_store):
    mutate(copy_store, "MATCH (a:Account {id:'synthetic-0301'}) SET a.bio='filled', a.following=10")
    mutate(copy_store, "MATCH (a:Account {id:'synthetic-0461'})-[f:FOLLOWS]->(:Me) DELETE f")
    graph.protect_store(copy_store)
    score_store(copy_store)
    changed = read_account(copy_store, "synthetic-0301")
    assert changed["account"]["score"] == 0
    assert not any(e["kind"] == "FLAGGED" for e in changed["edges"])
    departed = read_account(copy_store, "synthetic-0461")
    assert departed["account"]["bio"] == ""
    assert "score" not in departed["account"]
    assert not any(e["kind"] == "FLAGGED" for e in departed["edges"])
    assert read_analysis(copy_store)[1]["denominator"] == 1999


def test_empty_current_population_does_not_count_historical_accounts(copy_store):
    mutate(copy_store, "MATCH (:Account)-[f:FOLLOWS]->(:Me) DELETE f")
    graph.protect_store(copy_store)
    score_store(copy_store)
    report = build_report(*read_analysis(copy_store))
    assert report["metadata"]["denominator"] == 0
    assert all(g["count"] == g["percent"] == 0 and not g["examples"] for g in report["tiers"].values())
    assert graph.inspect_store(copy_store)["accounts"] == 2000


def test_ground_truth_graph_edits_do_not_invalidate_or_change_scores(copy_store):
    before = build_report(*read_analysis(copy_store))
    mutate(copy_store, "MATCH (a:Account) SET a.fixture_kind='changed', a.planted_group='changed', "
           "a.engaged=false, a.suspicious_looking_fan=false, a.protected=true")
    assert score_store(copy_store)["action"] == "unchanged"
    assert build_report(*read_analysis(copy_store)) == before


def test_existing_graph_protection_wins_and_future_data_survives(copy_store):
    source = {"synthetic": True, "provenance": SOURCE}
    mutate(copy_store, "MATCH (a:Account {id:'synthetic-0467'}) "
           "CREATE (rule:Rule {code:'observed-engagement'}) SET rule += $source "
           "CREATE (a)-[p:PROTECTED_BY]->(rule) SET p = $source "
           "CREATE (ring:Ring {id:'future-ring'}) SET ring += $source "
           "CREATE (a)-[m:MEMBER_OF]->(ring) SET m = $source "
           "CREATE (d:Decision {id:'future-decision'}) SET d += $source "
           "CREATE (action:Action {status:'dry-run'}) SET action += $source "
           "CREATE (d)-[approved:APPROVES]->(action) SET approved = $source "
           "CREATE (action)-[t:TARGETS]->(a) SET t = $source", {"source": source})
    with pytest.raises(AnalysisError):
        read_analysis(copy_store)
    score_store(copy_store)
    account = read_account(copy_store, "synthetic-0467")
    assert account["account"]["tier"] == "protected"
    assert account["account"]["score"] == 4
    assert {"MEMBER_OF", "PROTECTED_BY"} <= {e["kind"] for e in account["edges"]}
    with graph._connect(copy_store) as db:
        assert db.execute("MATCH (:Decision)-[:APPROVES]->(:Action)-[:TARGETS]->(:Account) RETURN count(*) AS n").single()["n"] == 1
    report = build_report(*read_analysis(copy_store))
    assert report["tiers"]["protected"]["count"] == 101
    assert report["tiers"]["protected"]["examples"][0]["observed"]["protection"]


def test_unmanaged_flags_and_unrelated_synthetic_content_survive(copy_store):
    source = {"synthetic": True, "provenance": SOURCE}
    mutate(copy_store, "MATCH (a:Account {id:'synthetic-0301'}) CREATE (s:Signal {code:'future'}) "
           "SET s += $source CREATE (a)-[f:FLAGGED]->(s) SET f = $source "
           "CREATE (n:Unrelated {text:'keep me'}) SET n += $source "
           "SET a.bio = 'now filled'", {"source": source})
    score_store(copy_store)
    assert any(e["target"].get("code") == "future" for e in read_account(copy_store, "synthetic-0301")["edges"])
    with graph._connect(copy_store) as db:
        assert db.execute("MATCH (n:Unrelated) RETURN n.text AS text").single()["text"] == "keep me"


def test_failed_transaction_preserves_previous_analysis_and_raw_inputs(copy_store, monkeypatch):
    mutate(copy_store, "MATCH (a:Account {id:'synthetic-0301'}) SET a.bio='new input'")
    before = graph_contents(copy_store)
    original = graph._persist_analysis

    def fail_after_writes(db, accounts, metadata):
        original(db, accounts, metadata)
        raise RuntimeError("injected failure before commit")

    monkeypatch.setattr(graph, "_persist_analysis", fail_after_writes)
    with pytest.raises(RuntimeError, match="injected failure"):
        score_store(copy_store)
    assert graph_contents(copy_store) == before
    assert read_account(copy_store, "synthetic-0301")["account"]["bio"] == "new input"


def test_scoring_refuses_foreign_nodes_and_preserves_store(copy_store):
    mutate(copy_store, "CREATE (:Unrelated {text:'private'})")
    before = file_hash(copy_store)
    with pytest.raises(DemoStoreError, match="outside the synthetic demo"):
        score_store(copy_store)
    assert file_hash(copy_store) == before


def test_missing_database_and_live_destination_are_never_created(tmp_path):
    for path in (tmp_path / "missing.rl", tmp_path / "data/live/demo.rl"):
        with pytest.raises(DemoStoreError):
            score_store(path)
        assert not path.exists()


def test_demo_command_scores_new_store_and_report_succeeds(tmp_path):
    path = tmp_path / "fresh.rl"
    runner = CliRunner()
    result = runner.invoke(app, ["demo", "--database", str(path)])
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["report", "--database", str(path), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["metadata"]["denominator"] == 2000
