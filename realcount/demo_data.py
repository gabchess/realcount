"""Pure fixtures. Ground truth describes planted inputs, never analysis results."""

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import random
from typing import Literal

DEFAULT_SEED = 20261128
REFERENCE_TIME = "2026-11-28T12:00:00Z"
SOURCE = "realcount.synthetic.v1"
SCHEMA_VERSION = 1
FOLLOWER_COUNT = 2000
FixtureKind = Literal["dormant", "low_signal_single", "planted_group", "active"]


@dataclass(frozen=True)
class Account:
    id: str
    username: str
    name: str
    bio: str
    created_at: str
    followers: int
    following: int
    posts: int
    listed: int
    default_avatar: bool
    verified: bool
    protected: bool
    last_post_at: str | None
    last_post_status: str
    avatar: str
    cohort: str
    wave: str
    pattern: str | None
    template: str | None
    fixture_kind: FixtureKind
    planted_group: str | None
    engaged: bool
    suspicious_looking_fan: bool
    mutual: bool
    allowlisted: bool
    synthetic: bool = True
    provenance: str = SOURCE


@dataclass(frozen=True)
class Post:
    id: str
    text: str
    created_at: str
    synthetic: bool = True
    provenance: str = SOURCE


@dataclass(frozen=True)
class Engagement:
    account_id: str
    post_id: str
    kind: str
    at: str
    synthetic: bool = True
    provenance: str = SOURCE


@dataclass(frozen=True)
class DemoData:
    seed: int
    reference_time: str
    accounts: tuple[Account, ...]
    posts: tuple[Post, ...]
    engagements: tuple[Engagement, ...]
    previous_snapshot_at: str

    @property
    def digest(self) -> str:
        encoded = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @property
    def composition(self) -> dict[str, int]:
        return dict(sorted(Counter(a.fixture_kind for a in self.accounts).items()))


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def make_demo(seed: int = DEFAULT_SEED) -> DemoData:
    """Generate exactly 2,000 accounts using a local RNG and frozen UTC clock."""
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2**63 - 1:
        raise ValueError("seed must be an integer from 0 to 9223372036854775807")
    rng = random.Random(seed)
    reference = datetime.fromisoformat(REFERENCE_TIME.replace("Z", "+00:00"))
    accounts: list[Account] = []
    for number in range(1, FOLLOWER_COUNT + 1):
        identity = f"synthetic-{number:04d}"
        group = (
            "avatar_group" if 461 <= number <= 500 else
            "bio_group" if 501 <= number <= 525 else
            "ratio_group" if 526 <= number <= 540 else None
        )
        kind: FixtureKind = (
            "dormant" if number <= 300 else
            "low_signal_single" if number <= 460 else
            "planted_group" if group else "active"
        )
        suspicious_fan = 461 <= number <= 465
        engaged = suspicious_fan or 541 <= number <= 595
        created = reference - timedelta(days=rng.randint(400, 3000))
        last_post = reference - timedelta(days=rng.randint(1, 30))
        followers, following = rng.randint(100, 5000), rng.randint(50, 900)
        bio = f"Synthetic profile {number:04d}. Example interest {number % 23}."
        avatar = f"synthetic-avatar-{number:04d}"
        wave = f"synthetic-observation-{number:04d}"
        pattern = template = None
        default_avatar = False
        if kind == "dormant":
            last_post = reference - timedelta(days=rng.randint(91, 365))
        elif kind == "low_signal_single":
            followers, following = rng.randint(1, 20), rng.randint(2500, 6000)
            bio = ""
            if number <= 320:
                last_post = None  # Missing data is not an inactivity observation.
        elif group:
            group_offset = {"avatar_group": 0, "bio_group": 7, "ratio_group": 14}[group]
            created = datetime(2026, 10, 5, 12, tzinfo=timezone.utc) + timedelta(days=group_offset)
            wave = f"synthetic-wave-{group}"
            if group == "avatar_group":
                avatar, default_avatar = "synthetic-default-avatar", True
                pattern, bio = "synthetic-digit-handle", ""
                followers, following = rng.randint(1, 9), rng.randint(3000, 6000)
            elif group == "bio_group":
                template = "synthetic-promo-bio"
                bio = "Synthetic promo fixture: crypto giveaway. No real offer."
            else:
                followers, following = rng.randint(1, 9), rng.randint(4000, 8000)
        week = created.date() - timedelta(days=created.weekday())
        accounts.append(Account(
            id=identity,
            username=f"synthetic{number:08d}" if group == "avatar_group" else f"synthetic_{number:04d}",
            name=f"Synthetic account {number:04d}",
            bio=bio, created_at=_iso(created), followers=followers, following=following,
            posts=rng.randint(10, 2000), listed=rng.randint(0, 15),
            default_avatar=default_avatar, verified=616 <= number <= 627,
            protected=number in {700, 701},
            last_post_at=_iso(last_post) if last_post else None,
            last_post_status="observed" if last_post else "unknown",
            avatar=avatar, cohort=week.isoformat(), wave=wave, pattern=pattern,
            template=template, fixture_kind=kind, planted_group=group, engaged=engaged,
            suspicious_looking_fan=suspicious_fan, mutual=596 <= number <= 615,
            allowlisted=number == 466 or 628 <= number <= 634,
        ))
    posts = tuple(Post(
        id=f"synthetic-post-{number}", text=f"Synthetic creator post {number}.",
        created_at=_iso(reference - timedelta(days=7 - number)),
    ) for number in range(1, 5))
    engagements = tuple(
        Engagement(account.id, post.id, ("like", "reply", "repost")[index % 3],
                   _iso(reference - timedelta(hours=index + 1)))
        for account in accounts if account.engaged
        for index, post in enumerate(posts)
    )
    return DemoData(seed, REFERENCE_TIME, tuple(accounts), posts, engagements,
                    _iso(reference - timedelta(days=7)))
