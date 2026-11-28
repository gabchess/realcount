"""Read-only report presentation for a verified persisted analysis."""

from dataclasses import asdict

from .signals import BY_CODE, SIGNALS, ScoredAccount

TIERS = {"protected": "Protected by existing graph evidence", "low_signal": "Low-signal",
         "dormant": "Dormant", "healthy": "Healthy / below threshold"}
LIMITS = (
    "One point per signal; low-signal requires 2 points across at least 2 measured attributes.",
    "The transparent heuristic scores have no calibrated confidence or probability interpretation.",
    "Healthy / below threshold means no review-level combination; it does not prove human identity or activity.",
    "Lexicon matches observe phrases, without judging intent or policy violations.",
    "Rings and protection rules are not yet computed. Existing PROTECTED_BY edges take precedence.",
    "Flags provide reasons to inspect. They do not authorize removal.",
)


def _example(account: ScoredAccount) -> dict[str, object]:
    observed = asdict(account.observation)
    return {"id": account.observation.id, "username": account.observation.username,
            "score": account.score, "tier": account.tier, "activity": account.activity,
            "reasons": [{"code": f.code, "label": BY_CODE[f.code].label, "evidence": f.evidence}
                        for f in account.flags], "observed": observed}


def build_report(accounts: tuple[ScoredAccount, ...], metadata: dict[str, object]) -> dict[str, object]:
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
            "limits": list(LIMITS), "rings": "not computed", "protection_rules": "not computed"}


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
    lines.extend(["", *report["limits"]])
    return "\n".join(lines)
