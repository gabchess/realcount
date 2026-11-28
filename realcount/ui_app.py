"""Inspect a verified synthetic audit and simulate explicitly approved actions."""

import hashlib
import json
from pathlib import Path
import sys

import streamlit as st

from realcount import graph
from realcount.dashboard import pair_dot, read_audit
from realcount.report import TIERS
from realcount.signals import BY_CODE
from realcount.values import display, json_value


def _remember(widget, state):
    st.session_state[state] = st.session_state[widget]
    if state == "group_id":
        st.session_state.account_id = None
        st.session_state.peer_id = None
        st.session_state.origin = "Groups"


def _select(label, options, state, format_func=str):
    """Keep durable selections when Streamlit removes off-view widget state."""
    options = list(options)
    value = st.session_state.get(state)
    if value not in options:
        value = options[0] if options else None
        st.session_state[state] = value
    widget = "_" + state
    st.session_state[widget] = value
    return st.selectbox(label, options, key=widget, format_func=format_func,
                        on_change=_remember, args=(widget, state))


def _go(view):
    st.session_state.view = view


def _open_account(state, origin):
    st.session_state.account_id = st.session_state[state]
    st.session_state.account_choice = st.session_state[state]
    st.session_state.origin = origin
    st.session_state.view = "Account"


def _account_label(account):
    observed = account.observation
    return f"@{display(observed.username or '(username missing)')} | {observed.id} | {TIERS[account.tier]}"


def _overview(audit):
    report = audit.report
    denominator = report["metadata"]["denominator"]
    st.header("Follower tiers")
    st.caption(f"Each follower appears in one tier. Percentages use {denominator:,} current followers.")
    if not denominator:
        st.info("No current followers in this audit. Percentages are zero.")
    rows = [{"Tier": group["label"], "Followers": group["count"], "Percent": group["percent"]}
            for group in report["tiers"].values()]
    for row in rows:
        st.progress(row["Percent"] / 100,
                    text=f"{row['Tier']}: {row['Followers']:,} ({row['Percent']:g}%)")
    st.dataframe(rows, hide_index=True, width="stretch")
    tier = _select("Tier to inspect", TIERS, "tier", TIERS.get)
    examples = report["tiers"][tier]["examples"]
    if examples:
        by_id = {a.observation.id: a for a in audit.accounts}
        choice = _select("Example account", [e["id"] for e in examples], "example_id",
                         lambda identity: _account_label(by_id[identity]))
        example = next(e for e in examples if e["id"] == choice)
        for reason in example["reasons"]:
            st.text(f"{reason['label']}: {display(reason['evidence'])}")
        if not example["reasons"]:
            st.text(f"Profile score: {example['score']}. Activity evidence: {example['activity']}.")
        st.button("Open account", on_click=_open_account, args=("example_id", "Overview"))
    else:
        st.info("No followers in this tier.")
    st.header("Coverage across tiers")
    groups = report["rings"]
    if isinstance(groups, dict):
        st.text(f"Look-alike groups: {groups['account_count']:,} followers ({groups['percent']:g}%), "
                f"across {groups['group_count']} groups.")
        st.caption("Group coverage includes protected members. It overlaps the exclusive tiers above.")
        st.button("Explore groups", on_click=_go, args=("Groups",))
    else:
        st.info("Look-alike groups: not computed.")
    unknown = report["unknown_activity"]
    st.text(f"Unknown activity: {unknown['count']:,} followers ({unknown['percent']:g}%).")
    st.caption("Unknown activity and signals overlap tiers. Their percentages must not be added.")
    with st.expander("Signals across tiers"):
        st.dataframe([{"Signal": s["label"], "Followers": s["count"], "Percent": s["percent"]}
                      for s in report["signals"].values()], hide_index=True, width="stretch")
    with st.expander("How tiers work"):
        for limit in report["limits"]:
            st.text(limit)


def _groups(audit):
    st.header("Look-alike groups")
    clusters = audit.clusters
    if clusters is None:
        st.info("Look-alike groups: not computed.")
        return
    if not clusters.rings:
        st.info("No qualifying look-alike groups in this audit.")
        return
    rings = {ring.id: ring for ring in clusters.rings}
    chosen = _select("Group", rings, "group_id", lambda identity:
                     f"{len(rings[identity].members)} members | {identity}")
    ring = rings[chosen]
    st.text(ring.id)
    st.text(f"{len(ring.members)} members. {ring.pair_count:,} qualifying pairs.")
    st.caption("Shared features do not establish automation, identity or policy violations.")
    st.subheader("Shared feature evidence")
    st.dataframe([{"Relationship": feature.relation, "Observed value": feature.value,
                   "Supporting pairs": count} for feature, count in ring.support],
                 hide_index=True, width="stretch")
    st.caption("Supporting counts refer to pairs. FollowWave values identify synthetic observation buckets.")
    with st.expander("Group method"):
        st.text(f"Mean shared feature families per qualifying pair: {ring.strength:.2f}")
        st.caption("A pair needs at least two shared feature families. Groups survive removal of any one member.")
    st.subheader("Members of this group")
    accounts = {a.observation.id: a for a in audit.accounts}
    _select("Group member", ring.members, "member_id", lambda identity: _account_label(accounts[identity]))
    st.button("Open account", on_click=_open_account, args=("member_id", "Groups"))
    st.dataframe([{"Account ID": identity, "Username": display(accounts[identity].observation.username),
                   "Tier": TIERS[accounts[identity].tier], "Profile score": accounts[identity].score,
                   "Activity": accounts[identity].activity} for identity in ring.members],
                 hide_index=True, width="stretch")


def _show_group(identity):
    st.session_state.group_id = identity
    st.session_state.member_id = st.session_state.account_id
    st.session_state.view = "Groups"


def _account(audit):
    origin = st.session_state.get("origin", "Overview")
    st.button("Back to group" if origin == "Groups" else "Back to overview", on_click=_go, args=(origin,))
    if origin == "Groups" and st.session_state.get("group_id"):
        st.text(f"Group context: {st.session_state.group_id}")
    st.header("Account evidence")
    accounts = {a.observation.id: a for a in audit.accounts}
    if not accounts:
        st.info("No current followers to inspect.")
        return
    # A direct visit offers an explicit choice; it does not silently open a follower.
    _select("Current follower", sorted(accounts), "account_choice", lambda identity: _account_label(accounts[identity]))
    st.button("Inspect selected follower", on_click=_open_account, args=("account_choice", origin))
    result = audit.explanation
    if result is None:
        st.info("Choose a current follower, then inspect its evidence.")
        return
    st.text(f"@{display(result['username'] or '(username missing)')} | {result['id']}")
    st.text(f"Tier: {TIERS[result['tier']]}")
    st.subheader("Protection")
    if result["protection"]:
        st.success("Protected by graph evidence")
        for reason in result["protection"]:
            if reason["source"] == "external":
                st.text("External annotation")
                st.json(json_value({"target": reason["target"], "evidence": reason["evidence"]}), expanded=False)
                continue
            st.text(f"Protection rule: {display(reason['code'])}")
            for event in reason["evidence"]:
                if reason["code"] == "engaged":
                    st.text(f"{event['kind']} on post {display(event['post'])} at {event['at']}; owner {event['owner']}.")
                elif reason["code"] == "mutual":
                    st.text(f"{event['owner']} follows {event['account']} back.")
                elif reason["code"] == "allowlist":
                    st.text(f"Allowlist {display(event['allowlist'])} includes {event['id']}.")
                else:
                    st.text("Observed verified badge: true.")
                st.text(event["path"])
            with st.expander("Protection receipt", expanded=False):
                st.json(json_value(reason), expanded=False)
    else:
        st.text("No qualifying protection observed.")
    st.text(f"Profile score: {result['score']}. Activity evidence: {result['activity']}.")
    st.caption("Profile scores are heuristic points with no calibrated probability interpretation.")
    st.subheader("Observed signals")
    for flag in result["flags"]:
        signal = BY_CODE.get(flag["code"]) if isinstance(flag["code"], str) else None
        label = signal.label if signal else display(flag["code"])
        st.text(f"{label}. Weight: {display(flag['weight'])}. Source: {flag['source']}.")
        with st.expander("Signal observations"):
            st.json(json_value(flag["evidence"]), expanded=False)
    if not result["flags"]:
        st.text("No observed flags.")
    st.subheader("Group membership")
    for membership in result["memberships"]:
        st.text(f"{membership['id']} ({membership['size']} members)")
        st.button("Open this group", key="group_" + membership["id"],
                  on_click=_show_group, args=(membership["id"],))
    if not result["memberships"]:
        st.text("No group membership observed." if result["groups_status"] == "computed" else "Groups: not computed.")
    pairs = {pair["peer"]: pair for pair in result["shared_neighbors"]}
    if pairs:
        peer = _select("Compare shared evidence with", pairs, "peer_id", lambda identity: _account_label(accounts[identity]))
        pair = pairs[peer]
        st.subheader("Shared evidence for this pair")
        st.caption("This view shows one qualifying pair and its shared feature nodes, within the current audit.")
        st.dataframe([{"Account": identity, "Relationship": feature["relation"],
                       "Feature": f"{feature['label']}.{feature['key']}", "Observed value": feature["value"]}
                      for feature in pair["shared"] for identity in (result["id"], peer)],
                     hide_index=True, width="stretch")
        if st.checkbox("Show graph", value=True):
            try:
                st.graphviz_chart(pair_dot(result["id"], pair), width="stretch", height=360)
            except Exception:
                st.info("The graph could not render. The relationship table contains the same evidence.")
        st.caption("Shared features do not establish automation, identity or policy violations.")
    else:
        st.text("No qualifying shared-neighbor pair.")
    with st.expander("Bio evidence"):
        st.text(f"Bio status: {result['bio']['status']}")
        st.text(display(result["observations"]["bio"]))
        st.json(json_value(result["bio"]), expanded=False)
    with st.expander("Profile observations"):
        st.caption("Private profile is a profile observation. Graph protection comes from the receipts above.")
        for field, value in result["observations"].items():
            st.text(f"{field}: {display(value)}")
    st.subheader("Missing or invalid evidence")
    st.text(f"{len(result['missing_evidence'])} missing or invalid observations.")
    with st.expander("Observation details"):
        for missing in result["missing_evidence"]:
            st.text(f"{missing['field']}: {missing['reason']}")
            st.json(json_value(missing), expanded=False)
    with st.expander("Method and limits"):
        for limit in result["limits"]:
            st.text(limit)


def _clear_review():
    st.session_state.review_epoch = st.session_state.get("review_epoch", 0) + 1
    st.session_state.pop("review_cache", None)


def _review_offset(offset):
    st.session_state.review_offset = offset
    _clear_review()


def _load_review(path):
    offset = st.session_state.get("review_offset", 0)
    file = path.stat()
    signature = (str(path.resolve()), file.st_dev, file.st_ino, hashlib.sha256(path.read_bytes()).digest(), offset)
    cached = st.session_state.get("review_cache")
    if cached is None or cached[0] != signature:
        if cached is not None:
            _clear_review()
        page = graph.plan_review(path, limit=25, offset=offset)
        if offset and not page["accounts"]:
            _review_offset(0)
            return _load_review(path)
        st.session_state.review_cache = (signature, page)
    return st.session_state.review_cache[1]


def _review(path, page):
    st.header("Review for simulation")
    st.text(f"Local store: {path}")
    st.caption("Each checkbox selects one account. Before saving, review the IDs under Selected account IDs. "
               "Approval applies only to this offline simulation.")
    if message := st.session_state.pop("review_message", None):
        st.success(message)
    st.text(f"{page['protected']} protected followers excluded. Protection takes precedence over every flag.")
    offset = st.session_state.get("review_offset", 0)
    token = page["review_token"]
    key = f"{st.session_state.get('review_epoch', 0)}:{token}"
    previous, following = st.columns(2)
    previous.button("Previous review page", disabled=offset == 0, on_click=_review_offset,
                    args=(max(0, offset - 25),))
    following.button("Next review page", disabled=offset + 25 >= page["total"],
                     on_click=_review_offset, args=(offset + 25,))
    if page["accounts"]:
        st.caption(f"Showing {offset + 1} to {offset + len(page['accounts'])} of {page['total']}.")
    else:
        st.info("No accounts meet the review criteria.")
    picks = []
    for index, row in enumerate(page["accounts"]):
        st.text(f"{row['id']} | {display(row['username'])} | {TIERS[row['tier']]}")
        st.text(f"Activity: {row['activity']} | Profile score: {row['score']}")
        st.text(f"Simulation: {row['status']}")
        if row["flags"]:
            st.text("Observed signals: " + ", ".join(BY_CODE[f["code"]].label for f in row["flags"]))
        for proof in row["protection"]:
            st.text("Protection: " + display(proof["rule"].get("code", proof["rule"])))
            with st.expander("Protection receipt"):
                st.json(proof, expanded=False)
        if st.checkbox("Select for simulation", key=f"pick:{key}:{index}",
                       disabled=not row["eligible"] or row["status"] != "unselected"):
            picks.append(row["id"])
    st.subheader("Selected account IDs")
    st.text(json.dumps(picks, ensure_ascii=False))
    if page["stale_pending"]:
        renewal = "approval needs" if page["stale_pending"] == 1 else "approvals need"
        st.warning(f"{page['stale_pending']} {renewal} renewal because the evidence changed. "
                   "Review the current evidence and save a fresh selection before simulation. "
                   "Saving supersedes the older stale approvals.")
    save = st.button("Approve selected IDs for simulation", key="save:" + key, disabled=not picks)
    st.subheader("Simulation queue")
    current_approvals = page["pending"] - page["stale_pending"]
    account_label = "account" if current_approvals == 1 else "accounts"
    st.text(f"{current_approvals} {account_label} approved. Real removals: 0.")
    execute = st.button("Simulate approved queue", key="execute:" + key,
                        disabled=not page["pending"] or bool(page["stale_pending"]))
    if save or execute:
        try:
            if save:
                graph.approve_review(path, picks, token)
                message = f"Saved {len(picks)} account approvals for simulation."
            else:
                run = graph.execute_review(path, review_token=token)
                message = f"Simulated block and unblock for {run['simulated']} accounts. Real removals: 0."
        except (graph.DemoStoreError, OSError) as exc:
            st.error("The queue could not be updated. Reload the store and review the accounts again.")
            st.text(str(exc))
            _clear_review()
        else:
            _clear_review()
            st.session_state.review_message = message
            st.rerun()
    if page["history"]:
        with st.expander("Recent decisions and simulated steps"):
            st.caption("Showing the latest 25 decisions. The store retains the full history.")
            st.json(page["history"][-25:], expanded=False)
    with st.expander("Removal options"):
        st.write("For a short list, use Remove this follower on X's website. The account can follow you again.")
        st.write("When you block someone, both follow directions end. Unblocking does not restore either follow. "
                 "Your public posts remain visible to blocked accounts.")
        st.write("Muting changes what you see and leaves both follow directions intact.")
        st.markdown("[Remove a follower](https://help.x.com/en/using-x/following-faqs) · "
                    "[Block endpoint](https://docs.x.com/x-api/users/block-user) · "
                    "[Block and unblock](https://help.x.com/en/using-x/blocking-and-unblocking-accounts) · "
                    "[Mute](https://help.x.com/en/using-x/x-mute)")


def main(path: Path, original_database: str):
    st.set_page_config(page_title="RealCount | Synthetic audit", layout="centered")
    st.title("RealCount")
    st.button("Reload store", on_click=_clear_review, help="Reread the file and clear unsaved choices.")
    with st.expander("Store details"):
        st.text("Original database argument:")
        st.text(original_database)
        st.text("Resolved local file:")
        st.text(str(path))
        st.caption("Browsing reads the local store. Saving approvals and simulating the queue write local history. "
                   "Reload validates the file and clears unsaved selections.")
    try:
        with st.spinner("Reading and checking the local audit..."):
            reviewing = st.session_state.get("view") == "Review"
            if reviewing:
                page = _load_review(path)
                summary = page["audit"]
            else:
                audit = read_audit(path, st.session_state.get("account_id"))
                summary = {"provenance": audit.provenance["provenance"], "as_of": audit.report["metadata"]["as_of"],
                           "followers": audit.report["metadata"]["denominator"]}
    except Exception as exc:
        _clear_review()
        st.error("The audit could not be read. Results are hidden until the store passes validation.")
        st.text(str(exc))
        st.caption("Run recovery commands outside this dashboard. Reuse the original database argument shown above, then reload.")
        st.caption("For an unsupported or unreadable file, restore a supported synthetic store before running realcount ui again.")
        return
    st.badge("Synthetic demo")
    st.text(f"Provenance: {summary['provenance']} (verified synthetic store)")
    st.text(f"Audit reference: {summary['as_of']}")
    st.text(f"{summary['followers']:,} current followers")
    st.session_state.setdefault("view", "Overview")
    if not reviewing and st.session_state.get("account_id") and st.session_state.account_id not in {
            a.observation.id for a in audit.accounts}:
        st.warning("The selected account is absent from the reread store. Choose another current follower.")
        st.session_state.account_id = None
        st.session_state.view = st.session_state.get("origin", "Overview")
    if not reviewing and st.session_state.get("group_id") and st.session_state.group_id not in {
            r.id for r in (audit.clusters.rings if audit.clusters else ())}:
        st.warning("The selected group is absent from the reread store. Choose another group.")
        st.session_state.group_id = None
        st.session_state.view = "Groups"
    st.session_state["_view"] = st.session_state.view
    view = st.radio("View", ["Overview", "Groups", "Account", "Review"], horizontal=True,
                    key="_view", on_change=_remember, args=("_view", "view"))
    st.divider()
    if view == "Overview":
        _overview(audit)
    elif view == "Groups":
        _groups(audit)
    elif view == "Review":
        _review(path, page)
    else:
        _account(audit)


if __name__ == "__main__":
    arguments = json.loads(sys.argv[1])
    main(Path(arguments["database"]), arguments["original_database"])
