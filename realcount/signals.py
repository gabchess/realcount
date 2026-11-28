"""Pure, deterministic observations and heuristic scores. No fixture labels or I/O."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from typing import Literal, Mapping

from .values import digest

SCORING_VERSION = "follower-tiers-v2"
MANAGED_BY = "realcount.signals"
THRESHOLD = 2
MIN_DIMENSIONS = 2
LEXICON = ("giveaway", "dm for promo", "crypto signals", "onlyfans")
Tier = Literal["protected", "ring", "low_signal", "dormant", "healthy"]


@dataclass(frozen=True)
class Signal:
    code: str
    label: str
    explain: str
    dimension: str


SIGNALS = (
    Signal("dormant_90d", "Last post older than 90 days", "Observed last post is strictly older than 90 days.", "activity"),
    Signal("never_posted", "Never posted", "Observed post count is zero; takes precedence over last-post age.", "activity"),
    Signal("default_avatar", "No profile photo", "Observed default_avatar is the boolean true.", "avatar"),
    Signal("empty_bio", "Empty bio", "Observed bio is a blank string after trimming whitespace.", "bio"),
    Signal("spam_bio", "Promo-style bio", "Bio contains a lexicon phrase; this says nothing about intent or policy compliance.", "bio"),
    Signal("digit_handle", "Letters followed by 6+ digits", "Observed handle matches ASCII letters followed by at least six digits.", "handle"),
    Signal("follow_farm", "High following-to-follower ratio", "Following > 2000 with followers < 50, or following/followers > 40.", "follow_counts"),
    Signal("brand_new", "Account younger than 30 days", "Observed account age is nonnegative and strictly less than 30 days.", "age"),
    Signal("ring_member", "Part of a look-alike group", "Verified membership in a computed group of at least five followers.", "structure"),
)
BY_CODE = {signal.code: signal for signal in SIGNALS}


@dataclass(frozen=True)
class Observation:
    id: str
    username: object = None
    bio: object = None
    created_at: object = None
    followers: object = None
    following: object = None
    posts: object = None
    default_avatar: object = None
    last_post_at: object = None
    protection: tuple[str, ...] = ()
    memberships: tuple[str, ...] = ()

    @classmethod
    def from_properties(cls, properties: Mapping[str, object],
                        protection: tuple[str, ...] = (), memberships: tuple[str, ...] = ()) -> "Observation":
        identity = properties.get("id")
        if not isinstance(identity, str) or not identity:
            raise ValueError("Every follower must have a nonempty string id.")
        fields = ("username", "bio", "created_at", "followers", "following",
                  "posts", "default_avatar", "last_post_at")
        return cls(identity, **{name: properties.get(name) for name in fields},
                   protection=tuple(sorted(protection)), memberships=tuple(sorted(memberships)))


@dataclass(frozen=True)
class Flag:
    code: str
    weight: int
    evidence: dict[str, object]


@dataclass(frozen=True)
class ScoredAccount:
    observation: Observation
    flags: tuple[Flag, ...]
    score: int
    dimensions: tuple[str, ...]
    tier: Tier
    activity: Literal["known", "unknown"]


_HOUR = r"(?:[01][0-9]|2[0-3])"
_MINUTE_OR_SECOND = r"[0-5][0-9]"
_CLOCK = rf"{_HOUR}(?::?{_MINUTE_OR_SECOND}(?::?{_MINUTE_OR_SECOND}(?:[.,][0-9]{{1,6}})?)?)?"
_ISO_TIME = re.compile(rf"{_CLOCK}(?:Z|(?P<sign>[+-])(?P<offset>{_CLOCK}))")


def timestamp(value: object) -> datetime | None:
    """Parse timezone-aware ISO observations without discarding fractional digits."""
    if not isinstance(value, str):
        return None
    clock = _ISO_TIME.fullmatch(value.partition("T")[2])
    if clock is None:
        return None
    try:
        # Apply fractional offset seconds explicitly across supported Python versions.
        offset = timedelta()
        if fraction := (clock["offset"] or "").replace(",", ".").partition(".")[2]:
            micros = int(fraction.ljust(6, "0"))
            offset = timedelta(microseconds=micros if clock["sign"] == "+" else -micros)
            value = value[:-(len(fraction) + 1)]
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(timezone.utc) - offset
    except (ValueError, OverflowError):
        return None


def as_of_time(value: object) -> datetime:
    parsed = timestamp(value)
    if parsed is None:
        raise ValueError("DemoMeta.reference_time must be a timezone-aware ISO datetime.")
    return parsed


def metric(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def score_account(account: Observation, as_of: datetime) -> ScoredAccount:
    if as_of.tzinfo is None:
        raise ValueError("as_of must include a timezone.")
    flags: list[Flag] = []

    def flag(code: str, **evidence: object) -> None:
        flags.append(Flag(code, 1, evidence))

    posts = metric(account.posts)
    created = timestamp(account.created_at)
    last = timestamp(account.last_post_at)
    valid_last = last is not None and last <= as_of and (
        created is None or (created <= last and created <= as_of))
    if posts == 0:
        flag("never_posted", posts=account.posts)
    elif valid_last and as_of - last > timedelta(days=90):
        flag("dormant_90d", last_post_at=account.last_post_at,
             as_of=as_of.isoformat(), age_days=(as_of - last).total_seconds() / 86400)
    activity: Literal["known", "unknown"] = "known" if posts == 0 or valid_last else "unknown"
    if account.default_avatar is True:
        flag("default_avatar", default_avatar=True)
    if isinstance(account.bio, str):
        if not account.bio.strip():
            flag("empty_bio", bio=account.bio)
        matches = [phrase for phrase in LEXICON
                   if re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", account.bio.casefold())]
        if matches:
            flag("spam_bio", bio=account.bio, matched_phrases=matches)
    if isinstance(account.username, str) and re.fullmatch(r"[A-Za-z]+[0-9]{6,}", account.username):
        flag("digit_handle", username=account.username, pattern="[A-Za-z]+[0-9]{6,}")
    followers, following = metric(account.followers), metric(account.following)
    if followers is not None and following is not None:
        ratio = following / followers if followers else None
        if (following > 2000 and followers < 50) or (ratio is not None and ratio > 40):
            flag("follow_farm", followers=followers, following=following, ratio=ratio,
                 ratio_status="defined" if followers else "undefined: zero followers")
    if created is not None and timedelta(0) <= as_of - created < timedelta(days=30):
        flag("brand_new", created_at=account.created_at, as_of=as_of.isoformat(),
             age_days=(as_of - created).total_seconds() / 86400)
    dimensions = tuple(sorted({BY_CODE[item.code].dimension for item in flags}))
    score = sum(item.weight for item in flags)
    tier: Tier = "healthy"
    if account.protection:
        tier = "protected"
    elif account.memberships:
        tier = "ring"
    elif score >= THRESHOLD and len(dimensions) >= MIN_DIMENSIONS:
        tier = "low_signal"
    elif dimensions == ("activity",):
        tier = "dormant"
    if account.memberships:
        flags.append(Flag("ring_member", 0, {"rings": list(account.memberships),
                                             "path": "(Account)-[:MEMBER_OF]->(Ring)"}))
    return ScoredAccount(account, tuple(flags), score, dimensions, tier, activity)


def analysis_metadata(accounts: tuple[ScoredAccount, ...], reference_time: str) -> dict[str, object]:
    return {"id": MANAGED_BY, "managed_by": MANAGED_BY, "version": SCORING_VERSION,
            "as_of": reference_time, "threshold": THRESHOLD, "min_dimensions": MIN_DIMENSIONS,
            "denominator": len(accounts), "input_digest": digest([a.observation for a in accounts]),
            "result_digest": digest(accounts)}
