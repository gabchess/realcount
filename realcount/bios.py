"""Compare the observed text of current followers' bios."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import re
import struct
import unicodedata

from .values import digest

OWNER = "realcount.bios"
VERSION = "token-bigrams-minhash-v1"
THRESHOLD = 0.8
MIN_TOKENS = 5
STATUSES = ("eligible", "empty", "invalid", "missing", "too_short")


@dataclass(frozen=True)
class Observation:
    status: str
    tokens: tuple[str, ...] = ()


def observe(raw: object) -> Observation:
    if raw is None:
        return Observation("missing")
    if not isinstance(raw, str):
        return Observation("invalid")
    if not raw.strip():
        return Observation("empty")
    normalized = unicodedata.normalize("NFKC", raw).casefold()
    tokens = tuple(re.findall(r"[^\W_]+", normalized))
    return Observation("eligible" if len(tokens) >= MIN_TOKENS else "too_short", tokens)


@dataclass(frozen=True)
class Template:
    id: str
    variants: tuple[str, ...]
    members: tuple[str, ...]
    intersection: int
    union: int


@lru_cache(maxsize=32768)
def _permutations(shingle: str) -> tuple[int, ...]:
    """Rank each shingle independently in 48 deterministic MinHash permutations."""
    return struct.unpack(">48I", hashlib.shake_256(shingle.encode("utf-8")).digest(192))


@lru_cache(maxsize=4096)
def _sketch(variant: str):
    tokens = variant.split()
    shingles = frozenset(" ".join(pair) for pair in zip(tokens, tokens[1:]))
    signature = tuple(map(min, zip(*map(_permutations, shingles))))
    return shingles, tuple(signature[i:i + 4] for i in range(0, len(signature), 4))


def analyze(raw: dict[str, object]) -> tuple[dict, list[Template]]:
    groups = defaultdict(list)
    counts = Counter(dict.fromkeys(STATUSES, 0))
    for member in sorted(raw):
        observation = observe(raw[member])
        counts[observation.status] += 1
        if observation.status == "eligible":
            groups[" ".join(observation.tokens)].append(member)
    templates = []
    buckets = defaultdict(list)
    for variant in sorted(groups):
        shingles, bands = _sketch(variant)
        members = groups[variant]
        if len(members) >= 2:
            size = len(shingles)
            templates.append(Template("bio-" + digest([VERSION, (variant,)]), (variant,), tuple(members), size, size))
        candidates = set()
        for key in enumerate(bands):
            candidates.update(buckets[key])
            buckets[key].append(variant)
        for other in sorted(candidates):
            previous, _ = _sketch(other)
            intersection = len(shingles & previous)
            union = len(shingles) + len(previous) - intersection
            if intersection / union >= THRESHOLD:
                variants = (other, variant)
                members = tuple(sorted(groups[other] + groups[variant]))
                templates.append(Template("bio-" + digest([VERSION, variants]), variants, members, intersection, union))
    return dict(counts), templates
