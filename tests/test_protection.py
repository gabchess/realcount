import json
import os
import re
import shutil
import subprocess
import sysconfig

import pytest
from typer.testing import CliRunner

from realcount import graph
from realcount.cli import app
from realcount.demo_data import SCHEMA_VERSION, SOURCE


def change(path, query, **params):
    with graph._connect(path, read_only=False) as db:
        db.execute(query, {"tag": {"synthetic": True, "provenance": SOURCE}, **params})


def run(path, command, *args):
    return CliRunner().invoke(app, [command, *args, "--database", str(path)])


def output(path, command, *args):
    result = run(path, command, *args)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.output)


@pytest.fixture
def audit(tmp_path):
    path = tmp_path / "audit.rl"
    change(path, "CREATE (d:DemoMeta) SET d=$tag, d.id=$source, d.schema_version=$version, "
           "d.reference_time='2026-11-28T12:00:00Z' CREATE (m:Me {id:'synthetic-me'}) SET m += $tag "
           "WITH m UNWIND ['a','b','c','d','e'] AS id CREATE (a:Account {id:id,username:id}) "
           "SET a += $tag, a.engaged=true, a.mutual=true, a.allowlisted=true, a.protected=true, "
           "a.verified='true', a.bio='', a.default_avatar=true, a.created_at='2010-01-01T00:00:00Z' "
           "CREATE (a)-[f:FOLLOWS]->(m) SET f=$tag", source=SOURCE, version=SCHEMA_VERSION)
    change(path, "CREATE (v:Avatar {hash:'hash'}) SET v += $tag CREATE (c:Cohort {week:'week'}) "
           "SET c += $tag WITH v,c MATCH (a:Account) CREATE (a)-[h:HAS_AVATAR]->(v), "
           "(a)-[w:CREATED_IN]->(c) SET h=$tag,w=$tag")
    change(path, "MATCH (m:Me),(a:Account {id:'a'}) CREATE (p:Post {id:'old',created_at:'2011-01-01T00:00:00Z'}) "
           "SET p += $tag CREATE (m)-[w:AUTHORED]->(p),(a)-[e:ENGAGED]->(p),(m)-[f:FOLLOWS]->(a) "
           "SET w=$tag,e=$tag,e.kind='like',e.at='2011-01-02T00:00:00Z',f=$tag,a.verified=true "
           "CREATE (l:Allowlist {id:'keepers'}) SET l += $tag CREATE (l)-[i:INCLUDES]->(a) SET i=$tag")
    return path


def test_four_graph_rules_protect_one_member_and_preserve_all_flags(audit):
    output(audit, "bios")
    output(audit, "cluster")
    run(audit, "protect")
    output(audit, "score")
    report = output(audit, "report", "--json")
    assert report["tiers"]["protected"]["count"] == 1
    assert report["tiers"]["ring"]["count"] == 4
    assert report["signals"]["ring_member"]["count"] == 5
    before = audit.read_bytes()
    explanation = output(audit, "explain", "@a", "--json")
    assert {p["code"] for p in explanation["protection"]} == {"engaged","verified","mutual","allowlist"}
    assert {f["code"] for f in explanation["flags"]} == {"empty_bio","default_avatar","ring_member"}
    assert len(explanation["memberships"]) == 1 and len(explanation["shared_neighbors"]) == 4
    assert "2011-01-02" in run(audit, "explain", "a").output
    assert output(audit, "protect")["action"] == "unchanged"
    assert audit.read_bytes() == before


@pytest.mark.parametrize(("field","invalid"), [
    ("kind", "click"), ("at", None), ("at", "2027-01-01T00:00:00Z"),
    ("at","2010-06-01T00:00:00Z"), ("at","2009-12-30T00:00:00Z"), ("at",7)])
def test_invalid_events_are_explained_and_never_protect(audit, field, invalid):
    change(audit, f"MATCH ()-[e:ENGAGED]->() SET e.{field}=$value", value=invalid)
    output(audit, "protect")
    output(audit, "score")
    explanation = output(audit, "explain", "a", "--json")
    assert "engaged" not in {p["code"] for p in explanation["protection"]}
    assert any("ENGAGED" in str(m) for m in explanation["missing_evidence"])
    assert not output(audit, "explain", "b", "--json")["protection"]


@pytest.mark.parametrize(("at", "created_field", "created", "qualifies"), [
    ("2026-11-28T12:00:00.000000001Z", None, None, False),
    ("2026-11-28T11:00:00Z", "account_created_at", "2026-11-28T11:00:00.000000001Z", False),
    ("2026-11-28T11:00:00Z", "post_created_at", "2026-11-28T11:00:00,000000001Z", False),
    ("2026-11-28T12:00:00-00:00:00.000000001", None, None, False),
    ("2026-11-28T120000000000001Z", None, None, False),
    ("2026-11-28T120000-000000000000001", None, None, False),
    ("2026-11-28T12:00:00+00:00.2", None, None, False),
    ("2026-11-28T12:00:01+00:60", None, None, False),
    ("2026-11-28T12:00:00-00:00:00.000001", None, None, False),
    ("2026-11-28T12:00:00.000001+00:00:00.000001", None, None, True),
    ("2026-11-28T08:59:59.999999-03:00", "post_created_at", "2026-11-28T11:59:59.999999Z", True),
])
def test_engagement_respects_timestamp_precision(audit, at, created_field, created, qualifies):
    change(audit, "MATCH ()-[e:ENGAGED]->() SET e.at=$at", at=at)
    if created_field:
        label = "Account {id:'a'}" if created_field == "account_created_at" else "Post"
        change(audit, f"MATCH (n:{label}) SET n.created_at=$created", created=created)
    output(audit, "protect")
    output(audit, "score")
    explanation = output(audit, "explain", "a", "--json")
    assert ("engaged" in {r["code"] for r in explanation["protection"]}) is qualifies
    if not qualifies:
        issue = next(m for m in explanation["missing_evidence"] if m["field"] == "ENGAGED")
        assert issue["observed"][created_field or "at"] == (created or at)


def test_changed_or_deleted_proof_refuses_reads_until_repaired(audit):
    output(audit, "protect")
    output(audit, "score")
    for query in ("MATCH ()-[e:ENGAGED]->() SET e.kind='reply'",
                  "MATCH ()-[p:PROTECTED_BY]->(:Rule {code:'engaged'}) SET p.evidence='[]'",
                  "MATCH (m:ProtectionMeta) DELETE m"):
        change(audit, query)
        before = audit.read_bytes()
        for command in (["score"], ["report"], ["explain","@a"]):
            result = run(audit, *command)
            assert result.exit_code == 1 and "realcount protect" in result.output
            assert re.findall(r"realcount (\w+)", result.output) == ["protect", "score"]
            assert "original --database argument" in result.output
        assert before == audit.read_bytes()
        output(audit, "protect")
        output(audit, "score")


def test_ambiguous_username_and_missing_identity_fail_cleanly(audit):
    change(audit, "MATCH (a:Account {id:'b'}) SET a.username='A'")
    output(audit, "protect")
    output(audit, "score")
    assert "ambiguous" in run(audit, "explain", "@a").output.lower()
    assert "no current follower" in run(audit, "explain", "@missing").output.lower()
    assert output(audit, "explain", "b", "--json")["id"] == "b"


def test_duplicate_paths_do_not_truncate_distinct_observations(audit):
    change(audit, "MATCH (a:Account {id:'a'})-[e:ENGAGED]->(p:Post)<-[:AUTHORED]-(m:Me) "
           "CREATE (a)-[dup:ENGAGED]->(p),(m)-[w:AUTHORED]->(p) SET dup=properties(e),w=$tag")
    change(audit, "MATCH (a:Account {id:'a'}),(m:Me) UNWIND $ids AS id CREATE (p:Post {id:id}) "
           "SET p += $tag CREATE (m)-[w:AUTHORED]->(p),(a)-[e:ENGAGED]->(p) "
           "SET w=$tag,e=$tag,e.kind='reply',e.at='2012-01-01T00:00:00Z'", ids=list(range(120)))
    output(audit, "protect")
    output(audit, "score")
    reasons = output(audit, "explain", "a", "--json")["protection"]
    events = next(r["evidence"] for r in reasons if r["code"] == "engaged")
    assert len(events) == 121
    assert {e["post"] for e in events} == {"old", *range(120)}


def test_only_owner_authorship_protects_and_only_current_followers_receive_rules(audit):
    change(audit, "MATCH (:Me)-[w:AUTHORED]->(p:Post) DELETE w CREATE (other:Account {id:'other'}) "
           "SET other += $tag CREATE (other)-[foreign:AUTHORED]->(p) SET foreign=$tag")
    output(audit, "protect")
    output(audit, "score")
    first = output(audit, "explain", "a", "--json")
    assert "engaged" not in {r["code"] for r in first["protection"]}
    assert any("AUTHORED" in issue["reason"] for issue in first["missing_evidence"])
    change(audit, "MATCH (a:Account {id:'a'})-[f:FOLLOWS]->(:Me) DELETE f")
    assert output(audit, "protect")["account_count"] == 0
    with graph._connect(audit) as db:
        assert db.execute("MATCH ()-[p:PROTECTED_BY]->() RETURN count(p) AS n").single()["n"] == 0


def test_external_protection_and_uncomputed_membership(audit):
    change(audit, "MATCH (b:Account {id:'b'}) CREATE (x:Future {code:17}),(r:Ring {id:'outside'}) "
           "SET x += $tag,r += $tag CREATE (b)-[p:PROTECTED_BY]->(x),(b)-[f:MEMBER_OF]->(r) "
           "SET p=$tag,p.note='manual keep',f=$tag,b.username=7")
    output(audit, "protect")
    output(audit, "score")
    record = output(audit, "explain", "b", "--json")
    assert record["tier"] == "protected" and record["protection"][0]["code"] == 17
    assert record["protection"][0]["evidence"]["note"] == "manual keep"
    assert record["username"] == 7 and "@7" in run(audit, "explain", "b").output
    assert record["groups_status"] == "not computed" and not record["memberships"]
    assert {f["code"] for f in record["flags"]} == {"empty_bio", "default_avatar"}
    change(audit, "MATCH (b:Account {id:'b'}) SET b.verified=true")
    output(audit, "protect")
    output(audit, "score")
    assert len(output(audit, "explain", "b", "--json")["protection"]) == 2


def test_protect_rejects_foreign_reference_to_obsolete_record(audit):
    output(audit, "protect")
    change(audit, "MATCH (r:Rule {code:'mutual'}) SET r.code='obsolete' "
           "CREATE (x:Decision) SET x=$tag CREATE (x)-[t:TARGETS]->(r) SET t=$tag")
    result = run(audit, "protect")
    assert result.exit_code == 1 and "external reference" in result.output
    with graph._connect(audit) as db:
        assert db.execute("MATCH (:Decision)-[:TARGETS]->(:Rule {code:'obsolete'}) "
                          "RETURN count(*) AS n").single()["n"] == 1


def test_protect_preserves_annotations_and_identity_after_evidence_changes(audit):
    output(audit, "protect")
    output(audit, "score")
    change(audit, "MATCH (:Account)-[p:PROTECTED_BY]->(r:Rule {code:'engaged'}),(m:ProtectionMeta) "
           "SET p.note='keep-edge', r.note='keep-rule', m.note='keep-meta', r:Reviewed")
    lookup = ("MATCH (:Account)-[p:PROTECTED_BY]->(r:Rule {code:'engaged'}),(m:ProtectionMeta) "
              "RETURN elementId(p) AS edge, elementId(r) AS rule, elementId(m) AS meta, "
              "p.note AS edge_note,r.note AS rule_note,m.note AS meta_note,labels(r) AS labels")
    with graph._connect(audit) as db:
        original = dict(db.execute(lookup).single())
    assert [original[k] for k in ("edge_note", "rule_note", "meta_note")] == ["keep-edge", "keep-rule", "keep-meta"]
    before = audit.read_bytes()
    action = output(audit, "protect")["action"]
    with graph._connect(audit) as db:
        assert dict(db.execute(lookup).single()) == original
    assert action == "unchanged"
    assert output(audit, "score")["action"] == "unchanged"
    assert audit.read_bytes() == before
    change(audit, "MATCH ()-[e:ENGAGED]->() SET e.kind='repost'")
    assert output(audit, "protect")["action"] == "protected"
    with graph._connect(audit) as db:
        assert dict(db.execute(lookup).single()) == original
    output(audit, "score")
    reasons = output(audit, "explain", "a", "--json")["protection"]
    assert next(r for r in reasons if r["code"] == "engaged")["evidence"][0]["kind"] == "repost"
    before = audit.read_bytes()
    assert output(audit, "protect")["action"] == "unchanged"
    assert audit.read_bytes() == before


@pytest.mark.parametrize(("damage", "subject"), [
    ("MATCH ()-[p:PROTECTED_BY]->(:Rule {code:'engaged'}) SET p.note='retain' "
     "WITH p MATCH ()-[e:ENGAGED]->() DELETE e", "PROTECTED_BY"),
    ("MATCH (r:Rule {code:'engaged'}) SET r.code='retired', r.note='retain'", "Rule"),
    ("MATCH (r:Rule {code:'engaged'}) SET r.code='retired', r:Reviewed", "Rule"),
    ("MATCH (m:ProtectionMeta) SET m.note='first' CREATE (other:ProtectionMeta) "
     "SET other=properties(m),other.note='second'", "ProtectionMeta"),
    ("MATCH (a)-[p:PROTECTED_BY]->(r:Rule {code:'engaged'}) SET p.note='first' "
     "CREATE (a)-[q:PROTECTED_BY]->(r) SET q=properties(p),q.note='second'", "PROTECTED_BY"),
])
def test_protect_refuses_to_retire_independent_data_atomically(audit, damage, subject):
    output(audit, "protect")
    change(audit, damage)
    change(audit, "MATCH (a:Account {id:'b'}) SET a.verified=true")
    snapshot = ("MATCH (n) RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS props ORDER BY id",
                "MATCH ()-[r]->() RETURN elementId(r) AS id, properties(r) AS props ORDER BY id")
    with graph._connect(audit) as db:
        before = [[dict(row) for row in db.execute(q)] for q in snapshot]
    result = run(audit, "protect")
    assert result.exit_code == 1 and subject in result.output
    with graph._connect(audit) as db:
        assert [[dict(row) for row in db.execute(q)] for q in snapshot] == before


def test_protect_rollback_after_writes(audit, monkeypatch):
    output(audit, "protect")
    change(audit, "MATCH (a:Account {id:'a'}) SET a.verified=false")
    original = graph._persist_protection
    def fail(*args):
        original(*args)
        raise RuntimeError("test rollback")
    monkeypatch.setattr(graph, "_persist_protection", fail)
    with pytest.raises(RuntimeError, match="test rollback"):
        graph.protect_store(audit)
    with graph._connect(audit) as db:
        assert db.execute("MATCH (:Account)-[:PROTECTED_BY]->(:Rule {code:'verified'}) "
                          "RETURN count(*) AS n").single()["n"] == 1


def test_protect_explicit_text_and_json_formats(audit):
    result = run(audit, "protect", "--text")
    assert result.exit_code == 0 and "1 follower" in result.output
    assert output(audit, "protect", "--json")["reason_count"] == 4


def test_refresh_retains_unaffected_edge_and_checks_typed_endpoints(audit):
    output(audit, "protect")
    output(audit, "score")
    lookup = "MATCH (:Account {id:'a'})-[p:PROTECTED_BY]->(:Rule {code:'mutual'}) RETURN elementId(p) AS id"
    with graph._connect(audit) as db:
        original = db.execute(lookup).single()["id"]
    change(audit, "MATCH (a:Account)-[p:PROTECTED_BY]->(:Rule {code:'engaged'}) "
           "CREATE (r:WrongTarget {code:'engaged'}) SET r += $tag, r.managed_by='realcount.protection' "
           "CREATE (a)-[q:PROTECTED_BY]->(r) SET q=properties(p) DELETE p")
    assert run(audit, "report").exit_code == 1
    output(audit, "protect")
    with graph._connect(audit) as db:
        assert db.execute(lookup).single()["id"] == original
        assert db.execute("MATCH (:Account)-[:PROTECTED_BY]->(:WrongTarget) RETURN count(*) AS n").single()["n"] == 0


def test_unique_owner_and_boolean_badge_required(audit):
    change(audit, "MATCH (a:Account {id:'b'}) SET a.verified=1")
    output(audit, "protect")
    output(audit, "score")
    result = output(audit, "explain", "b", "--json")
    assert type(result["observations"]["verified"]) is int and not result["protection"]
    change(audit, "CREATE (other:Me {id:'second'}) SET other += $tag")
    for command in (["protect"], ["score"], ["explain", "a"]):
        assert "exactly one" in run(audit, *command).output


def test_native_observations_round_trip_without_qualifying_as_strings(audit):
    change(audit, "MATCH (a:Account {id:'a'})-[e:ENGAGED]->() "
           "SET a.username=date('2026-01-01'), e.at=datetime('2026-11-28T11:00:00Z'), "
           "a.bio=[time('01:02:03Z'),time('02:03:04Z')],a.following=duration('P1M2DT3S'),"
           "a.followers=point({x:1,y:2}),a.posts=vector([1,2],2,FLOAT32),"
           "a.last_post_at=datetime('2026-01-01T01:02:03.123456789Z'),a.default_avatar=toFloat('NaN')")
    output(audit, "protect")
    output(audit, "score")
    before = audit.read_bytes()
    account = output(audit, "explain", "a", "--json")
    assert account["username"] == {"$relate": "date", "value": "2026-01-01"}
    values = account["observations"]
    assert [v["value"] for v in values["bio"]] == ["01:02:03+00:00", "02:03:04+00:00"]
    assert values["following"] == {"$relate":"duration", "value":{"months":1,"days":2,"seconds":3,"nanoseconds":0}}
    assert values["followers"] == {"$relate":"point", "value":{"srid":7203,"x":1.0,"y":2.0,"z":None}}
    assert values["posts"] == {"$relate":"vector", "value":{"coordinate_type":"FLOAT32","values":[1.0,2.0]}}
    assert values["last_post_at"]["value"].endswith(".123456789Z")
    assert values["default_avatar"] == {"$relate":"float", "value":"nan"}
    assert "engaged" not in {p["code"] for p in account["protection"]}
    event = next(m for m in account["missing_evidence"] if m["field"] == "ENGAGED")
    assert event["observed"]["at"] == {"$relate": "datetime", "value": "2026-11-28T11:00:00+00:00"}
    assert '"$relate":"datetime"' in run(audit, "explain", "a").output
    assert output(audit, "report", "--json")["tiers"]["protected"]["examples"][0]["username"] == account["username"]
    assert run(audit, "report").exit_code == 0
    assert output(audit, "score")["action"] == "unchanged"
    assert audit.read_bytes() == before


def test_native_profile_value_alone_can_be_scored_and_explained(audit):
    change(audit, "MATCH (a:Account {id:'b'}) SET a.username=date('2026-01-01')")
    output(audit, "protect")
    output(audit, "score")
    assert output(audit, "explain", "b", "--json")["username"] == {"$relate":"date", "value":"2026-01-01"}


def test_wrong_engagement_target_exposes_rejected_observation_and_invalidates_reads(audit):
    change(audit, "MATCH (a:Account {id:'b'}),(v:Avatar),(m:Me) "
           "CREATE (m)-[w:AUTHORED]->(v),(a)-[e:ENGAGED]->(v) "
           "SET w=$tag,e=$tag,e.kind='invalid-kind-observed',e.at='2026-11-28T11:00:00Z'")
    output(audit, "protect")
    output(audit, "score")
    account = output(audit, "explain", "b", "--json")
    assert not account["protection"]
    issue = next(m for m in account["missing_evidence"] if m["field"] == "ENGAGED")
    assert "Post" in issue["reason"]
    assert issue["observed"]["target_labels"] == ["Avatar"]
    assert issue["observed"]["post_node"] and issue["observed"]["kind"] == "invalid-kind-observed"
    change(audit, "MATCH ()-[e:ENGAGED]->(:Avatar) SET e.kind='like'")
    for args in (("report",), ("score",), ("explain","b")):
        result = run(audit, *args)
        assert result.exit_code == 1 and "realcount protect" in result.output
    output(audit, "protect")
    output(audit, "score")
    assert not output(audit, "explain", "b", "--json")["protection"]


def test_score_reconciles_duplicate_and_obsolete_records_preserving_annotations(audit):
    output(audit, "protect")
    output(audit, "score")
    change(audit, "MATCH (s:Signal {code:'ring_member'}),(m:AnalysisMeta) "
           "SET s.note='keep',m.note='keep' CREATE (copy:Signal),(old:Signal),(extra:AnalysisMeta) "
           "SET copy=$tag,copy.managed_by=s.managed_by,copy.code=s.code,"
           "old=$tag,old.managed_by=s.managed_by,old.code='retired',extra=$tag,extra.managed_by=m.managed_by")
    assert output(audit, "score")["action"] == "scored"
    with graph._connect(audit) as db:
        assert db.execute("MATCH (s:Signal {code:'ring_member'}) RETURN s.note AS note").single()["note"] == "keep"
        assert db.execute("MATCH (m:AnalysisMeta) RETURN m.note AS note").single()["note"] == "keep"
        assert db.execute("MATCH (s:Signal {code:'retired'}) RETURN count(s) AS n").single()["n"] == 0
    before = audit.read_bytes()
    assert output(audit, "score")["action"] == "unchanged"
    assert audit.read_bytes() == before


def test_score_refuses_to_discard_external_reference(audit):
    output(audit, "protect")
    output(audit, "score")
    change(audit, "CREATE (s:Signal {code:'retired',managed_by:'realcount.signals'}), (d:Decision) "
           "SET s += $tag,d=$tag CREATE (d)-[r:TARGETS]->(s) SET r=$tag")
    result = run(audit, "score")
    assert result.exit_code == 1 and "external reference" in result.output
    assert "retired" in result.output
    with graph._connect(audit) as db:
        assert db.execute("MATCH (:Decision)-[:TARGETS]->(:Signal {code:'retired'}) RETURN count(*) AS n").single()["n"] == 1


def test_follow_departure_recovery_commands_target_the_selected_store(audit):
    bundled = graph.DEFAULT_DATABASE.resolve()
    before = bundled.read_bytes()
    local_default = audit.parent / graph.DEFAULT_DATABASE
    local_default.parent.mkdir()
    shutil.copyfile(bundled, local_default)
    audit = audit.rename(audit.parent / 'audit $sample`t.rl')
    for command in ("bios", "cluster", "protect", "score"):
        output(audit, command)
    change(audit, "MATCH (:Account {id:'a'})-[f:FOLLOWS]->(:Me) DELETE f")

    # Exercise the quoting a user typed, through the platform's command shell.
    shell = ["powershell", "-NoProfile", "-NonInteractive", "-Command"] if os.name == "nt" else ["sh", "-c"]
    env = {**os.environ, "PATH": sysconfig.get_path("scripts") + os.pathsep + os.environ["PATH"]}

    def invoke(command):
        line = f"realcount {command} --database 'audit $sample`t.rl'"
        if os.name == "nt":
            line += "\nexit $LASTEXITCODE"
        return subprocess.run([*shell, line], cwd=audit.parent, env=env, capture_output=True, text=True)

    stale = invoke("report")
    assert stale.returncode == 1, stale.stderr
    steps = re.findall(r"realcount (\w+)", stale.stderr)
    assert steps == ["bios", "cluster", "protect", "score"]
    assert "original --database argument" in stale.stderr
    assert audit.name not in stale.stderr.split("realcount bios", 1)[1]
    for step in steps:
        repair = invoke(step)
        assert repair.returncode == 0, repair.stderr
    report = invoke("report --json")
    assert report.returncode == 0, report.stderr
    assert json.loads(report.stdout)["metadata"]["denominator"] == 4
    assert local_default.read_bytes() == before
    assert bundled.read_bytes() == before


def test_missing_store_points_to_demo_on_the_original_database(tmp_path, subtests):
    cli = os.path.join(sysconfig.get_path("scripts"), "realcount.exe" if os.name == "nt" else "realcount")
    help_output = subprocess.run(
        [cli, "--help"], env={**os.environ, "TYPER_USE_RICH": "0"},
        capture_output=True, text=True, check=True,
    ).stdout
    command_section = help_output.partition("\nCommands:\n")[2]
    commands = re.findall(r"^  ([\w-]+)(?: |$)", command_section, re.MULTILINE)
    # Only synthetic store consumers accept a caller-selected .rl path.
    consumers = [command for command in commands if command not in ("demo", "live")]
    assert consumers, f"No store consumers found in realcount --help:\n{help_output}"

    for command in consumers:
        with subtests.test(command=command):
            path = tmp_path / f"missing {command} $sample`t.rl"
            arguments = {"explain": ["a"], "search-bios": ["water"],
                         "approve": ["a", "--review-token", "invalid"]}.get(command, [])
            error = subprocess.run(
                [cli, command, *arguments, "--database", str(path)], capture_output=True, text=True,
            )
            assert error.returncode == 1, error.stderr
            assert f"Database does not exist: {path}." in error.stderr
            assert "realcount demo" in error.stderr and "original --database argument" in error.stderr
            assert path.name not in error.stderr.split("realcount demo", 1)[1]
            assert not path.exists()
