"""Owner-reviewed live operations. The default execution path is entirely local."""

from contextlib import contextmanager
from datetime import datetime, timezone
import os
import random
import time
from uuid import uuid4

from .graph import LiveJournal
from .live_budget import Budget, Limits, OwnerFiles, estimate, units
from .values import digest
from .x_api import LiveError, XClient, XError, user_id

LISTS = ("followers", "following", "blocking")
FRESH_SECONDS = 3600
UNCERTAIN = {"block_intent", "unblock_intent", "block_unknown", "unblock_unknown"}
CLEANUP = UNCERTAIN | {"blocked", "unblock_rejected"}
CAUTION = ("Engagement and allowlist coverage are incomplete. Check both for every named ID. "
           "Blocking removes both follow directions. Unblocking lets the account follow again.")


class ExecutionStopped(LiveError):
    def __init__(self, cause, owner, summary=None, selected=None):
        message = str(cause) if isinstance(cause, LiveError) else "Live operation interrupted. Inspect live status."
        super().__init__(message)
        if summary is None:
            summary = dict.fromkeys(("removed", "real_successes", "failed", "uncertain", "unstarted",
                                     "cleanup_required", "cleanup_targets"))
            summary.update(selected=selected, results_verified=False)
        self.summary = {"owner": owner, "mode": "confirmed", **summary}


def ids(values):
    result = [user_id(x) for x in values]
    if not result or len(set(result)) != len(result):
        raise LiveError("Name one or more distinct target IDs.")
    return sorted(result)


def utc_day(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat()


class View:
    """Project the last published snapshot and every outstanding action, including older decisions."""
    def __init__(self, events):
        self.snapshot = self.stage = None
        self.facts = {}
        self.pages = []
        self.decisions = {}
        self.allowlisted, self.engaged = set(), set()
        # Each attempt occupies every UTC day between its lower and upper timing bounds.
        self.starts = {}
        open_starts = {}
        self.next_start = 0
        self.observations = []
        self.action_history = []
        for event in events:
            kind = event["kind"]
            decision = event.get("decision")
            if decision in open_starts and kind in ("Action", "Observation"):
                attempt, earliest, delay = open_starts.pop(decision)
                if event.get("state") == "block_not_sent":
                    del self.starts[attempt]
                else:
                    # Legacy dispatched_at also sampled before the transport call.
                    before = event.get("dispatch_not_before", event.get("dispatched_at", earliest))
                    # Older Action.at values were rounded down to the second.
                    after = event.get("block_finished_at", event["at"] + 1)
                    first, last = min(before, after), max(before, after)
                    self.starts[attempt] = (first, last)
                    self.next_start = max(self.next_start, last + delay)
            if kind == "Refresh":
                self.stage, self.pages = event, []
                self.allowlisted.update(event["allowlisted"])
                self.engaged.update(event["engaged"])
            elif kind == "Page":
                if not self.stage or event["snapshot"] != self.stage["id"]:
                    raise LiveError("Live page belongs to a different refresh.")
                self.pages.append(event)
            elif kind == "Snapshot":
                if not self.stage or event["snapshot"] != self.stage["id"]:
                    raise LiveError("Published snapshot does not match its refresh.")
                self.facts = self.combine(self.pages)
                self.snapshot, self.stage = event, None
            elif kind == "Decision":
                if (self.stage or not self.snapshot or event["snapshot"] != self.snapshot["id"]
                        or event["evidence"] != self.target(event["target"])
                        or event["clearance"] != CAUTION or event["state"] != "approved"):
                    raise LiveError("Live decision no longer matches its reviewed evidence.")
                self.decisions[event["id"]] = dict(event)
            elif kind == "Action":
                record = self.decisions[event["decision"]]
                if record["target"] != event["target"]:
                    raise LiveError("Live action points to a different approved target.")
                record["state"] = event["state"]
                record["last_attempt"] = event["attempt"]
                self.action_history.append(event)
                if event["state"] == "block_intent":
                    self.starts[event["attempt"]] = (event["at"], None)
                    open_starts[decision] = (event["attempt"], event["at"], event.get("delay", 90))
                    self.next_start = max(self.next_start, event["next_start"])
            elif kind == "Observation":
                if self.decisions[event["decision"]]["target"] != event["target"]:
                    raise LiveError("Observation belongs to a different approved target.")
                self.observations.append(event)

    @staticmethod
    def combine(pages):
        result = {kind: {} for kind in LISTS}
        for page in pages:
            seen = result[page["list"]]
            for row in page["rows"]:
                if row["id"] in seen and row != seen[row["id"]]:
                    raise LiveError("Contradictory observations in a list. Restart the refresh.")
                seen[row["id"]] = row
        return result

    def target(self, uid, facts=None):
        data = self.facts if facts is None else facts
        row = data["followers"].get(uid, {})
        return {"id": uid, "username": row.get("username"), "follower": bool(row), "verified": row.get("verified"),
                "protected": row.get("protected"), "mutual": uid in data["following"],
                "blocked": uid in data["blocking"],
                "allowlisted": True if uid in self.allowlisted else None,
                "engaged": True if uid in self.engaged else None}

    def ready(self, now):
        if self.stage or not self.snapshot or not 0 <= now - self.snapshot["started"] <= FRESH_SECONDS:
            raise LiveError("A fresh complete snapshot is required. Run live ingest.")

    def outcomes(self, decision_ids):
        totals = {"removed": 0, "failed": 0, "uncertain": 0, "unstarted": 0}
        for key in decision_ids:
            state = self.decisions[key]["state"]
            if state == "complete":
                totals["removed"] += 1
            elif state in ("block_rejected", "unblock_rejected"):
                totals["failed"] += 1
            elif state in ("approved", "block_not_sent"):
                totals["unstarted"] += 1
            else:
                # Includes absence on recovery: the historical pair was never acknowledged.
                totals["uncertain"] += 1
        cleanup = sorted({d["target"] for d in self.decisions.values() if d["state"] in CLEANUP})
        return {**totals, "selected": len(decision_ids), "real_successes": totals["removed"],
                "cleanup_targets": cleanup, "cleanup_required": len(cleanup), "results_verified": True}

    def starts_on(self, now):
        day = utc_day(now)
        return sum(utc_day(first) <= day and (last is None or day <= utc_day(last))
                   for first, last in self.starts.values())


def selectable(row, owner):
    return (row["id"] != owner and row["follower"] and row["verified"] is False
            and row["protected"] is False and not any(row[k] for k in ("blocked", "mutual", "engaged", "allowlisted")))


class Live:
    def __init__(self, owner, *, root=None, transport=None, clock=time.time, sleep=time.sleep,
                 jitter=None, tokens=None):
        self.owner = user_id(owner)
        self.files = OwnerFiles(self.owner, root)
        self.transport = transport
        self.clock, self.sleep = clock, sleep
        self.jitter = jitter or (lambda: random.SystemRandom().randint(30, 90))
        self.tokens = tokens or (lambda role: os.environ.get("REALCOUNT_X_" + role.upper() + "_USER_TOKEN"))

    @contextmanager
    def session(self, *, existing=True, read_only=False):
        if read_only:
            self.files.check()
            if not self.files.store.exists() and not self.files.money.exists():
                yield None, None
                return
        with self.files.locked():
            if existing and not self.files.store.exists():
                raise LiveError("No authenticated live store. Run live ingest first.")
            with self._budget(read_only=read_only) as budget:
                journal = None
                if self.files.store.exists():
                    journal = LiveJournal(self.files.store, self.owner, budget.store_id)
                    if not read_only:
                        active = {d["id"] for d in View(journal.events).decisions.values() if d["state"] in CLEANUP}
                        budget.release_unused(active)
                yield budget, journal

    @contextmanager
    def _budget(self, *, read_only=False):
        budget = Budget(self.files, read_only=read_only)
        try:
            yield budget
        finally:
            budget.db.close()

    def event(self, kind, **data):
        return {"id": uuid4().hex, "kind": kind, "at": int(self.clock()), **data}

    def request(self, budget, limits, cost, operation, *, decision=None):
        budget.charge(limits, cost, decision)
        try:
            return operation()
        except XError as exc:
            if exc.status in (403, 429):
                until = max(exc.reset, self.clock() + exc.retry_after)
                budget.hold_access(str(exc), until)
            raise

    def bind(self, role, budget, limits, decision=None):
        client = XClient(self.tokens(role), self.transport)
        self.request(budget, limits, 10000, lambda: client.identity(self.owner), decision=decision)
        return client

    def pages(self, client, budget, limits, kind, previous=(), decision=None):
        history = [e for e in previous if e["list"] == kind]
        cursor = history[-1]["next"] if history else None
        if history and cursor is None:
            return
        seen = {e["next"] for e in history}
        for _ in range(len(history), limits.max_pages):
            rows, after = self.request(budget, limits, limits.page_cost(kind),
                                       lambda: client.page(self.owner, kind, limits.page_size, cursor),
                                       decision=decision)
            if after is not None and after in seen:
                raise LiveError("X cursor repeated. Restart the refresh.")
            yield {"list": kind, "rows": rows, "next": after}
            if after is None:
                return
            seen.add(after)
            cursor = after
        raise LiveError("Page bound reached. Evidence is incomplete.")

    def ingest(self, limits, *, restart=False, resume=False, allowlisted=(), engaged=()):
        allowed = sorted({user_id(x) for x in allowlisted})
        contacts = sorted({user_id(x) for x in engaged})
        with self.session(existing=False) as (budget, journal):
            budget.check_access(self.clock(), resume)
            client = self.bind("read", budget, limits)
            if journal is None:
                self.files.check()
                journal = LiveJournal(self.files.store, self.owner, budget.store_id, create=True)
            budget.bind()
            view = View(journal.events)
            if not view.stage or restart:
                stage = self.event("Refresh", allowlisted=allowed, engaged=contacts,
                                   page_size=limits.page_size, max_pages=limits.max_pages)
                journal.append([stage])
                history = []
            else:
                stage, history = view.stage, view.pages
                if (stage["page_size"] != limits.page_size or stage["max_pages"] != limits.max_pages
                        or (allowed and allowed != stage["allowlisted"]) or (contacts and contacts != stage["engaged"])):
                    raise LiveError("Refresh bounds or safeguards changed. Use --restart.")
            for kind in LISTS:
                for page in self.pages(client, budget, limits, kind, history):
                    entry = self.event("Page", snapshot=stage["id"], **page)
                    journal.append([entry])
                    history.append(entry)
            combined = View.combine(history)
            journal.append([self.event("Snapshot", snapshot=stage["id"], started=stage["at"])])
            return {"snapshot": stage["id"], "counts": {k: len(v) for k, v in combined.items()}}

    def _review(self, journal, targets):
        targets = ids(targets)
        view = View(journal.events)
        view.ready(self.clock())
        rows = [view.target(uid) for uid in targets]
        for row in rows:
            row["eligible_for_review"] = selectable(row, self.owner)
        token = digest([self.owner, journal.store_id, journal.tip, view.snapshot["id"], rows, CAUTION])
        return {"owner": self.owner, "snapshot": view.snapshot["id"], "accounts": rows,
                "review_token": token, "limitation": CAUTION}

    def plan(self, targets=None, *, offset=0, limit=25):
        with self.session() as (_, journal):
            if targets is None:
                if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
                    raise LiveError("Use a nonnegative offset and a page limit of 1 to 100.")
                view = View(journal.events)
                view.ready(self.clock())
                targets = sorted(view.facts["followers"])[offset:offset + limit]
                if not targets:
                    return {"owner": self.owner, "accounts": [], "review_token": None, "limitation": CAUTION}
            return self._review(journal, targets)

    def approve(self, targets, review_token, clear_unknown):
        with self.session() as (_, journal):
            review = self._review(journal, targets)
            if review["review_token"] != review_token:
                raise LiveError("Review token is stale or targets changed. Review these exact IDs again.")
            if set(clear_unknown) != set(targets):
                raise LiveError("Explicitly clear unknown engagement and allowlist facts for each target.")
            view = View(journal.events)
            records = []
            for row in review["accounts"]:
                if not row.pop("eligible_for_review"):
                    raise LiveError("Selected account is protected, absent or missing required safeguards.")
                if any(d["target"] == row["id"] and (d["snapshot"] == review["snapshot"] or d["state"] in CLEANUP)
                       for d in view.decisions.values()):
                    raise LiveError("This target already has a decision. Inspect live status.")
                records.append(self.event("Decision", target=row["id"], snapshot=review["snapshot"],
                                          evidence=row, state="approved", clearance=CAUTION, token=review_token))
            journal.append(records)
            return {"approved": [d["target"] for d in records]}

    def status(self):
        with self.session(existing=False, read_only=True) as (budget, journal):
            view = View(journal.events if journal else [])
            return {"owner": self.owner, **(budget.status() if budget else Budget.amounts()),
                    "snapshot": view.snapshot["id"] if view.snapshot else None,
                    "partial_refresh": bool(view.stage), "staged_pages": len(view.pages) if view.stage else 0,
                    "next_start": view.next_start,
                    "starts_today": view.starts_on(self.clock()),
                    "actions": [{k: d[k] for k in ("id", "target", "snapshot", "state")} for d in view.decisions.values()],
                    "outcomes": view.outcomes(view.decisions),
                    "action_history": view.action_history,
                    "observations": view.observations}

    def execute(self, limits=None, *, confirm=False, prompt=None, resume=False):
        selected = None
        try:
            with self.session() as (budget, journal):
                view = View(journal.events)
                pending = [d for d in view.decisions.values() if d["state"] == "approved" and view.snapshot
                           and d["snapshot"] == view.snapshot["id"]]
                if not confirm:
                    return {"mode": "dry-run", "pending": [d["target"] for d in pending], "real_successes": 0}
                selected = [d["id"] for d in pending]
                try:
                    self._run_approved(budget, journal, view, pending, limits, prompt, resume)
                except (Exception, KeyboardInterrupt) as cause:
                    # A commit can reach disk before an exception reaches this process.
                    fresh = LiveJournal(self.files.store, self.owner, budget.store_id)
                    summary = View(fresh.events).outcomes(selected)
                    raise ExecutionStopped(cause, self.owner, summary) from None
                return {"mode": "confirmed", "owner": self.owner, **View(journal.events).outcomes(selected)}
        except ExecutionStopped:
            raise
        except (Exception, KeyboardInterrupt) as cause:
            if not confirm:
                raise
            raise ExecutionStopped(cause, self.owner, selected=None if selected is None else len(selected)) from None

    def _run_approved(self, budget, journal, view, pending, limits, prompt, resume):
        if any(d["state"] in CLEANUP for d in view.decisions.values()):
            raise LiveError("Outstanding cleanup takes priority. Run live recover for that target.")
        view.ready(self.clock())
        if not pending:
            raise LiveError("No current approvals. Review and approve exact IDs from this snapshot.")
        if limits is None:
            raise LiveError("Explicit budget, page limits and write ceilings are required.")
        limits.envelope()
        self.confirm(prompt, "REMOVE", [d["target"] for d in pending])
        journal.validate_confirmation()
        budget.check_access(self.clock(), resume)
        for index, decision in enumerate(pending):
            view = View(journal.events)
            self.pace(view)
            view.ready(self.clock())
            reader, writer = self.owner_clients(budget, limits)
            pages = [page for k in LISTS for page in self.pages(reader, budget, limits, k)]
            facts = View.combine(pages)
            for remaining in pending[index:]:
                current = view.target(remaining["target"], facts)
                if current != remaining["evidence"] or not selectable(current, self.owner):
                    raise LiveError("Current target evidence changed. Ingest and review again.")
            view.ready(self.clock())
            if self.clock() < view.next_start:
                raise LiveError("Pacing clock changed while checking current evidence.")
            self.check_day(view, self.clock())
            delay = self.jitter()
            if type(delay) is not int or not 30 <= delay <= 90:
                raise LiveError("Invalid pacing interval.")
            budget.reserve_pair(limits, decision["id"])
            self.change(journal, decision, writer, budget, limits, block=True, delay=delay, view=view)
            self.change(journal, decision, writer, budget, limits, block=False)
            budget.release(decision["id"])

    def confirm(self, prompt, verb, targets):
        phrase = f"{verb} {self.owner} {len(targets)} " + ",".join(targets)
        try:
            typed = prompt(phrase) if prompt else None
        except (EOFError, KeyboardInterrupt):
            typed = None
        if typed != phrase:
            raise LiveError("Exact typed confirmation did not match. No request sent.")

    def owner_clients(self, budget, limits, decision=None):
        # Require both credentials locally before the first billable identity check.
        clients = [XClient(self.tokens(role), self.transport) for role in ("read", "write")]
        for client in clients:
            self.request(budget, limits, 10000, lambda: client.identity(self.owner), decision=decision)
        return clients

    def check_day(self, view, now):
        if any(now < (last if last is not None else first) for first, last in view.starts.values()):
            raise LiveError("Clock moved backwards. Wait for the last recorded start.")
        if view.starts_on(now) >= 25:
            raise LiveError("UTC daily cap of 25 starts reached.")

    def pace(self, view):
        now = self.clock()
        self.check_day(view, now)
        if now < view.next_start:
            self.sleep(view.next_start - now)
            if self.clock() < view.next_start:
                raise LiveError("Pacing deadline has not elapsed.")

    def action(self, journal, decision, state, attempt, **data):
        journal.append([self.event("Action", target=decision["target"], decision=decision["id"],
                                   state=state, attempt=attempt, **data)])

    def change(self, journal, decision, writer, budget, limits, *, block, delay=0, view=None):
        step = "block" if block else "unblock"
        attempt = uuid4().hex
        cost = units(limits.block_usd if block else limits.unblock_usd)
        timing = {}

        def dispatch():
            before_intent = self.clock()
            extra = {"at": before_intent, "next_start": before_intent + delay, "delay": delay} if block else {}
            self.action(journal, decision, step + "_intent", attempt, **extra)
            if block:
                before_transport = self.clock()
                try:
                    self.check_day(view, before_transport)
                    view.ready(before_transport)
                    if before_transport < max(before_intent, view.next_start):
                        raise LiveError("Pacing clock changed before dispatch.")
                except LiveError:
                    self.action(journal, decision, "block_not_sent", attempt)
                    budget.release(decision["id"])
                    raise
                timing["dispatch_not_before"] = before_transport
            try:
                writer.change(self.owner, decision["target"], block=block)
            finally:
                if block:
                    timing["block_finished_at"] = self.clock()

        try:
            self.request(budget, limits, cost, dispatch, decision=decision["id"])
        except XError as exc:
            rejected = exc.status in (403, 429)
            state = step + ("_rejected" if rejected else "_unknown")
            self.action(journal, decision, state, attempt, reason=str(exc), **timing)
            if block and rejected:
                budget.release(decision["id"])
            raise
        self.action(journal, decision, "blocked" if block else "complete", attempt, **timing)

    def recover(self, target, limits, *, prompt):
        target = user_id(target)
        with self.session() as (budget, journal):
            view = View(journal.events)
            matches = [d for d in view.decisions.values() if d["target"] == target and d["state"] in CLEANUP]
            if len(matches) != 1:
                raise LiveError("No single outstanding action for this target. Inspect live status.")
            decision = matches[0]
            state, key = decision["state"], decision["id"]
            can_unblock = state in ("blocked", "unblock_rejected")
            if can_unblock:
                units(limits.unblock_usd)
            self.confirm(prompt, "CLEANUP" if can_unblock else "OBSERVE", [target])
            journal.validate_confirmation()
            budget.check_access(self.clock(), resume=True)
            if can_unblock:
                reader, writer = self.owner_clients(budget, limits, key)
            else:
                reader = self.bind("read", budget, limits, key)
            present = any(row["id"] == target for page in self.pages(reader, budget, limits, "blocking", decision=key)
                          for row in page["rows"])
            observation = self.event("Observation", target=target, decision=key, present=present,
                                     historical_state=state, block_finished_at=self.clock())
            journal.append([observation])
            if not present:
                self.action(journal, decision, "reconciled_absent", decision["last_attempt"])
                budget.release(key)
                state = "reconciled_absent"
            elif can_unblock:
                self.change(journal, decision, writer, budget, limits, block=False)
                budget.release(key)
                state = "complete"
            return {"target": target, "present_before_cleanup": present, "state": state,
                    "historical_state": decision["state"]}
