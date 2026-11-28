"""Compute look-alike pairs and biconnected groups from observed graph neighborhoods."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import combinations

from .signals import digest

OWNER = "realcount.clustering"
VERSION = "shared-neighbors-blocks-v1"
MIN_FAMILIES = 2
MIN_GROUP_SIZE = 5
FAMILIES = {
    "HAS_AVATAR": ("Avatar", "hash"),
    "CREATED_IN": ("Cohort", "week"),
    "ARRIVED_IN": ("FollowWave", "window"),
    "HANDLE_SHAPE": ("Pattern", "regex_id"),
    "BIO_TEMPLATE": ("Template", "id"),
}


@dataclass(frozen=True, order=True)
class Feature:
    relation: str
    value: str

    def evidence(self) -> dict[str, str]:
        label, key = FAMILIES[self.relation]
        return {"relation": self.relation, "label": label, "key": key, "value": self.value}


@dataclass(frozen=True, order=True)
class Neighborhood:
    """One physical feature node and the distinct current followers linked to it."""

    feature: Feature
    members: tuple[str, ...]


@dataclass(frozen=True)
class Pair:
    left: str
    right: str
    shared: tuple[Feature, ...]

    @property
    def family_count(self) -> int:
        return len({f.relation for f in self.shared})


@dataclass(frozen=True)
class Ring:
    id: str
    members: tuple[str, ...]
    pair_count: int
    strength: float
    support: tuple[tuple[Feature, int], ...]


@dataclass(frozen=True)
class Analysis:
    denominator: int
    input_digest: str
    pairs: tuple[Pair, ...]
    rings: tuple[Ring, ...]


def _qualifying_pairs(neighbors: list[Neighborhood]) -> tuple[Pair, ...]:
    # Index combinations of actual neighbor nodes. A large cohort alone generates no pairs.
    by_member: dict[str, list[int]] = defaultdict(list)
    for index, node in enumerate(neighbors):
        if len(node.members) >= 2:
            for member in node.members:
                by_member[member].append(index)
    buckets: dict[tuple[int, int], list[str]] = defaultdict(list)
    for member, indices in by_member.items():
        for i, j in combinations(indices, 2):
            if neighbors[i].feature.relation != neighbors[j].feature.relation:
                buckets[i, j].append(member)
    evidence: dict[tuple[str, str], set[Feature]] = defaultdict(set)
    for (i, j), members in buckets.items():
        for pair in combinations(sorted(members), 2):
            evidence[pair].update((neighbors[i].feature, neighbors[j].feature))
    return tuple(Pair(left, right, tuple(sorted(shared)))
                 for (left, right), shared in sorted(evidence.items()))


def _blocks(pairs: tuple[Pair, ...]) -> Iterator[list[Pair]]:
    """Tarjan's edge stack partitions edges at DFS low-link boundaries."""
    adjacency: dict[str, list[tuple[str, Pair]]] = defaultdict(list)
    for pair in pairs:
        adjacency[pair.left].append((pair.right, pair))
        adjacency[pair.right].append((pair.left, pair))
    entered: dict[str, int] = {}
    low: dict[str, int] = {}
    for root in adjacency:
        if root in entered:
            continue
        entered[root] = low[root] = len(entered)
        stack = [(root, iter(adjacency[root]))]
        edges: list[Pair] = []
        while stack:
            current, remaining = stack[-1]
            for other, edge in remaining:
                if other not in entered:
                    edges.append(edge)
                    entered[other] = low[other] = len(entered)
                    stack.append((other, iter(adjacency[other])))
                    break
                parent = stack[-2][0] if len(stack) > 1 else None
                if other != parent and entered[other] < entered[current]:
                    edges.append(edge)
                    low[current] = min(low[current], entered[other])
            else:
                stack.pop()
                if stack:
                    parent = stack[-1][0]
                    low[parent] = min(low[parent], low[current])
                    if low[current] >= entered[parent]:
                        block = []
                        while edges:
                            edge = edges.pop()
                            block.append(edge)
                            if {edge.left, edge.right} == {parent, current}:
                                break
                        yield block


def analyze(followers: Iterable[str], neighborhoods: Iterable[Neighborhood]) -> Analysis:
    ids = set(followers)
    neighbors = sorted(Neighborhood(n.feature, tuple(sorted(ids.intersection(n.members))))
                       for n in neighborhoods)
    pairs = _qualifying_pairs(neighbors)
    groups = []
    for block in _blocks(pairs):
        members = tuple(sorted({member for p in block for member in (p.left, p.right)}))
        if len(members) < MIN_GROUP_SIZE:
            continue
        support = Counter(f for p in block for f in p.shared)
        strength = sum(p.family_count for p in block) / len(block)
        groups.append(Ring("ring-" + digest([VERSION, members]), members, len(block),
                           strength, tuple(sorted(support.items()))))
    inputs = [sorted(ids), [(n.feature.relation, n.feature.value, n.members) for n in neighbors]]
    return Analysis(len(ids), digest(inputs), pairs,
                    tuple(sorted(groups, key=lambda r: (-len(r.members), r.id))))
