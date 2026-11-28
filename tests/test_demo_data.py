from collections import Counter
from datetime import datetime
from itertools import combinations
import random

import pytest

from realcount.demo_data import REFERENCE_TIME, SOURCE, make_demo


def test_determinism_and_rng_isolation():
    random.seed(19)
    before = random.getstate()
    first = make_demo()
    assert random.getstate() == before
    assert first == make_demo()
    assert first.digest == make_demo().digest
    assert first.digest != make_demo(7).digest


def test_exact_composition_and_provenance():
    data = make_demo()
    assert len({a.id for a in data.accounts}) == 2000
    assert data.composition == {"active": 1460, "dormant": 300,
                                "low_signal_single": 160, "planted_group": 80}
    assert Counter(a.planted_group for a in data.accounts if a.planted_group) == {
        "avatar_group": 40, "bio_group": 25, "ratio_group": 15,
    }
    assert all(a.synthetic and a.provenance == SOURCE for a in data.accounts)
    assert all(a.name.startswith("Synthetic account ") for a in data.accounts)
    assert all("http" not in a.bio for a in data.accounts)
    assert sum(a.engaged for a in data.accounts) == 60
    assert sum(a.suspicious_looking_fan and a.engaged for a in data.accounts) == 5
    assert len(data.engagements) == 240
    assert sum(a.mutual for a in data.accounts) == 20
    assert sum(a.verified for a in data.accounts) == 12
    assert sum(a.allowlisted for a in data.accounts) == 8


def test_last_post_time_and_unknown_data():
    data = make_demo()
    reference = datetime.fromisoformat(REFERENCE_TIME)
    dormant = [a for a in data.accounts if a.fixture_kind == "dormant"]
    assert all((reference - datetime.fromisoformat(a.last_post_at)).days > 90 for a in dormant)
    unknown = [a for a in data.accounts if a.last_post_at is None]
    assert len(unknown) == 20
    assert all(a.fixture_kind != "dormant" and a.last_post_status == "unknown" for a in unknown)
    assert all(a.created_at <= a.last_post_at for a in data.accounts if a.last_post_at)


def test_shared_features_only_link_members_of_same_planted_group():
    accounts = make_demo().accounts
    features = ("avatar", "cohort", "wave", "pattern", "template")
    shared_pairs = Counter()
    inverted: dict[tuple[str, str], list[int]] = {}
    for i, account in enumerate(accounts):
        for feature in features:
            value = getattr(account, feature)
            if value is not None:
                inverted.setdefault((feature, value), []).append(i)
    for members in inverted.values():
        shared_pairs.update(combinations(members, 2))
    candidates = [(accounts[a], accounts[b]) for (a, b), count in shared_pairs.items() if count >= 2]
    assert len(candidates) == 780 + 300 + 105
    assert all(a.planted_group and a.planted_group == b.planted_group for a, b in candidates)


@pytest.mark.parametrize("seed", [-1, True, "7", 2**63])
def test_seed_is_bounded_integer(seed):
    with pytest.raises(ValueError, match="seed must be"):
        make_demo(seed)
