from dataclasses import asdict, replace
from datetime import timedelta

import pytest

from realcount.demo_data import REFERENCE_TIME, make_demo
from realcount.signals import Observation, as_of_time, score_account

NOW = as_of_time(REFERENCE_TIME)
BASE = Observation("test", "ordinary_name", "An observed bio", "2020-01-01T00:00:00Z",
                   100, 100, 10, False, "2026-11-27T12:00:00Z")


def scored(**updates):
    return score_account(replace(BASE, **updates), NOW)


def codes(account):
    return {f.code for f in account.flags}


@pytest.mark.parametrize("updates,code", [
    ({"last_post_at": "2026-01-01T00:00:00Z"}, "dormant_90d"),
    ({"posts": 0}, "never_posted"),
    ({"default_avatar": True}, "default_avatar"),
    ({"bio": " \t\n"}, "empty_bio"),
    ({"bio": "This example says DM FOR PROMO."}, "spam_bio"),
    ({"username": "Example123456"}, "digit_handle"),
    ({"following": 2001, "followers": 49}, "follow_farm"),
    ({"created_at": "2026-11-28T00:00:00Z", "last_post_at": None}, "brand_new"),
])
def test_each_base_signal_has_observed_evidence(updates, code):
    account = scored(**updates)
    assert codes(account) == {code}
    assert account.score == 1
    assert account.flags[0].evidence
    assert all(value in account.flags[0].evidence.values() for value in updates.values() if value is not None)


@pytest.mark.parametrize("age_seconds,expected", [(90 * 86400 - 1, False), (90 * 86400, False),
                                                (90 * 86400 + 1, True)])
def test_dormant_exact_boundary(age_seconds, expected):
    assert ("dormant_90d" in codes(scored(last_post_at=(NOW - timedelta(seconds=age_seconds)).isoformat()))) == expected


@pytest.mark.parametrize("age_seconds,expected", [(-1, False), (0, True), (30 * 86400 - 1, True),
                                                (30 * 86400, False), (30 * 86400 + 1, False)])
def test_brand_new_exact_boundary(age_seconds, expected):
    result = scored(created_at=(NOW - timedelta(seconds=age_seconds)).isoformat(), last_post_at=None)
    assert ("brand_new" in codes(result)) == expected


@pytest.mark.parametrize("value", [None, "", "bad", "2026-11-29T00:00:00Z", "2026-01-01",
                                  "2026-01-01T00:00:00", 0, True, "2019-01-01T00:00:00Z"])
def test_missing_invalid_future_or_pre_creation_last_post_is_unknown(value):
    result = scored(last_post_at=value)
    assert "dormant_90d" not in codes(result)
    assert result.activity == "unknown"


@pytest.mark.parametrize("value", [None, "", "0", -1, 0.0, False, True, float("nan"), float("inf")])
def test_invalid_metrics_do_not_become_zero_or_ratios(value):
    result = scored(posts=value, followers=value, following=10000, last_post_at=None)
    assert codes(result) == set()
    assert result.activity == "unknown"
    assert "follow_farm" not in codes(scored(followers=10, following=value))


@pytest.mark.parametrize("value", [None, "true", 1, 0, "false", ""])
def test_avatar_status_requires_an_observed_boolean(value):
    assert "default_avatar" not in codes(scored(default_avatar=value))


def test_zero_posts_dominates_date_and_activity_dimension_is_not_double_counted():
    result = scored(posts=0, last_post_at="2026-01-01T00:00:00Z")
    assert codes(result) == {"never_posted"}
    assert result.score == 1
    assert result.dimensions == ("activity",)
    assert result.tier == "dormant"
    assert result.activity == "known"


def test_distinct_attributes_and_tier_precedence():
    assert scored(default_avatar=True).tier == "healthy"
    assert scored(bio="", default_avatar=True).tier == "low_signal"
    assert scored(posts=0, bio="").tier == "low_signal"
    assert scored(posts=0, bio="", protection=("observed rule",)).tier == "protected"
    assert scored(protection=("observed rule",)).tier == "protected"


@pytest.mark.parametrize("following,followers,expected", [(2001, 0, True), (2000, 0, False),
    (0, 0, False), (40, 1, False), (41, 1, True), (2000, 50, False), (2001, 50, True)])
def test_ratio_boundaries_and_zero_denominator(following, followers, expected):
    result = scored(following=following, followers=followers)
    assert ("follow_farm" in codes(result)) == expected
    if expected:
        evidence = result.flags[0].evidence
        assert evidence["ratio"] == (following / followers if followers else None)


def test_missing_bio_is_not_empty_and_phrase_match_does_not_imply_intent():
    assert "empty_bio" not in codes(scored(bio=None))
    assert "spam_bio" not in codes(scored(bio="giveawayish"))
    result = scored(bio="I dislike crypto signals and giveaways.")
    assert result.flags[0].evidence["matched_phrases"] == ["crypto signals"]


def test_ground_truth_and_private_profile_fields_cannot_influence_scoring():
    for fixture in make_demo().accounts:
        raw = asdict(fixture)
        observed = Observation.from_properties(raw)
        changed = {**raw, "fixture_kind": "arbitrary", "planted_group": "other", "engaged": not raw["engaged"],
                   "suspicious_looking_fan": not raw["suspicious_looking_fan"], "protected": True,
                   "verified": True, "mutual": True, "allowlisted": True}
        assert score_account(observed, NOW) == score_account(Observation.from_properties(changed), NOW)


@pytest.mark.parametrize("value", [None, "bad", "2026-11-28", "2026-11-28T00:00:00"])
def test_reference_time_is_required_and_timezone_aware(value):
    with pytest.raises(ValueError, match="timezone-aware"):
        as_of_time(value)


def test_equivalent_timezone_offsets_produce_equal_results():
    assert score_account(BASE, NOW) == score_account(BASE, as_of_time("2026-11-28T09:00:00-03:00"))
