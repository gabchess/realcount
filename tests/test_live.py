import json
import os
from pathlib import Path
import re
import subprocess
import sysconfig
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from realcount.live import Live, Limits, estimate
from realcount.x_api import HTTPS, Response, LiveError
from test_x_api import http_response


class Wire:
    def __init__(self):
        self.owner = "101"
        self.write_owner = self.owner
        self.followers = [{"id": "202", "verified": False, "protected": False},
                          {"id": "203", "verified": False, "protected": False}]
        self.following = []
        self.blocking = []
        self.calls = []
        self.hook = lambda method, url, body: None

    def __call__(self, method, path, headers, body):
        url = urlsplit(path)
        self.calls.append((method, path))
        override = self.hook(method, url, body)
        if override is not None:
            return override
        if url.path == "/2/users/me":
            uid = self.write_owner if headers["Authorization"].endswith("writer") else self.owner
            return response({"data": {"id": uid, "username": "fixture"}})
        if method == "POST":
            self.blocking.append({"id": json.loads(body)["target_user_id"]})
            return response({"data": {"blocking": True}})
        if method == "DELETE":
            self.blocking = [row for row in self.blocking if row["id"] != url.path.split("/")[-1]]
            return response({"data": {"blocking": False}})
        rows = getattr(self, url.path.split("/")[-1])
        query = parse_qs(url.query)
        start = int(query.get("pagination_token", ["0"])[0])
        size = int(query["max_results"][0])
        items = rows[start:start + size]
        meta = {"result_count": len(items)}
        if start + size < len(rows):
            meta["next_token"] = str(start + size)
        return response({"data": items, "meta": meta})


def response(data, status=200, headers=None):
    return Response(status, headers or {}, json.dumps(data).encode())


class Fixture:
    def __init__(self, root):
        self.root = root
        self.wire = Wire()
        self.now = 1795824000
        self.delays = []
        self.limits = Limits("20", 1, 5, "0.03", "0.02")
        self.tokens = {"read": "reader", "write": "writer"}

    def sleep(self, delay):
        self.delays.append(delay)
        self.now += delay

    def live(self):
        return Live("101", root=self.root, transport=self.wire, clock=lambda: self.now,
                    sleep=self.sleep, jitter=lambda: 45, tokens=self.tokens.get)

    def select(self, *ids):
        page = self.live().plan(ids)
        return self.live().approve(ids, page["review_token"], ids)


@pytest.fixture
def case(tmp_path):
    return Fixture(tmp_path)


def test_identity_reservation_then_atomic_pagination_manual_approval_and_offline_preview(case):
    service = case.live()
    case.wire.owner = "404"
    with pytest.raises(LiveError, match="owner"):
        service.ingest(case.limits)
    assert not list(case.root.rglob("*.rl"))
    assert service.status()["reserved_usd"] == "0.010000"
    case.wire.owner = "101"
    service.ingest(case.limits)
    assert len([p for m,p in case.wire.calls if "/followers?" in p]) == 2
    page = service.plan(["202"])
    assert page["accounts"][0]["engaged"] is None
    with pytest.raises(LiveError, match="clear"):
        service.approve(["202"], page["review_token"], [])
    case.select("202")
    calls = list(case.wire.calls)
    case.tokens.clear()
    assert case.live().execute()["pending"] == ["202"]
    assert case.wire.calls == calls
    assert case.live().status()["actions"][0]["state"] == "approved"


def test_estimate_requires_no_credentials_or_network():
    report = estimate(5000, 100, 50)
    assert report["follower_resource_estimate_usd"] == "50.000000"
    assert report["identity_usd"] == "0.010000"

def dispatch(case, **kw):
    return case.live().execute(case.limits, confirm=True, prompt=lambda phrase: phrase, **kw)


def recover(case, target="202"):
    return case.live().recover(target, case.limits, prompt=lambda phrase: phrase)


def writes(case):
    return [(m, p) for m,p in case.wire.calls if m != "GET"]


def test_current_lists_revalidate_every_pending_selection_before_first_write(case):
    case.live().ingest(case.limits)
    case.select("202", "203")
    case.wire.following.append({"id": "203"})
    with pytest.raises(LiveError, match="evidence changed"):
        dispatch(case)
    assert writes(case) == []
    status = case.live().status()
    assert status["starts_today"] == 0
    assert [d["state"] for d in status["actions"]] == ["approved", "approved"]


def test_later_preflight_excludes_completed_target_and_checks_remaining_targets(case):
    case.wire.followers.append({"id": "204", "verified": False, "protected": False})
    case.live().ingest(case.limits)
    case.select("202", "203", "204")

    def follow_changes(method, url, body):
        if method == "DELETE":
            removed = url.path.split("/")[-1]
            case.wire.followers = [row for row in case.wire.followers if row["id"] != removed]
            if removed == "203":
                case.wire.following.append({"id": "204"})

    case.wire.hook = follow_changes
    with pytest.raises(LiveError, match="evidence changed"):
        dispatch(case)
    assert [d["state"] for d in case.live().status()["actions"]] == ["complete", "complete", "approved"]
    assert [m for m, _ in writes(case)] == ["POST", "DELETE", "POST", "DELETE"]


def test_confirmed_cli_prints_receipted_totals_and_exits_nonzero_on_interruption(case, monkeypatch):
    from typer.testing import CliRunner
    from realcount import live_cli

    case.wire.followers.append({"id": "204", "verified": False, "protected": False})
    case.live().ingest(case.limits)
    case.select("202", "203", "204")
    case.wire.hook = lambda m, u, b: response({}, 403) if m == "DELETE" and u.path.endswith("/203") else None
    monkeypatch.setattr(live_cli, "Live", lambda owner: case.live())
    result = CliRunner().invoke(live_cli.app, [
        "execute", "--owner-id", "101", "--cap-usd", "20", "--page-size", "1", "--max-pages", "5",
        "--block-usd", "0.03", "--unblock-usd", "0.02", "--confirm"], input="REMOVE 101 3 202,203,204\n")
    assert result.exit_code == 1
    assert "403" in result.stderr
    summary = json.loads(result.stdout[result.stdout.index("{"):])
    assert summary["selected"] == 3
    assert (summary["removed"], summary["failed"], summary["uncertain"], summary["unstarted"]) == (1, 1, 0, 1)
    assert summary["cleanup_required"] == 1 and summary["cleanup_targets"] == ["203"]
    assert case.live().status()["outcomes"]["failed"] == 1


def test_reconciled_absence_preserves_uncertainty_in_offline_totals(case):
    case.live().ingest(case.limits)
    case.select("202", "203")
    case.wire.hook = lambda m, u, b: Response(200, {}, b'{"data":{"blocking":true},"x":[NaN]}') if m == "POST" else None
    with pytest.raises(LiveError) as stopped:
        dispatch(case)
    assert stopped.value.summary["uncertain"] == 1
    assert stopped.value.summary["unstarted"] == 1
    assert stopped.value.summary["cleanup_targets"] == ["202"]
    assert case.live().status()["cleanup_held_usd"] != "0.000000"
    assert [method for method, path in writes(case)] == ["POST"]
    case.wire.hook = lambda *args: None
    assert recover(case)["state"] == "reconciled_absent"
    totals = case.live().status()["outcomes"]
    assert (totals["removed"], totals["uncertain"], totals["unstarted"], totals["cleanup_required"]) == (0, 1, 1, 0)
    result = dispatch(case)
    assert result["real_successes"] == result["removed"] == result["selected"] == 1
    assert result["uncertain"] == result["failed"] == result["unstarted"] == 0


def test_summary_for_empty_queue_stale_approval_and_failure_before_first_request(case):
    case.live().ingest(case.limits)
    calls = list(case.wire.calls)
    with pytest.raises(LiveError) as empty:
        dispatch(case)
    assert empty.value.summary["selected"] == empty.value.summary["unstarted"] == 0
    case.select("202", "203")
    case.tokens.clear()
    with pytest.raises(LiveError) as stopped:
        dispatch(case)
    assert stopped.value.summary["unstarted"] == stopped.value.summary["selected"] == 2
    assert stopped.value.summary["failed"] == stopped.value.summary["removed"] == 0
    case.now += 3601
    with pytest.raises(LiveError) as stale:
        dispatch(case)
    assert stale.value.summary["unstarted"] == 2
    assert case.wire.calls == calls


@pytest.mark.parametrize(("method", "flag", "state", "sent"), [
    ("POST", "partial", "block_unknown", ["POST"]),
    ("DELETE", "truncated", "unblock_unknown", ["POST", "DELETE"]),
    ("DELETE", "invalid_number", "unblock_unknown", ["POST", "DELETE"]),
])
def test_incomplete_write_acknowledgement_keeps_cleanup_and_stops_batch(case, method, flag, state, sent):
    case.live().ingest(case.limits)
    case.select("202", "203")

    def incomplete(request, url, body):
        if request == method:
            if flag == "invalid_number":
                return Response(200, {}, b'{"data":{"blocking":false},"extension":[-Infinity]}')
            return response({"data": {"blocking": request == "POST"}, "meta": {flag: True}})

    case.wire.hook = incomplete
    with pytest.raises(LiveError) as stopped:
        dispatch(case)
    assert stopped.value.summary["uncertain"] == 1 and stopped.value.summary["removed"] == 0
    assert stopped.value.summary["unstarted"] == 1 and stopped.value.summary["cleanup_targets"] == ["202"]
    status = case.live().status()
    assert [d["state"] for d in status["actions"]] == [state, "approved"]
    assert status["cleanup_held_usd"] != "0.000000"
    calls = list(case.wire.calls)
    with pytest.raises(LiveError, match="recover"):
        dispatch(case)
    assert case.wire.calls == calls
    assert [m for m, _ in writes(case)] == sent


@pytest.mark.parametrize(("interrupted", "state", "sent"), [
    ("POST", "block_unknown", ["POST"]),
    ("DELETE", "unblock_unknown", ["POST", "DELETE"]),
    (None, "complete", ["POST", "DELETE", "POST", "DELETE"]),
])
def test_framed_http_results_reach_the_owner_journal(case, interrupted, state, sent):
    case.live().ingest(case.limits)
    case.select("202", "203")
    service = case.live()
    conn = Mock()

    def request(method, path, headers, body):
        reply = case.wire(method, path, headers, body)
        if method == interrupted:
            result = http_response(b"Content-Length: 8\r\n", b"null")
        else:
            result = http_response(f"Content-Length: {len(reply.body)}\r\n".encode(), reply.body)
        conn.getresponse.return_value = result

    conn.request.side_effect = request
    service.transport = HTTPS(lambda *args, **kwargs: conn)
    if interrupted:
        with pytest.raises(LiveError, match="transport failure") as stopped:
            service.execute(case.limits, confirm=True, prompt=lambda phrase: phrase)
        assert stopped.value.summary["uncertain"] == stopped.value.summary["unstarted"] == 1
        assert stopped.value.summary["removed"] == 0
    else:
        assert service.execute(case.limits, confirm=True, prompt=lambda phrase: phrase)["removed"] == 2
    reopened = case.live().status()
    assert [d["state"] for d in reopened["actions"]] == [state, "approved" if interrupted else "complete"]
    assert reopened["outcomes"]["cleanup_targets"] == (["202"] if interrupted else [])
    assert (reopened["cleanup_held_usd"] != "0.000000") == bool(interrupted)
    assert [method for method, _ in writes(case)] == sent


def test_fractional_retry_after_survives_restart_without_an_early_request(case):
    case.now = 100.9
    case.wire.hook = lambda *args: response({}, 429, {"Retry-After": "1"})
    with pytest.raises(LiveError, match="429"):
        case.live().ingest(case.limits)
    before = list(case.wire.calls)
    deadline = case.live().status()["resume_after"]
    case.wire.hook = lambda *args: None
    for case.now in (101, 101.89):
        with pytest.raises(LiveError, match="cooldown"):
            case.live().ingest(case.limits, resume=True)
        assert case.wire.calls == before
    assert deadline >= 101.9
    case.now = deadline
    assert case.live().ingest(case.limits, resume=True)["counts"]["followers"] == 2


def test_acknowledged_block_survives_denied_unblock_and_restarts_before_next_target(case):
    case.live().ingest(case.limits)
    case.select("202", "203")
    case.wire.hook = lambda m,u,b: response({}, 429, {"retry-after": "12"}) if m == "DELETE" else None
    with pytest.raises(LiveError, match="429"):
        dispatch(case)
    assert [d["state"] for d in case.live().status()["actions"]] == ["unblock_rejected", "approved"]
    assert case.live().status()["starts_today"] == 1
    assert len(writes(case)) == 2
    calls = len(case.wire.calls)
    with pytest.raises(LiveError):
        recover(case)
    assert len(case.wire.calls) == calls
    case.now += 12
    case.wire.hook = lambda *args: None
    with pytest.raises(LiveError, match="recover"):
        dispatch(case, resume=True)
    assert recover(case)["state"] == "complete"
    assert [m for m,p in writes(case)] == ["POST", "DELETE", "DELETE"]
    assert case.delays == []
    assert dispatch(case)["real_successes"] == 1
    assert case.delays == [33]


def test_ambiguous_block_never_unblocks_a_block_of_unknown_origin(case):
    case.live().ingest(case.limits)
    case.select("202")
    def accepted_then_crash(method, url, body):
        if method == "POST":
            case.wire.blocking.append({"id": "202"})
            raise SystemExit(19)
    case.wire.hook = accepted_then_crash
    with pytest.raises(SystemExit):
        dispatch(case)
    assert case.live().status()["actions"][0]["state"] == "block_intent"
    case.wire.hook = lambda *args: None
    assert recover(case)["state"] == "block_intent"
    assert case.live().status()["observations"][-1]["present"] is True
    assert [m for m,p in writes(case)] == ["POST"]
    case.wire.blocking.clear()
    assert recover(case)["state"] == "reconciled_absent"
    assert case.live().status()["observations"][-1]["present"] is False

def test_cli_offline_estimate_and_owner_confirmation(case, monkeypatch):
    from typer.testing import CliRunner
    from realcount.cli import app
    from realcount import live_cli
    monkeypatch.setattr(live_cli, "Live", lambda owner: case.live())
    runner = CliRunner()
    result = runner.invoke(app, ["live", "estimate", "--followers", "5000"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["follower_resource_estimate_usd"] == "50.000000"
    base = ["--owner-id", "101"]
    read = ["--cap-usd", "20", "--page-size", "1", "--max-pages", "5"]
    assert runner.invoke(app, ["live", "ingest", *base, *read]).exit_code == 0
    page = json.loads(runner.invoke(app, ["live", "plan", *base]).output)
    assert [x["id"] for x in page["accounts"]] == ["202", "203"]
    single = json.loads(runner.invoke(app, ["live", "plan", "202", *base]).output)
    result = runner.invoke(app, ["live", "approve", "202", *base, "--review-token",
                                 single["review_token"], "--clear-unknown", "202"])
    assert result.exit_code == 0
    calls = len(case.wire.calls)
    assert runner.invoke(app, ["live", "execute", *base]).exit_code == 0
    paid = ["live", "execute", *base, *read, "--block-usd", "0.03", "--unblock-usd", "0.02", "--confirm"]
    for typed in ("", "REMOVE 101 1 203\n"):
        assert runner.invoke(app, paid, input=typed).exit_code != 0
        assert len(case.wire.calls) == calls
    result = runner.invoke(app, paid, input="REMOVE 101 1 202\n")
    assert result.exit_code == 0, result.output
    assert len(writes(case)) == 2

@pytest.mark.parametrize("mode", ["partial", "loop", "bound", "contradiction"])
def test_failed_refresh_retains_prior_snapshot_and_requires_explicit_restart(case, mode):
    service = case.live()
    service.ingest(case.limits)
    case.select("202")
    before = service.status()
    def broken(method, url, body):
        if url.path.endswith("/followers"):
            if mode == "partial":
                return response({"errors": [{"detail": "private fixture"}]})
            key = parse_qs(url.query).get("pagination_token", ["0"])[0]
            next_key = "1" if mode == "loop" else str(int(key) + 1)
            if mode == "contradiction" and key == "1":
                return response({"meta": {"result_count": 1}, "data": [{"id": "202", "verified": True}]})
            return response({"data": [{"id": "202", "verified": False}],
                             "meta": {"result_count": 1, "next_token": next_key}})
    case.wire.hook = broken
    with pytest.raises(LiveError):
        service.ingest(case.limits)
    assert service.status()["snapshot"] == before["snapshot"]
    assert service.status()["partial_refresh"] is True
    assert service.status()["actions"] == before["actions"]
    with pytest.raises(LiveError, match="complete"):
        dispatch(case)
    assert writes(case) == []
    case.wire.hook = lambda *args: None
    service.ingest(case.limits, restart=True)
    assert service.execute()["pending"] == []


def test_dedup_empty_lists_and_safeguards_are_never_implicitly_cleared(case):
    row = case.wire.followers[0]
    case.wire.followers = [row, row] + [{"id": str(i), "verified": v, "protected": p} for i,v,p in
        [(203, True, False), (204, False, True), (205, None, False), (206, False, False),
         (207, False, False), (208, False, False), (209, False, False)]]
    case.wire.following = [{"id": "206"}]
    case.wire.blocking = [{"id": "207"}]
    case.limits = Limits("20", 10, 5, "0.03", "0.02")
    assert case.live().ingest(case.limits, allowlisted=["208"], engaged=["209"])["counts"]["followers"] == 8
    page = case.live().plan()
    assert [r["id"] for r in page["accounts"] if r["eligible_for_review"]] == ["202"]
    targets = [r["id"] for r in page["accounts"]]
    with pytest.raises(LiveError):
        case.live().approve(targets, page["review_token"], targets)
    assert case.live().status()["actions"] == []
    case.wire.followers.clear()
    case.live().ingest(case.limits)
    assert case.live().plan()["accounts"] == []


def test_missing_token_budget_and_retries_share_a_durable_total(case):
    case.tokens.clear()
    with pytest.raises(LiveError, match="token"):
        case.live().ingest(case.limits)
    assert not case.wire.calls
    case.tokens["read"] = "reader"
    tiny = Limits("0.010", 1, 5)
    with pytest.raises(LiveError, match="budget"):
        case.live().ingest(tiny)
    assert len(case.wire.calls) == 1
    with pytest.raises(LiveError, match="budget"):
        case.live().ingest(tiny)
    assert len(case.wire.calls) == 1
    assert case.live().status()["reserved_usd"] == "0.010000"


@pytest.mark.parametrize("price", [None, "", "NaN", "Infinity", "0", "-2", "0.0000001"])
def test_missing_invalid_write_ceiling_never_sends_request(case, price):
    case.live().ingest(case.limits)
    case.select("202")
    calls = len(case.wire.calls)
    with pytest.raises(LiveError):
        case.live().execute(Limits("20", 1, 5, price, "0.02"), confirm=True, prompt=lambda p:p)
    assert len(case.wire.calls) == calls


def test_pair_and_cleanup_reserve_must_fit_before_first_block(case):
    case.live().ingest(case.limits)
    case.select("202")
    # Identity and fresh evidence fit. The paired write and reconciliation envelope cannot.
    case.limits = Limits("0.15", 1, 5, "0.03", "0.02")
    with pytest.raises(LiveError, match="budget"):
        dispatch(case)
    assert writes(case) == []
    assert case.live().status()["starts_today"] == 0


@pytest.mark.parametrize("change", ["wrong_grant", "verified", "blocked", "absent", "mutual", "stale"])
def test_fresh_current_evidence_and_both_owner_bindings_before_writes(case, change):
    case.live().ingest(case.limits)
    case.select("202")
    if change == "wrong_grant":
        case.wire.write_owner = "404"
    elif change == "verified":
        case.wire.followers[0]["verified"] = True
    elif change == "absent":
        case.wire.followers.pop(0)
    elif change == "mutual":
        case.wire.following.append({"id": "202"})
    elif change == "blocked":
        case.wire.blocking.append({"id": "202"})
    else:
        case.now += 3601
    with pytest.raises(LiveError):
        dispatch(case)
    assert writes(case) == []
    assert case.live().status()["starts_today"] == 0


@pytest.mark.parametrize("bad", ["timeout", "500", "true", "mismatch"])
def test_ambiguous_unblock_needs_observation_and_no_repeat(case, bad):
    case.live().ingest(case.limits)
    case.select("202")
    def ambiguous(method, url, body):
        if method == "DELETE":
            if bad == "timeout":
                raise TimeoutError("private error")
            if bad == "500":
                return response({}, 500)
            return response({"data": {"blocking": bad == "true", "target_user_id": "999" if bad == "mismatch" else "202"}})
    case.wire.hook = ambiguous
    with pytest.raises(LiveError):
        dispatch(case)
    assert case.live().status()["actions"][0]["state"] == "unblock_unknown"
    assert recover(case)["state"] == "unblock_unknown"
    case.wire.blocking.clear()
    assert recover(case)["state"] == "reconciled_absent"
    assert len(writes(case)) == 2


def test_stale_or_tampered_review_and_graph_endpoints_never_dispatch(case):
    from realcount import graph
    case.live().ingest(case.limits)
    first = case.live().plan(["202"])
    with pytest.raises(LiveError):
        case.live().approve(["203"], first["review_token"], ["203"])
    case.live().ingest(case.limits)
    with pytest.raises(LiveError):
        case.live().approve(["202"], first["review_token"], ["202"])
    case.select("202")
    with graph._connect(case.live().files.store, read_only=False) as db:
        db.execute("MATCH (d:LiveDecision)-[r:TARGETS]->(:LiveAccount) DELETE r")
    calls = len(case.wire.calls)
    with pytest.raises(LiveError, match="validation"):
        dispatch(case)
    assert len(case.wire.calls) == calls


def test_cross_open_and_linked_paths_fail_before_provider(case):
    from realcount import graph
    import os
    import shutil
    case.live().ingest(case.limits)
    path = case.live().files.store
    with pytest.raises(graph.DemoStoreError):
        graph.inspect_store(path)
    alias = path.with_name("alias")
    os.link(path, alias)
    with pytest.raises(LiveError, match="hard-linked"):
        case.live().status()
    alias.unlink()
    shutil.copyfile(graph.DEFAULT_DATABASE, path)
    calls = len(case.wire.calls)
    with pytest.raises(LiveError):
        case.live().ingest(case.limits)
    assert len(case.wire.calls) == calls

def _child_dispatch(root, entered, release, mode):
    import os
    case = Fixture(root)
    def hook(method, url, body):
        if method == "POST":
            entered.set()
            if mode == "paused":
                if not release.wait(15):
                    raise RuntimeError("fixture deadline")
            else:
                if mode == "accepted":
                    (root / "synthetic-acceptance").write_text("202", encoding="ascii")
                os._exit(19)
    case.wire.hook = hook
    dispatch(case)


@pytest.mark.parametrize("mode", ["before", "accepted", "paused"])
def test_os_lock_and_durable_intent_survive_separate_executor_process(case, mode):
    import multiprocessing
    case.live().ingest(case.limits)
    case.select("202")
    ctx = multiprocessing.get_context("spawn")
    entered, release = ctx.Event(), ctx.Event()
    proc = ctx.Process(target=_child_dispatch, args=(case.root, entered, release, mode))
    proc.start()
    try:
        assert entered.wait(15)
        if mode == "paused":
            calls = len(case.wire.calls)
            for fn in (lambda: dispatch(case), lambda: case.live().ingest(case.limits)):
                with pytest.raises(LiveError, match="lock"):
                    fn()
            assert len(case.wire.calls) == calls
    finally:
        release.set()
        proc.join(20)
    assert proc.exitcode == (0 if mode == "paused" else 19)
    status = case.live().status()
    assert status["starts_today"] == 1
    if mode == "paused":
        assert status["actions"][0]["state"] == "complete"
        assert status["cleanup_held_usd"] == "0.000000"
    else:
        assert status["actions"][0]["state"] == "block_intent"
        if (case.root / "synthetic-acceptance").exists():
            case.wire.blocking = [{"id": "202"}]
        observed = recover(case)
        assert observed["present_before_cleanup"] == (mode == "accepted")
        assert writes(case) == []


def test_quota_25_restarts_next_utc_day_and_rollback(case):
    case.limits = Limits("200", 30, 2, "0.03", "0.02")
    ids_to_select = [str(300+i) for i in range(26)]
    case.wire.followers = [{"id": i, "verified": False, "protected": False} for i in ids_to_select]
    case.live().ingest(case.limits)
    case.select(*ids_to_select)
    case.wire.hook = lambda m, u, b: response({}, 403) if m == "DELETE" and u.path.endswith("/324") else None
    with pytest.raises(LiveError, match="403"):
        dispatch(case)
    assert case.live().status()["starts_today"] == 25
    case.wire.hook = lambda *args: None
    assert recover(case, "324")["state"] == "complete"
    with pytest.raises(LiveError, match="daily cap"):
        dispatch(case)
    assert [m for m,p in writes(case)].count("POST") == 25
    assert case.live().status()["starts_today"] == 25
    assert case.delays == [45] * 24
    case.now -= 50
    with pytest.raises(LiveError, match="backwards"):
        dispatch(case)
    case.now += 86400
    case.live().ingest(case.limits)
    case.select(ids_to_select[-1])
    assert dispatch(case)["real_successes"] == 1
    assert case.live().status()["starts_today"] == 1


def test_cleanup_has_no_jitter_and_keeps_its_own_reserved_money(case):
    # Move an acknowledged block to cleanup, then permit only its reserved envelope.
    case.live().ingest(case.limits)
    case.select("202", "203")
    case.wire.hook = lambda m,u,b: response({},403) if m == "DELETE" else None
    with pytest.raises(LiveError):
        dispatch(case)
    status = case.live().status()
    case.wire.hook = lambda *args: None
    case.limits = Limits(status["reserved_usd"], 1, 5, "0.03", "0.02")
    with pytest.raises(LiveError):
        case.live().ingest(case.limits, resume=True)
    assert recover(case)["state"] == "complete"
    assert case.live().status()["starts_today"] == 1
    assert case.delays == []


def test_clock_moving_during_preflight_does_not_dispatch_an_early_second_start(case):
    case.live().ingest(case.limits)
    case.select("202", "203")
    original = case.now
    def rewind(method, url, body):
        if url.path.endswith("/blocking") and method == "GET" and case.delays:
            case.now = original + 2
    case.wire.hook = rewind
    with pytest.raises(LiveError, match="clock|pacing|Pacing"):
        dispatch(case)
    assert [m for m,p in writes(case)].count("POST") == 1

def test_fractional_minimum_start_interval_survives_restart(case):
    case.now += 0.75
    case.live().ingest(case.limits)
    case.select("202")
    first = case.live()
    first.jitter = lambda: 30
    first.execute(case.limits, confirm=True, prompt=lambda p: p)
    case.select("203")
    starts = []
    def seen(method, url, body):
        if method == "POST":
            starts.append(case.now)
    case.wire.hook = seen
    before = case.now
    dispatch(case)
    assert starts[0] - before >= 30


@pytest.mark.parametrize("slow_save", ["block_intent", "blocked"])
def test_wire_spacing_after_slow_storage_and_restart(case, monkeypatch, slow_save):
    from realcount.graph import LiveJournal

    case.now += 0.75
    case.live().ingest(case.limits)
    case.select("202")
    append = LiveJournal.append
    delayed = False
    def slow(journal, events):
        nonlocal delayed
        if not delayed and events[0].get("state") == slow_save:
            case.now += 80
            delayed = True
        append(journal, events)

    monkeypatch.setattr(LiveJournal, "append", slow)
    starts = []
    def seen(method, url, body):
        if method == "POST":
            starts.append(case.now)
    case.wire.hook = seen
    dispatch(case)
    assert case.delays == []  # Paired unblock has no pacing wait.
    case.select("203")
    dispatch(case)
    assert delayed and starts[1] - starts[0] >= 45
    if slow_save == "blocked":
        assert case.delays == []


def test_unrecorded_block_response_paces_from_explicit_recovery(case):
    case.live().ingest(case.limits)
    case.select("202", "203")
    def stop_after_post(method, url, body):
        if method == "POST":
            case.now += 80
            raise SystemExit(19)
    case.wire.hook = stop_after_post
    with pytest.raises(SystemExit):
        dispatch(case)
    case.wire.hook = lambda *args: None
    observed_at = case.now
    assert recover(case)["state"] == "reconciled_absent"
    assert case.delays == []
    dispatch(case)
    assert case.now >= observed_at + 45


@pytest.mark.parametrize(("delay_at", "starts_yesterday"), [("intent", 0), ("send", 1), ("response", 1)])
@pytest.mark.parametrize("old_receipt", [False, True])
def test_utc_quota_counts_each_possible_dispatch_day_after_restart(case, monkeypatch, delay_at,
                                                                   starts_yesterday, old_receipt):
    from realcount.graph import LiveJournal
    case.now = 86400 - 0.5
    case.live().ingest(case.limits)
    case.select("202")
    append = LiveJournal.append

    def save(journal, events):
        if delay_at == "intent" and events[0].get("state") == "block_intent":
            case.now += 2
        for event in events:
            if old_receipt and "dispatch_not_before" in event:
                event["dispatched_at"] = event.pop("dispatch_not_before")
        append(journal, events)

    monkeypatch.setattr(LiveJournal, "append", save)
    service = case.live()
    sent = []
    def slow_connection(method, path, headers, body):
        if method == "POST":
            if delay_at == "send":
                case.now += 2
            sent.append(case.now)
        result = case.wire(method, path, headers, body)
        if method == "POST" and delay_at == "response":
            case.now += 2
        return result
    service.transport = slow_connection
    assert service.execute(case.limits, confirm=True, prompt=lambda phrase: phrase)["removed"] == 1
    assert sent == [86399.5 if delay_at == "response" else 86401.5]
    status = case.live().status()
    assert status["starts_today"] == 1
    assert status["next_start"] >= case.now + 45
    case.now = 86399.5
    assert case.live().status()["starts_today"] == starts_yesterday


def test_legacy_completed_pair_uses_upper_bound_of_rounded_block_receipt(case, monkeypatch):
    from realcount.graph import LiveJournal
    case.now += 0.75
    case.live().ingest(case.limits)
    case.select("202")
    append = LiveJournal.append
    def legacy_save(journal, events):
        for e in events:
            if e["kind"] == "Action":
                for field in ("delay", "block_finished_at", "dispatched_at", "dispatch_not_before"):
                    e.pop(field, None)
                e["at"] = int(e["at"])
                if e["state"] == "block_intent":
                    case.now += 100
        append(journal, events)

    with monkeypatch.context() as patch:
        patch.setattr(LiveJournal, "append", legacy_save)
        dispatch(case)
    previous_post = case.now
    case.select("203")
    case.now += 1
    assert dispatch(case)["removed"] == 1
    assert case.now >= previous_post + 90
    assert case.live().status()["outcomes"]["removed"] == 2


def test_exception_after_durable_commit_reports_saved_pair(case, monkeypatch):
    from realcount.graph import LiveJournal
    case.live().ingest(case.limits)
    case.select("202", "203")
    append = LiveJournal.append
    def committed(journal, events):
        append(journal, events)
        if events[0].get("state") == "complete":
            journal.events.pop()  # Model interruption between the commit and the in-memory update.
            raise OSError("private fixture")

    monkeypatch.setattr(LiveJournal, "append", committed)
    with pytest.raises(LiveError) as stopped:
        dispatch(case)
    assert "private" not in str(stopped.value)
    assert stopped.value.summary["removed"] == 1
    assert stopped.value.summary["unstarted"] == 1
    assert stopped.value.summary["results_verified"]
    files = case.live().files
    before = (files.money.read_bytes(), files.store.read_bytes())
    assert case.live().status()["outcomes"]["removed"] == 1
    assert (files.money.read_bytes(), files.store.read_bytes()) == before


def test_unreadable_journal_after_interruption_reports_unknown_counts(case, monkeypatch):
    from realcount.graph import LiveJournal
    case.live().ingest(case.limits)
    case.select("202", "203")
    def lose_access(method, url, body):
        if method == "POST":
            def unavailable(*args):
                raise OSError("private fixture")
            monkeypatch.setattr(LiveJournal, "__init__", unavailable)
            raise KeyboardInterrupt
    case.wire.hook = lose_access
    with pytest.raises(LiveError) as stopped:
        dispatch(case)
    result = stopped.value.summary
    assert result["selected"] == 2 and not result["results_verified"]
    assert result["removed"] is result["cleanup_targets"] is result["unstarted"] is None


def test_status_without_a_journal_does_not_create_owner_files(case):
    result = case.live().status()
    assert result["outcomes"]["selected"] == result["outcomes"]["cleanup_required"] == 0
    assert list(case.root.iterdir()) == []


def test_incomplete_refresh_cannot_erase_acknowledged_cleanup(case):
    case.live().ingest(case.limits)
    case.select("202")
    case.wire.hook = lambda m,u,b: response({},403) if m == "DELETE" else None
    with pytest.raises(LiveError):
        dispatch(case)
    case.wire.hook = lambda m,u,b: response({"errors": [{"title": "fixture"}]}) if u.path.endswith("/followers") else None
    with pytest.raises(LiveError):
        case.live().ingest(case.limits, resume=True)
    assert case.live().status()["partial_refresh"]
    assert recover(case)["state"] == "complete"

def test_changed_target_link_during_confirmation_fails_before_first_mutation(case):
    from realcount import graph
    case.live().ingest(case.limits)
    case.select("202")
    def consent(phrase):
        with graph._connect(case.live().files.store, read_only=False) as db:
            db.execute("MATCH (d:LiveDecision)-[r:TARGETS]->(:LiveAccount) DELETE r")
        return phrase
    with pytest.raises(LiveError, match="validation"):
        case.live().execute(case.limits, confirm=True, prompt=consent)
    assert writes(case) == []

def test_normal_cli_root_follows_os_account_across_cwd_and_shell_home_overrides(tmp_path, monkeypatch):
    root = Live("101").files.directory
    monkeypatch.chdir(tmp_path)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    assert Live("101").files.directory == root


def test_live_commands_reject_arbitrary_database_before_opening_it(tmp_path, subtests):
    from realcount.graph import DEFAULT_DATABASE
    import shutil

    cli = Path(sysconfig.get_path("scripts")) / ("realcount.exe" if os.name == "nt" else "realcount")
    env = {**os.environ, "TYPER_USE_RICH": "0"}
    help_output = subprocess.run([cli, "live", "--help"], env=env, capture_output=True,
                                 text=True, check=True).stdout
    command_section = help_output.partition("\nCommands:\n")[2]
    commands = re.findall(r"^  ([\w-]+)(?: |$)", command_section, re.MULTILINE)
    assert commands, help_output

    fixture = tmp_path / "demo.rl"
    shutil.copyfile(DEFAULT_DATABASE, fixture)
    before = fixture.read_bytes()
    for command in [[], *([name] for name in commands)]:
        with subtests.test(command=["live", *command]):
            result = subprocess.run([cli, "live", *command, "--database", str(fixture)],
                                    env=env, capture_output=True, text=True)
            assert result.returncode == 2, result.stderr
            assert "No such option: --database" in result.stderr
            assert fixture.read_bytes() == before
