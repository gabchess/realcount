"""Exercise simulation consent through the CLI and the selected local store."""

import json
import shutil
from unittest.mock import patch

import pytest
import relate
from typer.testing import CliRunner

from realcount import graph
from realcount.cli import app
from test_ui import change, small_store


def invoke(path, *args):
    return CliRunner().invoke(app, [*args, "--database", str(path)])


def result(path, *args):
    run = invoke(path, *args)
    assert run.exit_code == 0, (run.output, run.exception)
    return json.loads(run.output)


@pytest.fixture
def audit(tmp_path):
    return small_store(tmp_path / "audit.rl", [
        {"id": "@literal", "username": "other", "posts": 0},
        {"id": "b", "username": "literal", "bio": "", "default_avatar": True},
        {"id": "fan", "verified": True, "posts": 0},
        {"id": "ordinary"},
    ])


def test_plan_is_read_only_bounded_and_shows_protection(audit):
    before = audit.read_bytes()
    page = result(audit, "plan", "--max", "2")
    assert [r["id"] for r in page["accounts"]] == ["@literal", "b"]
    assert page["accounts"][1]["activity"] == "unknown"
    second = result(audit, "plan", "--max", "2", "--offset", "2")
    fan, = second["accounts"]
    assert fan["id"] == "fan" and not fan["eligible"]
    assert fan["protection"][0]["rule"]["code"] == "verified"
    assert page["review_token"] != second["review_token"]
    assert invoke(audit, "plan", "--max", "0").exit_code != 0
    assert audit.read_bytes() == before


def history(path):
    with relate.connect(str(path), read_only=True) as db:
        return [dict(r) for r in db.execute(
            "MATCH (d:Decision)-[:APPROVES]->(a:Action)-[:TARGETS]->(t:Account) "
            "RETURN d.by AS actor,d.at AS approved_at,d.owner_id AS owner,a.mode AS mode,"
            "a.kind AS kind,a.step AS step,a.status AS status,t.id AS target ORDER BY target,step")]


def test_approval_and_execution_are_exact_atomic_persistent_and_idempotent(audit):
    page = result(audit, "plan")
    token = page["review_token"]
    for ids in (["@literal", "fan"], ["@literal", "missing"], ["ordinary"], ["literal"]):
        assert invoke(audit, "approve", *ids, "--review-token", token).exit_code != 0
        assert history(audit) == []
    assert result(audit, "execute")["simulated"] == 0
    result(audit, "approve", "@literal", "b", "--review-token", token)
    rows = history(audit)
    assert [(r["target"], r["step"]) for r in rows] == [
        ("@literal", "block"), ("@literal", "unblock"), ("b", "block"), ("b", "unblock")]
    assert all(r["status"] == "approved" and r["mode"] == "dry-run" and r["kind"] == "soft_block"
               and r["owner"] == "synthetic-me" and r["actor"] == "user" and r["approved_at"] for r in rows)
    for option in ("--live", "--confirm"):
        assert invoke(audit, "execute", option).exit_code != 0
        assert history(audit) == rows
    assert result(audit, "execute", "--dry-run") == {"mode": "dry-run", "simulated": 2, "real_removals": 0}
    assert [r["status"] for r in history(audit)] == ["simulated_block", "simulated_unblock"] * 2
    completed = audit.read_bytes()
    assert result(audit, "execute")["simulated"] == 0
    assert audit.read_bytes() == completed
    assert graph.inspect_store(audit)["followers"] == 4


def test_token_and_queue_require_the_same_store_page_and_evidence(audit):
    token = result(audit, "plan", "--max", "1")["review_token"]
    assert invoke(audit, "approve", "b", "--review-token", token).exit_code != 0
    assert invoke(shutil.copy2(audit, audit.with_name("copy.rl")), "approve", "@literal",
                  "--review-token", token).exit_code != 0
    change(audit, "MATCH (m:Me) SET m.username='renamed'")
    assert invoke(audit, "approve", "@literal", "--review-token", token).exit_code != 0
    token = result(audit, "plan")["review_token"]
    result(audit, "approve", "@literal", "--review-token", token)
    change(audit, "MATCH (a:Account {id:'b'}) SET a.name='changed'")
    assert invoke(audit, "execute").exit_code != 0
    assert all(r["status"] == "approved" for r in history(audit))
    token = result(audit, "plan")["review_token"]
    result(audit, "approve", "b", "--review-token", token)
    assert result(audit, "execute")["simulated"] == 1
    assert [r["status"] for r in history(audit)] == ["superseded"] * 2 + ["simulated_block", "simulated_unblock"]


def test_review_requires_visible_exact_selection_and_separate_save(audit):
    from test_ui import dashboard

    at = dashboard(audit)
    at.radio[0].set_value("Review").run()
    assert not at.exception
    assert not any(w.value for w in at.checkbox)
    assert any("verified" in e.value for e in at.text)
    assert history(audit) == []
    at.checkbox[0].check().run()
    assert any(e.value == '["@literal"]' for e in at.text)
    assert not history(audit)
    next(b for b in at.button if b.label == "Reload store").click().run()
    assert not any(w.value for w in at.checkbox)
    at.checkbox[0].check().run()
    change(audit, "MATCH (m:Me) SET m.username='another owner name'")
    next(b for b in at.button if b.label == "Approve selected IDs for simulation").click().run()
    assert not history(audit) and not any(w.value for w in at.checkbox)
    at.checkbox[1].check().run()
    next(b for b in at.button if b.label == "Approve selected IDs for simulation").click().run()
    assert not at.exception
    assert [r["target"] for r in history(audit)] == ["b", "b"]
    next(b for b in at.button if b.label == "Simulate approved queue").click().run()
    assert [r["status"] for r in history(audit)] == ["simulated_block", "simulated_unblock"]


def test_store_rejects_partial_writes_with_two_valid_selections(audit):
    change(audit, "CREATE CONSTRAINT one_per_step FOR (a:Action) REQUIRE a.step IS UNIQUE")
    token = result(audit, "plan")["review_token"]
    assert invoke(audit, "approve", "@literal", "b", "--review-token", token).exit_code != 0
    assert history(audit) == []
    assert result(audit, "plan")["history"] == []
    result(audit, "approve", "@literal", "--review-token", token)
    assert len(history(audit)) == 2


def test_execute_rejects_queue_change_between_preflight_and_writer(audit, monkeypatch):
    from contextlib import contextmanager

    token = result(audit, "plan")["review_token"]
    result(audit, "approve", "@literal", "--review-token", token)
    connect = graph._connect

    @contextmanager
    def changed_before_write(path, *, read_only=True):
        if not read_only:
            # A second reviewer approved a different target after the read-only preflight.
            monkeypatch.setattr(graph, "_connect", connect)
            current = graph.plan_review(path)["review_token"]
            graph.approve_review(path, ["b"], current)
        with connect(path, read_only=read_only) as db:
            yield db

    monkeypatch.setattr(graph, "_connect", changed_before_write)
    assert invoke(audit, "execute").exit_code != 0
    assert [r["status"] for r in history(audit)] == ["approved"] * 4
    assert result(audit, "execute")["simulated"] == 2


@pytest.mark.parametrize("fault_on_read", [1, 2], ids=["preflight", "transaction"])
def test_execute_rejects_entire_queue_with_an_unidentified_endpoint(audit, monkeypatch, fault_on_read):
    token = result(audit, "plan")["review_token"]
    result(audit, "approve", "@literal", "b", "--review-token", token)
    original = history(audit)
    before = audit.read_bytes()
    execute = relate.Connection.execute
    history_reads = 0

    def missing_endpoint_id(db, query, params=None):
        nonlocal history_reads
        cursor = execute(db, query, params)
        if "AS action_node" not in query:
            return cursor
        history_reads += 1
        if history_reads != fault_on_read:
            return cursor
        # Model an incomplete driver record for just one step in the second approval.
        return [{**dict(row), "account_id": None}
                if row["action"]["target_id"] == "b" and row["action"]["step"] == "unblock"
                else row for row in cursor]

    monkeypatch.setattr(relate.Connection, "execute", missing_endpoint_id)
    with patch.object(relate, "connect", wraps=relate.connect) as opens:
        refused = invoke(audit, "execute")
    assert refused.exit_code == 1 and "inconsistent" in refused.output
    assert history(audit) == original
    assert graph.inspect_store(audit)["followers"] == 4
    if fault_on_read == 1:
        assert all(call.kwargs["read_only"] for call in opens.call_args_list)
        assert audit.read_bytes() == before


def test_renamed_account_keeps_its_history_and_requires_fresh_approval(audit):
    token = result(audit, "plan")["review_token"]
    result(audit, "approve", "@literal", "--review-token", token)
    approval, = result(audit, "plan")["history"]
    change(audit, "MATCH (a:Account {id:'@literal'}) SET a.id='renamed'")
    for operation in (graph.bios_store, graph.cluster_store, graph.protect_store, graph.score_store):
        operation(audit)
    page = result(audit, "plan")
    assert page["history"] == [approval] and page["stale_pending"] == 1
    with patch.object(relate, "connect", wraps=relate.connect) as opens:
        refused = invoke(audit, "execute")
    assert refused.exit_code == 1 and "realcount plan" in refused.output
    assert all(call.kwargs["read_only"] for call in opens.call_args_list)
    assert result(audit, "plan")["history"] == [approval]
    result(audit, "approve", "renamed", "--review-token", page["review_token"])
    assert result(audit, "execute")["simulated"] == 1
    old, fresh = result(audit, "plan")["history"]
    assert old["id"] == "@literal" and old["decision_id"] == approval["decision_id"]
    assert {step["status"] for step in old["steps"].values()} == {"superseded"}
    assert fresh["id"] == "renamed" and fresh["steps"]["block"]["status"] == "simulated_block"


def test_unsupported_store_gives_recovery_guidance(audit):
    change(audit, "MATCH (m:DemoMeta) SET m.schema_version='unknown'")
    before = audit.read_bytes()
    error = invoke(audit, "plan")
    assert error.exit_code != 0 and "restore" in error.output.lower()
    assert audit.read_bytes() == before


def test_mutual_and_independent_reasons_preserve_the_approved_history(audit):
    from realcount.demo_data import SOURCE

    token = result(audit, "plan")["review_token"]
    result(audit, "approve", "@literal", "--review-token", token)
    change(audit, "MATCH (m:Me),(a:Account {id:'@literal'}) CREATE (m)-[f:FOLLOWS]->(a),"
           "(a)-[p:PROTECTED_BY]->(r:Note) SET f=$tag,p=$tag,p.note='keep <literal>',r=$tag,r.code='custom'",
           tag={"synthetic": True, "provenance": SOURCE})
    before = history(audit)
    for operation in (graph.bios_store, graph.cluster_store, graph.protect_store, graph.score_store):
        operation(audit)
    assert history(audit) == before
    page = result(audit, "plan")
    row = next(row for row in page["accounts"] if row["id"] == "@literal")
    assert not row["eligible"]
    assert {reason["rule"]["code"] for reason in row["protection"]} == {"mutual", "custom"}
    assert "keep <literal>" in json.dumps(row["protection"])
    assert invoke(audit, "execute").exit_code != 0
    assert invoke(audit, "approve", "@literal", "--review-token", page["review_token"]).exit_code != 0
    assert history(audit) == before
