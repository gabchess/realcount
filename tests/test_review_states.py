"""Render Review states from real synthetic stores and persisted approvals."""

import json
import re

import pytest
import relate

from realcount import graph
from test_ui import change, dashboard, small_store


def button(at, label):
    return next(widget for widget in at.button if widget.label == label)


def review(path):
    before = path.read_bytes()
    at = dashboard(path)
    at.radio[0].set_value("Review").run()
    assert not at.exception and not at.error
    assert path.read_bytes() == before
    return at


def source_and_follows(path):
    with relate.connect(str(path), read_only=True) as db:
        return [[dict(row) for row in db.execute(query)] for query in (
            "MATCH (a) WHERE a:Account OR a:Me "
            "RETURN elementId(a) AS id,properties(a) AS props ORDER BY id",
            "MATCH (a)-[f:FOLLOWS]->(b) RETURN a.id AS source,b.id AS target,"
            "properties(f) AS props ORDER BY source,target",
        )]


@pytest.fixture
def approved_queue(tmp_path):
    path = small_store(tmp_path / "review.rl", [
        {"id": "a", "posts": 0},
        {"id": "b", "bio": "", "default_avatar": True},
    ])
    before = source_and_follows(path)
    page = graph.plan_review(path)
    graph.approve_review(path, ["a", "b"], page["review_token"])
    assert source_and_follows(path) == before
    return path


@pytest.fixture
def stale_queue(approved_queue):
    change(approved_queue, "MATCH (a:Account {id:'a'}) SET a.name='Changed source name'")
    for operation in (graph.bios_store, graph.cluster_store, graph.protect_store, graph.score_store):
        operation(approved_queue)
    page = graph.plan_review(approved_queue)
    assert page["pending"] == 2 and page["stale_pending"] == 2
    return approved_queue


def test_empty_review_does_not_deny_below_threshold_signals(tmp_path):
    path = small_store(tmp_path / "healthy.rl", [{"id": "healthy", "bio": ""}])
    account = graph.explain_account(path, "healthy", exact_id=True)
    assert account["tier"] == "healthy"
    assert [flag["code"] for flag in account["flags"]] == ["empty_bio"]
    assert graph.plan_review(path)["accounts"] == []

    at = review(path)
    assert not at.checkbox
    assert button(at, "Approve selected IDs for simulation").disabled
    assert button(at, "Simulate approved queue").disabled
    assert "No accounts meet the review criteria." in [element.value for element in at.info]


def test_current_approvals_enable_simulation(approved_queue):
    at = review(approved_queue)
    assert "2 accounts approved. Real removals: 0." in [element.value for element in at.text]
    assert not button(at, "Simulate approved queue").disabled
    assert button(at, "Approve selected IDs for simulation").disabled
    assert all(widget.disabled for widget in at.checkbox)
    assert not at.warning


def test_stale_approvals_require_renewal_before_simulation(stale_queue):
    before = source_and_follows(stale_queue)
    at = review(stale_queue)
    warnings = [element.value.lower() for element in at.warning]
    observed = {
        "simulation_disabled": button(at, "Simulate approved queue").disabled,
        "current_approval_count_is_zero": "0 accounts approved. Real removals: 0."
        in [element.value for element in at.text],
        "two_approvals_need_renewal": any(
            re.search(r"\b2\b", warning) and "approval" in warning
            and ("fresh" in warning or "renew" in warning) for warning in warnings),
    }
    assert button(at, "Approve selected IDs for simulation").disabled
    assert all(not widget.disabled for widget in at.checkbox)
    assert source_and_follows(stale_queue) == before
    assert observed == {
        "simulation_disabled": True,
        "current_approval_count_is_zero": True,
        "two_approvals_need_renewal": True,
    }


def test_fresh_approval_retires_stale_history_and_enables_simulation(stale_queue):
    before = source_and_follows(stale_queue)
    at = review(stale_queue)
    at.checkbox[0].check().run()
    assert '["a"]' in [element.value for element in at.text]
    assert not button(at, "Approve selected IDs for simulation").disabled
    button(at, "Approve selected IDs for simulation").click().run()
    assert not at.exception and not at.error
    assert any(re.fullmatch(r"1 accounts? approved\. Real removals: 0\.", element.value)
               for element in at.text)
    assert not button(at, "Simulate approved queue").disabled
    assert not at.warning
    page = graph.plan_review(stale_queue)
    assert page["pending"] == 1 and page["stale_pending"] == 0
    history = json.loads(at.json[0].value)
    assert sorted((entry["id"], entry["steps"]["block"]["status"], entry["steps"]["unblock"]["status"])
                  for entry in history) == [
        ("a", "approved", "approved"),
        ("a", "superseded", "superseded"),
        ("b", "superseded", "superseded"),
    ]
    assert source_and_follows(stale_queue) == before


def test_completed_queue_disables_simulation_and_preserves_source(approved_queue):
    before = source_and_follows(approved_queue)
    at = review(approved_queue)
    button(at, "Simulate approved queue").click().run()
    assert not at.exception and not at.error
    assert "0 accounts approved. Real removals: 0." in [element.value for element in at.text]
    assert button(at, "Simulate approved queue").disabled
    assert button(at, "Approve selected IDs for simulation").disabled
    assert all(widget.disabled for widget in at.checkbox)
    history = json.loads(at.json[0].value)
    assert {entry["id"] for entry in history} == {"a", "b"}
    assert all(entry["steps"]["block"]["status"] == "simulated_block"
               and entry["steps"]["unblock"]["status"] == "simulated_unblock" for entry in history)
    assert source_and_follows(approved_queue) == before
