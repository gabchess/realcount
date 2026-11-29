"""Run the published Cypher examples against the bundled synthetic graph."""

import json
import shutil
from pathlib import Path

import pytest
import relate

from realcount import graph

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    path = tmp_path_factory.mktemp("agent") / "demo.rl"
    shutil.copyfile(ROOT / "data" / "realcount-demo.rl", path)
    return path


def run(path, name, **parameters):
    statement = (ROOT / "queries" / f"{name}.cypher").read_text(encoding="utf-8")
    with relate.connect(str(path), read_only=True) as db:
        return list(db.execute(statement, parameters))


def test_audit_scope_and_unknown_activity(demo):
    scope, = run(demo, "audit-scope")
    assert scope == {
        "source": "realcount.synthetic.v1", "audit_time": "2026-11-28T12:00:00Z",
        "owner_id": "synthetic-me", "observed_followers": 2000, "scoring_denominator": 2000,
    }
    tiers = run(demo, "tier-counts")
    assert [(r["tier"], r["followers"], r["unknown_activity"]) for r in tiers] == [
        ("dormant", 300, 0), ("healthy", 1366, 0), ("low_signal", 160, 20),
        ("protected", 100, 0), ("ring", 74, 0),
    ]


def test_computed_group_support_and_member_sample(demo):
    group, = run(demo, "largest-group")
    assert (group["members"], group["qualifying_pairs"]) == (40, 780)
    support = json.loads(group["shared_features"])
    assert {r["relation"]: r["pair_count"] for r in support} == {
        "ARRIVED_IN": 780, "CREATED_IN": 780, "HANDLE_SHAPE": 780, "HAS_AVATAR": 780,
    }
    members = run(demo, "group-members", group_id=group["group_id"])
    assert [r["account_id"] for r in members] == [f"synthetic-{n:04}" for n in range(461, 466)]
    assert run(demo, "group-members", group_id="unknown") == []


def test_flag_weights_preserve_protected_tier_for_exact_id(demo):
    rows = run(demo, "account-flags", account_id="synthetic-0461")
    assert {(r["account_id"], r["profile_score"], r["tier"]) for r in rows} == {
        ("synthetic-0461", 4, "protected")
    }
    assert {r["signal"]: r["weight"] for r in rows} == {
        "default_avatar": 1, "digit_handle": 1, "empty_bio": 1, "follow_farm": 1, "ring_member": 0,
    }
    assert run(demo, "account-flags", account_id="synthetic00000461") == []


def test_engagement_receipts_belong_to_flagged_protected_followers(demo):
    rows = run(demo, "engaged-with-flags")
    assert [r["account_id"] for r in rows] == [f"synthetic-{n:04}" for n in range(461, 466)]
    for row in rows:
        assert (row["tier"], row["reason"]) == ("protected", "engaged")
        events = json.loads(row["observations"])
        assert all(e["id"] == row["account_id"] and e["owner"] == "synthetic-me" for e in events)
        assert {(e["kind"], e["post"]) for e in events} == {
            ("like", "synthetic-post-1"), ("reply", "synthetic-post-2"),
            ("repost", "synthetic-post-3"), ("like", "synthetic-post-4"),
        }


def test_bio_coverage_and_observed_word_pairs(demo):
    summary, = run(demo, "bio-coverage")
    assert (summary["followers"], summary["templates"], summary["memberships"]) == (2000, 1, 25)
    assert json.loads(summary["coverage"]) == {
        "eligible": 1800, "empty": 200, "invalid": 0, "missing": 0, "too_short": 0,
    }
    matches = run(demo, "bio-matches")
    assert [r["account_id"] for r in matches] == [f"synthetic-{n:04}" for n in range(501, 506)]
    assert {(r["shared_pairs"], r["distinct_pairs"], r["similarity"]) for r in matches} == {(7, 7, 1.0)}


def test_simulation_history_is_empty_until_local_approval(demo, tmp_path):
    assert run(demo, "simulation-history") == []
    audit = tmp_path / "review.rl"
    shutil.copyfile(demo, audit)
    page = graph.plan_review(audit, limit=1)
    graph.approve_review(audit, ["synthetic-0001"], page["review_token"])
    graph.execute_review(audit)
    assert run(audit, "simulation-history") == [
        {"step": "block", "status": "simulated_block", "steps": 1},
        {"step": "unblock", "status": "simulated_unblock", "steps": 1},
    ]
