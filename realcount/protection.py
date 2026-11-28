"""Derive rule evidence from current-follower paths returned by the graph."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from .signals import timestamp
from .values import canonical, digest

OWNER = "realcount.protection"
VERSION = "graph-protection-v2"
RULES = {
    "engaged": "Observed engagement with an owner's post",
    "mutual": "Owner follows this follower",
    "verified": "Account has an observed verified badge",
    "allowlist": "Allowlist includes this follower",
}


@dataclass
class Protection:
    reasons: dict[str, dict[str, list[dict]]]
    issues: dict[str, list[dict]]
    input_digest: str


def _event_issue(row: dict, as_of: datetime) -> str | None:
    if "Post" not in row["target_labels"]:
        return "ENGAGED target must have the Post label."
    if not row["owner_authored"]:
        return "No AUTHORED path from the owner to this Post."
    if row["kind"] not in ("like", "reply", "repost"):
        return "ENGAGED.kind must be like, reply or repost."
    at = timestamp(row["at"])
    if at is None or at > as_of:
        return "ENGAGED.at must be an observed timezone-aware timestamp by the audit date."
    for key in ("post_created_at", "account_created_at"):
        value = row[key]
        if value is not None:
            created = timestamp(value)
            if created is None or created > at:
                return f"ENGAGED.at cannot be verified against {key}."
    return None


def derive(followers: list[dict], events: list[dict], mutuals: list[dict],
           inclusions: list[dict], as_of: datetime) -> Protection:
    reasons = defaultdict(dict)
    issues = defaultdict(list)
    for row in followers:
        if row["verified"] is True:
            reasons[row["id"]]["verified"] = [{"account": row["id"], "verified": True,
                                                "path": "Account.verified"}]
    for row in mutuals:
        reasons[row["id"]]["mutual"] = [{"account": row["id"], "owner": row["owner"],
                                        "path": "(Me)-[:FOLLOWS]->(Account)-[:FOLLOWS]->(Me)"}]
    for row in inclusions:
        reasons[row["id"]].setdefault("allowlist", []).append({
            **row, "path": "(Allowlist)-[:INCLUDES]->(Account)"})
    for row in events:
        issue = _event_issue(row, as_of)
        if issue:
            issues[row["id"]].append({"field": "ENGAGED", "reason": issue, "observed": row})
        else:
            reasons[row["id"]].setdefault("engaged", []).append({
                **row, "path": "(Account)-[:ENGAGED]->(Post)<-[:AUTHORED]-(Me)"})
    return Protection(dict(reasons), dict(issues), digest([
        sorted(map(canonical, rows)) for rows in (followers, events, mutuals, inclusions)]))
