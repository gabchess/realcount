"""Show the observations and graph paths for one current follower."""

from dataclasses import asdict
import json

from . import protection, rings
from .report import LIMITS, TIERS
from .signals import ScoredAccount, as_of_time, metric, timestamp
from .values import canonical, display


def _missing(observed: dict, as_of, codes: set) -> list[dict]:
    missing = []
    def note(field: str, reason: str):
        missing.append({"field": field, "observed": observed.get(field), "reason": reason})

    for field in ("posts", "followers", "following"):
        if metric(observed[field]) is None:
            note(field, "No valid nonnegative integer observed.")
    for field in ("username", "bio"):
        if not isinstance(observed[field], str):
            note(field, "No string observed.")
    for field in ("verified", "default_avatar", "private_profile"):
        if type(observed[field]) is not bool:
            note(field, "No boolean observed.")
    created = timestamp(observed["created_at"])
    if created is None or created > as_of:
        note("created_at", "Missing, invalid or future creation timestamp.")
    last = timestamp(observed["last_post_at"])
    if last is None or last > as_of or (created is not None and last < created):
        note("last_post_at", "Missing, invalid, future or pre-creation last-post timestamp.")
    for code, path in (("engaged", "ENGAGED to an owner-authored Post"),
                       ("mutual", "FOLLOWS from the owner"), ("allowlist", "INCLUDES from an Allowlist")):
        if code not in codes:
            missing.append({"field": code, "reason": f"No qualifying {path} path observed."})
    return missing


def build_explanation(account: ScoredAccount, current: dict, scoring: dict, clusters: rings.Analysis | None,
                      view: protection.Protection, extra_flags: list[dict], *, bio: dict | None = None) -> dict:
    observed = {**vars(account.observation), **current}
    del observed["protection"], observed["memberships"]
    identity = account.observation.id
    reasons = []
    for raw in account.observation.protection:
        proof = json.loads(raw)
        edge, rule = proof["edge"], proof["rule"]
        owned = edge.get("managed_by") == protection.OWNER
        reasons.append({"code": rule.get("code"), "source": "computed" if owned else "external",
                        "path": "(Account)-[:PROTECTED_BY]->(target)", "target": rule,
                        "target_labels": proof["labels"], "target_node": proof.get("target"),
                        "evidence": json.loads(edge["evidence"]) if owned else edge,
                        "edge": edge})
    memberships = [{"id": ring.id, "size": len(ring.members), "path": "(Account)-[:MEMBER_OF]->(Ring)"}
                   for ring in clusters.rings if identity in ring.members] if clusters else []
    pairs = [{"peer": p.right if p.left == identity else p.left, "shared": [f.evidence() for f in p.shared],
              "left": p.left, "right": p.right} for p in clusters.pairs
             if identity in (p.left, p.right)] if clusters else []
    missing = _missing(observed, as_of_time(scoring["as_of"]), set(view.reasons.get(identity, {})))
    return {"id": identity, "username": current["username"], "as_of": scoring["as_of"], "tier": account.tier,
            "activity": account.activity, "score": account.score, "observations": observed,
            "bio": bio or {"status": "not computed", "templates": []},
            "flags": [{**asdict(f), "source": "computed"} for f in account.flags]
                     + [{**f, "source": "external"} for f in sorted(extra_flags, key=canonical)],
            "protection": reasons, "memberships": memberships, "shared_neighbors": pairs,
            "groups_status": "computed" if clusters else "not computed", "protection_status": "computed",
            "missing_evidence": missing + view.issues.get(identity, []), "precedence": list(TIERS),
            "limits": list(LIMITS)}


def render_explanation(result: dict) -> str:
    handle = display(result["username"] or result["id"])
    lines = [f"@{handle} ({result['id']}) as of {result['as_of']}", f"Tier: {TIERS[result['tier']]}",
             f"Profile score: {result['score']}. Activity: {result['activity']}.",
             "Tier precedence: " + " > ".join(result["precedence"]),
             f"Observations: {canonical(result['observations'])}", "Protection:"]
    for reason in result["protection"]:
        code = reason["code"]
        lines.append(f"  PROTECTED_BY {display(code)} ({reason['source']})")
        evidence = reason["evidence"]
        if reason["source"] == "external":
            lines.append(f"    Target: {canonical(reason['target'])}. Edge: {canonical(evidence)}")
            continue
        for item in evidence:
            if code == "engaged":
                detail = f"{item['kind']} on post {display(item['post'])} at {item['at']}, authored by {item['owner']}"
            elif code == "mutual":
                detail = f"{item['owner']} follows {item['account']} back"
            elif code == "allowlist":
                detail = f"list {display(item['allowlist'])} includes {item['id']}"
            else:
                detail = "verified = true"
            lines.append(f"    {detail}. Path: {item['path']}")
    if not result["protection"]:
        lines.append("  No qualifying protection observed.")
    lines.append(f"Bio evidence: {result['bio']['status']}.")
    for template in result["bio"]["templates"]:
        lines.append(f"  BIO_TEMPLATE {template['id']}: {template['normalized']}. "
                     f"Least similar variants share {template['intersection']} of {template['union']} word pairs.")
    lines.append("Flags:")
    for flag in result["flags"]:
        lines.append(f"  FLAGGED {display(flag['code'])} (weight {display(flag['weight'])}): {canonical(flag['evidence'])}")
    if not result["flags"]:
        lines.append("  No observed flags.")
    lines.append(f"Look-alike groups: {result['groups_status']}.")
    for ring in result["memberships"]:
        lines.append(f"  MEMBER_OF {ring['id']} ({ring['size']} followers)")
    for pair in result["shared_neighbors"]:
        paths = ", ".join(f"{f['relation']} to {f['label']}.{f['key']} = {f['value']}" for f in pair["shared"])
        lines.append(f"  LOOKS_LIKE {pair['peer']}: {paths}")
    lines.append("Missing or invalid evidence:")
    lines.extend(f"  {m['field']}: {m['reason']} Observed: {canonical(m.get('observed'))}"
                 for m in result["missing_evidence"])
    return "\n".join([*lines, *result["limits"]])
