"""Read-only report presentation for a verified persisted analysis."""

from dataclasses import asdict

from .rings import Analysis
from .signals import BY_CODE, SIGNALS, ScoredAccount

TIERS = {"protected": "Protected by existing graph evidence", "low_signal": "Low-signal",
         "dormant": "Dormant", "healthy": "Healthy / below threshold"}
LIMITS = (
    "One point per signal; low-signal requires 2 points across at least 2 measured attributes.",
    "The transparent heuristic scores have no calibrated confidence or probability interpretation.",
    "Healthy / below threshold means no review-level combination; it does not prove human identity or activity.",
    "Lexicon matches observe phrases, without judging intent or policy violations.",
    "Protection rules are not yet computed. Existing PROTECTED_BY edges take precedence.",
    "Flags provide reasons to inspect. They do not authorize removal.",
)


def _example(account: ScoredAccount) -> dict[str, object]:
    observed = asdict(account.observation)
    return {"id": account.observation.id, "username": account.observation.username,
            "score": account.score, "tier": account.tier, "activity": account.activity,
            "reasons": [{"code": f.code, "label": BY_CODE[f.code].label, "evidence": f.evidence}
                        for f in account.flags], "observed": observed}


def _group_coverage(analysis: Analysis, accounts: list[ScoredAccount]) -> dict:
    groups = []
    covered = set()
    for ring in analysis.rings:
        members = set(ring.members)
        covered.update(members)
        examples = [{"id": a.observation.id, "username": a.observation.username}
                    for a in accounts if a.observation.id in members][:3]
        groups.append({"id": ring.id, "size": len(members), "examples": examples,
                       "pair_count": ring.pair_count, "strength": ring.strength,
                       "features": [{**f.evidence(), "pair_count": n} for f, n in ring.support]})
    return {"group_count": len(groups), "account_count": len(covered),
            "percent": round(100 * len(covered) / len(accounts), 2) if accounts else 0.0,
            "pair_count": len(analysis.pairs), "groups": groups}


def build_report(accounts: tuple[ScoredAccount, ...], metadata: dict[str, object],
                 clusters: Analysis | None = None) -> dict[str, object]:
    ordered = sorted(accounts, key=lambda a: (str(a.observation.username or ""), a.observation.id))
    denominator = len(ordered)

    def group(members: list[ScoredAccount]) -> dict[str, object]:
        return {"count": len(members),
                "percent": round(len(members) * 100 / denominator, 2) if denominator else 0.0,
                "examples": [_example(a) for a in members[:3]]}

    return {"metadata": metadata,
            "tiers": {code: {"label": label, **group([a for a in ordered if a.tier == code])}
                      for code, label in TIERS.items()},
            "signals": {s.code: {"label": s.label, "explain": s.explain,
                                 **group([a for a in ordered if any(f.code == s.code for f in a.flags)])}
                        for s in SIGNALS},
            "unknown_activity": group([a for a in ordered if a.activity == "unknown"]),
            "limits": list(LIMITS), "rings": _group_coverage(clusters, ordered) if clusters else "not computed",
            "protection_rules": "not computed"}


def render_text(report: dict) -> str:
    metadata = report["metadata"]
    lines = ["RealCount synthetic follower report", f"As of: {metadata['as_of']}",
             f"Scoring: {metadata['version']}; threshold: {metadata['threshold']}; "
             f"minimum attributes: {metadata['min_dimensions']}",
             f"Denominator: {metadata['denominator']} current followers of Me", ""]

    def show(label: str, group: dict) -> None:
        lines.append(f"{label}: {group['count']} ({group['percent']:.2f}%)")
        for example in group["examples"]:
            reasons = "; ".join(f"{r['label']}: {r['evidence']}" for r in example["reasons"])
            if example["tier"] == "protected":
                reasons = f"PROTECTED_BY: {example['observed']['protection']}; " + reasons
            if not reasons or example["activity"] == "unknown":
                observed = example["observed"]
                reasons += f"; observed posts={observed['posts']}, last_post_at={observed['last_post_at']}, activity={example['activity']}"
            lines.append(f"  @{example['username'] or example['id']}: {reasons.lstrip('; ')}")

    lines.append("Tiers (mutually exclusive)")
    for group in report["tiers"].values():
        show(group["label"], group)
    lines.extend(["", "Signals (overlap; percentages must not be added)"])
    for group in report["signals"].values():
        show(group["label"], group)
    lines.append("")
    show("Unknown activity coverage", report["unknown_activity"])
    rings = report["rings"]
    if isinstance(rings, dict):
        lines.extend(["", f"Look-alike groups: {rings['group_count']}. "
                      f"{rings['account_count']} distinct followers ({rings['percent']:.2f}%). "
                      "Group membership overlaps the base tiers."])
        for ring in rings["groups"]:
            examples = ", ".join("@" + (a["username"] or a["id"]) for a in ring["examples"])
            lines.append(f"  {ring['id']}: {ring['size']} members, including {examples}.")
            lines.append(f"    {ring['pair_count']} pairs, mean shared families per pair {ring['strength']:.2f}.")
            for feature in ring["features"]:
                lines.append(f"    {feature['relation']} to {feature['label']}.{feature['key']} "
                             f"= {feature['value']} ({feature['pair_count']} pairs)")
        lines.append("FollowWave values identify synthetic observation buckets.")
    else:
        lines.extend(["", "Look-alike groups have not been computed."])
    lines.extend(["", *report["limits"]])
    return "\n".join(lines)
