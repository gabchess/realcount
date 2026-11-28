"""Read-only report presentation for a verified persisted analysis."""

import json

from . import protection
from .rings import Analysis
from .signals import BY_CODE, SIGNALS, ScoredAccount
from .values import display

TIERS = {"protected": "Protected by graph evidence", "ring": "Look-alike group", "low_signal": "Low-signal",
         "dormant": "Dormant", "healthy": "Healthy / below threshold"}
LIMITS = (
    "Each profile signal contributes one point. Low-signal requires 2 points across at least 2 measured attributes.",
    "The ring_member flag records structural evidence with weight zero. Group membership takes precedence over profile scores.",
    "The transparent heuristic scores have no calibrated confidence or probability interpretation.",
    "Healthy / below threshold means no review-level combination; it does not prove human identity or activity.",
    "Lexicon matches observe phrases, without judging intent or policy violations.",
    "Any PROTECTED_BY evidence takes precedence over group membership and profile flags.",
    "Flags provide reasons to inspect. They do not authorize removal.",
)


def _example(account: ScoredAccount) -> dict[str, object]:
    observed = vars(account.observation).copy()
    observed["protection"] = [json.loads(raw)["rule"].get("code") for raw in account.observation.protection]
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
    metadata = metadata.copy()
    bios = metadata.pop("bios", None)
    ordered = sorted(accounts, key=lambda a: (display(a.observation.username or ""), a.observation.id))
    denominator = len(ordered)

    def group(members: list[ScoredAccount]) -> dict[str, object]:
        return {"count": len(members),
                "percent": round(len(members) * 100 / denominator, 2) if denominator else 0.0,
                "examples": [_example(a) for a in members[:3]]}

    rule_counts = dict.fromkeys(protection.RULES, 0)
    for account in ordered:
        codes = set()
        for raw in account.observation.protection:
            proof = json.loads(raw)
            if proof["edge"].get("managed_by") == protection.OWNER:
                codes.add(proof["rule"]["code"])
        for code in codes:
            rule_counts[code] += 1

    return {"metadata": metadata, "bios": bios or "not computed",
            "tiers": {code: {"label": label, **group([a for a in ordered if a.tier == code])}
                      for code, label in TIERS.items()},
            "signals": {s.code: {"label": s.label, "explain": s.explain,
                                 **group([a for a in ordered if any(f.code == s.code for f in a.flags)])}
                        for s in SIGNALS},
            "unknown_activity": group([a for a in ordered if a.activity == "unknown"]),
            "limits": list(LIMITS), "rings": _group_coverage(clusters, ordered) if clusters else "not computed",
            "protection_rules": {"status": "computed", "counts": rule_counts}}


def render_text(report: dict) -> str:
    metadata = report["metadata"]
    lines = ["RealCount synthetic follower report", f"As of: {metadata['as_of']}",
             f"Scoring: {metadata['version']}; threshold: {metadata['threshold']}; "
             f"minimum attributes: {metadata['min_dimensions']}",
             f"Denominator: {metadata['denominator']} current followers of Me", ""]

    def show(label: str, group: dict) -> None:
        lines.append(f"{label}: {group['count']} ({group['percent']:.2f}%)")
        for example in group["examples"]:
            reasons = "; ".join(f"{r['label']}: {display(r['evidence'])}" for r in example["reasons"])
            if example["tier"] == "protected":
                reasons = "PROTECTED_BY: " + ", ".join(map(display, example["observed"]["protection"])) + "; " + reasons
            if not reasons or example["activity"] == "unknown":
                observed = example["observed"]
                reasons += (f"; observed posts={display(observed['posts'])}, "
                            f"last_post_at={display(observed['last_post_at'])}, activity={example['activity']}")
            lines.append(f"  @{display(example['username'] or example['id'])}: {reasons.lstrip('; ')}")

    lines.append("Tiers (mutually exclusive)")
    for group in report["tiers"].values():
        show(group["label"], group)
    lines.extend(["", "Signals (overlap; percentages must not be added)"])
    for group in report["signals"].values():
        show(group["label"], group)
    lines.append("")
    show("Unknown activity coverage", report["unknown_activity"])
    bios = report["bios"]
    if isinstance(bios, dict):
        lines.append(f"Bio templates: {bios['template_count']}. Follower memberships: {bios['membership_count']}.")
        lines.append("Bio coverage: " + ", ".join(f"{status} {count}" for status, count in bios["coverage"].items()))
    rings = report["rings"]
    if isinstance(rings, dict):
        lines.extend(["", f"Look-alike groups: {rings['group_count']}. "
                      f"{rings['account_count']} distinct followers ({rings['percent']:.2f}%). "
                      "Coverage includes protected members."])
        for ring in rings["groups"]:
            examples = ", ".join(f"@{display(a['username'] or a['id'])}" for a in ring["examples"])
            lines.append(f"  {ring['id']}: {ring['size']} members, including {examples}.")
            lines.append(f"    {ring['pair_count']} pairs, mean shared families per pair {ring['strength']:.2f}.")
            for feature in ring["features"]:
                lines.append(f"    {feature['relation']} to {feature['label']}.{feature['key']} "
                             f"= {feature['value']} ({feature['pair_count']} pairs)")
        lines.append("FollowWave values identify synthetic observation buckets.")
    else:
        lines.extend(["", "Look-alike groups have not been computed."])
    lines.append("Protection rules (accounts can qualify for several):")
    for code, count in report["protection_rules"]["counts"].items():
        lines.append(f"  {code}: {count}")
    lines.extend(["", *report["limits"]])
    return "\n".join(lines)
