"""Delivery, office and draft workflows on Temporal (D-112, D-124). Replaces the per-tick delivery loop (D-100).

One `DeliveryWorkflow` per approved issue (`delivery-<owner>.<repo>-<issue>`) keeps its own attempt counts, waits with
timers, and asks activities to read GitHub, dispatch runs, post to the owner and move the card. It holds no authority:
the dispatch activity re-reads the owner's approval from GitHub before every run, and the Engineer gates itself again
(D-108). The rules themselves are the pure `rules.decide`; owner posts are rendered by `posts.render`.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import ActivityError, ChildWorkflowError, WorkflowAlreadyStartedError

with workflow.unsafe.imports_passed_through():
    from draft_path import Rejected, route
    from rules import BACKOFF, POLL, REMIND_AFTER, REMINDED, contribution_id, decide, delivery_id, fresh, iso, round_card, waited
    import cases

TASK_QUEUE = "deftfolk"
# Version safety (D-129): an upgrade restarts the worker while workflows are mid-flight, so every change that adds,
# removes or reorders a command (activity, timer, child, signal) is gated with `workflow.patched(<id>)`; runs that
# started on older code keep their old path until they continue as new, about once a day. The replay test in
# tests/test_process.py replays histories recorded from the previous release (tests/histories/) against this code.
D129 = "d129-reminders-supervisor-daily-runs"
D132 = "d132-upstream-contributions"  # explainer cards in forks, the office's contributions section
D133 = "d133-draft-proposed-only-with-its-pull-request"  # the draft outbox waits for the run and checks the PR
D135 = "d135-review-outcomes"  # passed, changes requested, insufficient evidence, unavailable and no spec told apart
D140 = "d140-office-isolation"  # drafts beside the office, sections guarded and reported once, short office posts
D147 = "d147-dependency-ordering"  # the spec's Depends on and Touches hold work; holds noted on the tracking card
D151 = "d151-situation-on-the-card"  # every change of a delivery's situation noted on its tracking card
D154 = "d154-cases"  # the office follows `Case:` parents through a pinned journey graph (cases.py)
D161 = "d161-github-event-pokes"  # a poke (crew/process/events.py) settles, then reads; the office can be poked too
NOTES_A_DAY = 48  # D-151: situation notes a delivery writes on its card per UTC day, at most
DAY = 288  # polls of 5 minutes: each long-lived run continues as new about once a day
SETTLE = timedelta(seconds=15)  # D-161: a poked workflow waits this long, so a burst of GitHub events is one read
DRAFT_POLL = timedelta(seconds=30)  # D-133: how often the draft outbox looks at its propose-draft run
DRAFT_WAIT = 40  # polls (20 minutes) for one propose-draft run to finish; the job itself times out after 5

READ = dict(start_to_close_timeout=timedelta(minutes=3), schedule_to_close_timeout=timedelta(minutes=30),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=10), maximum_interval=timedelta(minutes=5)))
OFFICE_READ = dict(READ, schedule_to_close_timeout=timedelta(minutes=5))  # one slow section must not hold the rest
ACT = dict(start_to_close_timeout=timedelta(minutes=3), schedule_to_close_timeout=timedelta(hours=1),
           retry_policy=RetryPolicy(initial_interval=timedelta(seconds=10), maximum_interval=timedelta(minutes=5),
                                    non_retryable_error_types=["NotApproved"]))
NUDGE = dict(ACT, schedule_to_close_timeout=timedelta(minutes=10))  # a reminder held by the stop switch is dropped
# D-140: the office's own posts give up after two minutes and are tried again next poll, so chat being down or the stop
# switch never holds back the sections after them (a new approval waits at most one poll).
OFFICE_ACT = dict(ACT, schedule_to_close_timeout=timedelta(minutes=2))


async def wait_for_poke(run, poll: timedelta = POLL):
    """The next poll, or sooner when poked (D-161). A poke only wakes the wait: the facts and the owner's approval are
    read again exactly as after the timer, so a forged or duplicate poke can cause one extra read, never an action.
    From D-161 on, a poked run waits SETTLE before it reads; pokes in the meantime are the same look (coalesced)."""
    try:
        await workflow.wait_condition(lambda: run.poked, timeout=poll)
    except asyncio.TimeoutError:
        pass
    if run.poked and workflow.patched(D161):
        await workflow.sleep(SETTLE)
    run.poked = False


async def say(name: str, args: list, options: dict = ACT) -> bool:
    """A post (`tell_owner`, `tell_crew`) whose lasting failure, chat down or the stop switch on, is reported to the
    caller instead of failing the workflow (D-140, F-1). Returns whether it was posted."""
    try:
        await workflow.execute_activity(name, args=args, **options)
        return True
    except ActivityError:
        return False


def situation_line(status: str) -> str:
    """A delivery's situation as noted on its card (D-151): a failure retried every poll is one situation, whatever
    the error text of each attempt."""
    head, retrying, _ = status.partition(" failed, retrying next poll")
    return head + retrying if retrying else status


def run_of(outcome) -> int | None:
    """The GitHub run id a dispatch returned (`dispatched:<id>`, `already started:<id>`), when GitHub gave one (B-3)."""
    tail = outcome.rpartition(":")[2] if isinstance(outcome, str) and ":" in outcome else ""
    return int(tail) if tail.isdigit() else None


def reminder_id(*parts) -> str:
    return "remind-" + "-".join(str(p).replace("/", ".").replace("#", "-").replace(" ", "_") for p in parts)


async def remind(wid: str, message: dict, since: str):
    """Start the owner's reminder timers for one decision (V2). Abandoned on close, so it outlives continue-as-new."""
    try:
        await workflow.start_child_workflow(ReminderWorkflow.run, args=[message, since], id=wid,
                                            id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                                            parent_close_policy=workflow.ParentClosePolicy.ABANDON)
    except WorkflowAlreadyStartedError:
        pass


async def settle(wid: str):
    """The owner acted: cancel the reminder's remaining timers. A reminder that already ended is fine."""
    try:
        await workflow.get_external_workflow_handle(wid).signal(ReminderWorkflow.settle)
    except Exception:  # noqa: BLE001  the reminder has finished; nothing is left to stop
        pass


@workflow.defn
class ReminderWorkflow:
    """V2 "nothing to chase": a decision that still waits on the owner is posted again once after 24 hours and once
    after 72 hours, the same one-shape post marked as a reminder with how long it has waited. Two durable timers, no
    polling. The workflow that raised the decision signals `settle` as soon as the owner acts (label, merge, close).
    It holds no authority: it can only re-post through `tell_owner`, which is silent while the office is stopped."""

    def __init__(self):
        self.settled = False

    @workflow.signal
    def settle(self):
        self.settled = True

    @workflow.run
    async def run(self, message: dict, since: str) -> str:
        start = datetime.fromisoformat(since.replace("Z", "+00:00"))
        for i, (after, label) in enumerate(REMIND_AFTER):
            if i + 1 < len(REMIND_AFTER) and start + REMIND_AFTER[i + 1][0] <= workflow.now():
                continue  # long overdue (an old draft pull request): only the latest stage is posted
            try:
                await workflow.wait_condition(lambda: self.settled, timeout=max(start + after - workflow.now(), timedelta(0)))
                return "settled"
            except asyncio.TimeoutError:
                pass
            try:
                await workflow.execute_activity("tell_owner", {**message, "reminder": label,
                                                               "waited": waited(since, iso(workflow.now()))}, **NUDGE)
            except ActivityError:
                pass  # stopped or chat down: skipped, never repeated more often
        return "reminded"


@workflow.defn
class DeliveryWorkflow:
    """Delivers one approved issue until its pull request is merged or the issue is closed."""

    def __init__(self):
        self.poked = False
        self.status = "starting"
        self.reminder = None  # {"key", "id"}: the reminder timers of the decision the owner was last asked
        self.asked = set()

    @workflow.signal
    def poke(self):
        self.poked = True

    @workflow.query
    def situation(self) -> str:
        return self.status

    @workflow.run
    async def run(self, repo: str, issue: int, owner: str, state: dict | None = None) -> str:
        state = state or fresh()
        self.reminder = state.pop("reminder", None)  # kept apart, so a re-approval's fresh state does not orphan it
        card = None
        for _ in range(DAY if workflow.patched(D129) else 500):  # then continue as new: bounded history, current code
            try:
                facts = await workflow.execute_activity("issue_facts", args=[repo, issue, owner], **READ)
                state["told"] = [k for k in state["told"] if k != "unavailable"]
            except ActivityError:  # GitHub is down: never treated as approved or done; tell the owner once
                facts = None
                await self.tell(state, repo, issue, {"situation": "state-unavailable", "key": "unavailable"}, None)
            card = card or await self.attempt("ensure_card", repo, issue)  # the parked tracking card (D-100)
            if facts and card:
                facts["owner"] = owner
                self.asked = set()
                ordering = workflow.patched(D147)
                steps = decide(state, facts, iso(workflow.now()), outcomes=workflow.patched(D135), ordering=ordering)
                for kind, args in steps:
                    if kind in ("complete", "close"):
                        if await self.attempt("finish_card", card, args.get("url", ""), args.get("reason", "")) is not None:
                            self.status = f"merged {args['url']}" if kind == "complete" else "closed"
                            await self.unremind()
                            return self.status
                    elif kind in ("wait", "hold"):
                        self.status = args["why"]
                    elif kind == "tell":
                        await self.tell(state, repo, issue, args, facts)
                    elif kind == "unlabel":
                        await self.attempt("remove_label", repo, issue, args["label"], state["approved_at"])
                    elif kind == "dispatch":
                        await self.dispatch(state, facts, args)
                    elif kind == "card" and workflow.patched(D132):  # D-132: Product explains a reviewed fork change
                        self.status = "waiting for Product's explainer"
                        if await self.attempt("open_card", args) == "over-budget":
                            await self.tell(state, repo, issue, {"situation": "budget", "persona": "pm",
                                                                 "key": f"budget pm {iso(workflow.now())[:10]}"}, facts)
                if ordering and not workflow.patched(D151):  # D-151 notes every situation, holds included
                    await self.note_hold(state, card, next((a["why"] for k, a in steps if k == "hold"), None))
                if self.reminder and self.reminder["key"] not in self.asked:
                    await self.unremind()  # the owner acted: the decision is no longer asked
            if card and workflow.patched(D151):
                await self.note_situation(state, card)
            await wait_for_poke(self)
        workflow.continue_as_new(args=[repo, issue, owner, {**state, "reminder": self.reminder}])

    async def note_hold(self, state, card, why):
        """D-147: the ordering ledger on the tracking card. Each new hold, and its release, is noted once; a failed
        note (the stop switch, the board down) gives up within ten minutes and is tried again next poll."""
        if why == state.get("held"):
            return
        text = f"held: {why}" if why else f"released: no longer {state['held']}"
        if await say("note_delivery", [card, text], NUDGE):
            state["held"] = why

    async def note_situation(self, state, card):
        """D-151: the delivery's situation on its tracking card, the one place the Chief of staff reads delivery status
        from (with GitHub). Written once per change, from the workflow's own fixed wording (rules, posts' situation
        names, refs); a retrying failure is one situation whatever its error text. At most NOTES_A_DAY a day: the last
        one says so, and GitHub stays the authority. A failed note gives up within ten minutes and is tried next poll."""
        text = situation_line(self.status)
        if text == state.get("noted"):
            return
        day = iso(workflow.now())[:10]
        count = (state.get("notes") or {}).get(day, 0)
        if count >= NOTES_A_DAY:
            return
        line = text if count < NOTES_A_DAY - 1 else f"{text} (changing often: later changes are noted from tomorrow; GitHub has the latest)"
        if await say("note_delivery", [card, line, "Situation"], NUDGE):
            state["noted"], state["notes"] = text, {day: count + 1}

    async def unremind(self):
        if self.reminder:
            await settle(self.reminder["id"])
            self.reminder = None

    async def attempt(self, name, *args):
        """An activity whose lasting failure (the stop switch, the board or GitHub down for an hour) is retried at the
        next poll instead of failing the workflow. Returns None on failure."""
        try:
            return await workflow.execute_activity(name, args=list(args), **ACT) or True
        except ActivityError as e:
            self.status = f"{name} failed, retrying next poll: {getattr(e.cause, 'message', e)}"
            return None

    async def tell(self, state, repo, issue, args, facts):
        self.status = f"needs the owner: {args['situation']}"
        self.asked.add(args["key"])
        if args["key"] in state["told"]:
            return
        message = {**args, "repo": repo, "issue": issue}
        if facts:
            message.update(title=facts["title"], url=facts["url"])
        if await self.attempt("tell_owner", message):  # said once; a failed post is tried again next poll
            state["told"] = state["told"][-50:] + [args["key"]]
            if args["situation"] in REMINDED and workflow.patched(D129):
                await self.unremind()
                self.reminder = {"key": args["key"], "id": reminder_id(workflow.info().workflow_id, args["key"])}
                await remind(self.reminder["id"], message, iso(workflow.now()))

    async def dispatch(self, state, facts, args):
        at = iso(workflow.now())
        # B-3: runs of the same name already visible now can never be this dispatch's run (a stale run, clock skew)
        pool = facts.get("reviews", []) if args["mode"] == "review" else facts.get("runs", [])
        seen = [r["id"] for r in pool if r.get("id") and r.get("mode", "review") == args["mode"] and r.get("pr") == args["pr"]]
        request = {"repo": facts["repo"], "issue": facts["issue"], "mode": args["mode"], "pr": args["pr"],
                   "ref": facts["default_branch"], "approved_at": state["approved_at"], "at": at, "seen": seen}
        try:
            outcome = await workflow.execute_activity("dispatch", request, **ACT)
        except ActivityError as e:  # not approved any more, or the office is stopped: decide again next poll
            self.status = f"dispatch refused: {getattr(e.cause, 'message', e)}"
            return
        if outcome == "busy":  # concurrency caps (activities.MAX_ENGINEERS)
            self.status = "waiting for a free Engineer"
            return
        if outcome == "over-budget":  # spend caps (D-128): nothing dispatched, the owner told once a day
            persona = "reviewer" if args["mode"] == "review" else "engineer"
            await self.tell(state, facts["repo"], facts["issue"],
                            {"situation": "budget", "key": f"budget {persona} {at[:10]}", "persona": persona}, facts)
            return
        if args["mode"] == "implement":
            state["implement"] += 1
        elif args["mode"] in ("fix", "supersede"):
            n = str(args["pr"])
            state["fix"][n] = state["fix"].get(n, 0) + 1
        state["pending"] = {"mode": args["mode"], "pr": args["pr"], "at": at,
                            "head": facts["pr"]["head"] if args["mode"] in ("fix", "supersede") else None}
        run = run_of(outcome)
        if run:  # B-3: the run GitHub created for this dispatch, matched by id (rules.decide)
            state["pending"]["run_id"] = run
        elif seen:
            state["pending"]["seen"] = seen
        self.status = f"dispatched {args['mode']}"


@workflow.defn
class DraftWorkflow:
    """The draft outbox (D-123): one completed outbox card becomes one propose-draft dispatch, or one report.

    Returns "proposed", "rejected", "failed", "over-budget" or "unavailable". The office marks the card handled on
    all but the last two, so a GitHub outage never loses a draft, and passes the time of the first attempt so a retry
    finds an earlier dispatch. D-133: dispatched is not done. It waits for the propose-draft run and says "proposed"
    only once the `[draft]` pull request changing the path is open; a failed run, or a run that opened no pull
    request, is retried once, then the owner is told ("failed"). Never more than two runs per draft."""

    @workflow.run
    async def run(self, card_id: str, first_at: str) -> str:
        draft_act = dict(start_to_close_timeout=timedelta(minutes=3), schedule_to_close_timeout=timedelta(minutes=10),
                         retry_policy=ACT["retry_policy"])
        try:
            card = await workflow.execute_activity("read_card", card_id, **READ)
            routed = route(card.get("assignee"), card.get("title"), card.get("result"))
            if routed is None:
                return "rejected"  # not an outbox card after all
            if isinstance(routed, Rejected):
                await workflow.execute_activity("tell_owner", {"situation": "draft-rejected", "title": json.dumps(card["title"]),
                                                               "reason": routed.reason, "key": card_id}, **ACT)
                await workflow.execute_activity("tell_crew", args=[f"Draft not proposed ({routed.reason})", card["title"]], **ACT)
                return "rejected"
            outcome = await workflow.execute_activity("dispatch_draft", {"card": card_id, **routed._asdict(), "at": first_at},
                                                      **draft_act)
        except ActivityError:
            return "unavailable"
        if outcome == "over-budget":  # spend caps (D-128): not proposed, retried by the office, the owner told once
            return "over-budget"
        if workflow.patched(D133):
            return await self.confirm(card_id, card, routed, first_at)
        await say("tell_crew", [f"Draft proposed for {routed.path}", routed.title])  # D-140: a lost feed line is not a failure
        return "proposed"

    async def confirm(self, card_id, card, routed, first_at) -> str:
        """D-133: wait for the propose-draft run, then report "proposed" only when its pull request is open. One retry
        for a run that failed, opened no pull request or never started; a run still going after DRAFT_WAIT is not
        doubled. The runs since `first_at` are counted on GitHub, so a restarted workflow never dispatches a third."""
        draft_act = dict(start_to_close_timeout=timedelta(minutes=3), schedule_to_close_timeout=timedelta(minutes=10),
                         retry_policy=ACT["retry_policy"])
        skip, polls, grace, retried = 0, 0, False, False  # skip: runs of the attempt before, counted, not timed
        while True:
            await workflow.sleep(DRAFT_POLL)
            try:
                seen = await workflow.execute_activity("draft_status", {"path": routed.path, "at": first_at}, **READ)
            except ActivityError:
                return "unavailable"
            if seen["pr"]:
                await say("tell_crew", [f"Draft proposed for {routed.path}", routed.title])  # D-140: never fails the draft
                return "proposed"
            polls += 1
            current = seen["runs"][skip:]
            finished = bool(current) and current[-1]["status"] == "completed"
            if finished and not grace:
                grace = True  # the pull request can show a moment after its run ends: look once more
                continue
            if not finished and polls < DRAFT_WAIT:
                continue
            running = bool(current) and not finished
            why = ("failed" if current[-1]["conclusion"] != "success" else "opened no pull request") if finished else \
                "did not finish in 20 minutes" if running else "never started"
            if running or retried or len(seen["runs"]) >= 2:  # never a run beside a live one, never a third run
                why += "" if running else " twice"  # the one retry is spent
                last = current[-1]["url"] if current else (seen["runs"][-1]["url"] if seen["runs"] else "")
                if not await say("tell_owner", [{
                        "situation": "draft-failed", "title": json.dumps(card["title"]), "path": routed.path, "why": why,
                        "last_run": last, "key": card_id}]):
                    return "unavailable"  # D-140 (F-1): stopped or chat down; the office tries the draft again next
                    # poll, and the runs since `first_at` on GitHub keep it from dispatching a third
                await say("tell_crew", [f"Draft not proposed (the propose-draft run {why})", card["title"]])
                return "failed"
            skip, polls, grace, retried = len(seen["runs"]), 0, False, True
            try:  # the one retry, idempotent by its own dispatch time
                await workflow.execute_activity("dispatch_draft", {"card": card_id, **routed._asdict(), "at": iso(workflow.now())},
                                                **draft_act)
            except ActivityError:
                return "unavailable"


@workflow.defn
class RequestWorkflow:
    """The progress ledger of one multi-step request: a `Request:` parent card and the child cards the Chief of staff
    opened for it. The `ledger` query returns step, owner persona, state and links; each change is also noted on the
    parent card, where the Chief of staff reads it with its board tools. Ends when the parent card is closed."""

    def __init__(self):
        self.rows: list = []
        self.noted: list = []  # the rows last written to the parent card

    @workflow.query
    def ledger(self) -> list:
        return self.rows

    @workflow.run
    async def run(self, card_id: str, graph: dict | None = None, state: dict | None = None) -> str:
        if graph is not None:  # D-154: a `Case:` parent, started only by code that has the cases section
            return await self.case(card_id, graph, state)
        told = False
        for _ in range(DAY if workflow.patched(D129) else 1000):
            try:
                request = await workflow.execute_activity("read_request", card_id, **READ)
            except ActivityError:
                request = None
            if request:
                rows = [{"step": c["title"], "owner": c.get("assignee") or "", "state": c["status"], "links": c.get("links", [])}
                        for c in request["children"]]
                if rows != self.noted:
                    self.rows = rows
                    try:  # D-140: the board down for an hour is noted again next poll, never a failed ledger
                        await workflow.execute_activity("note_card", args=[card_id, rows], **ACT)
                        self.noted = rows
                    except ActivityError:
                        pass
                if request["status"] in ("done", "archived"):
                    return "closed"
                if rows and not told and all(r["state"] in ("done", "archived") for r in rows):
                    told = await say("tell_crew", ["Request ready: every step is done", request["title"]])  # D-140
            await workflow.sleep(POLL)
        workflow.continue_as_new(card_id)


    async def case(self, card: str, graph: dict, state: dict | None) -> str:
        """D-154: one private case through its pinned journey graph. `cases.decide` chooses; this executes the cards
        and posts it recorded, each kept until its receipt, so a restart re-issues them under the same keys."""
        state = state or {**cases.fresh(graph), "digest": graph["digest"]}
        for _ in range(DAY):
            try:
                facts = await workflow.execute_activity(
                    "read_case", {"card": card, "cards": sorted(set(state["cards"].values()))}, **READ)
            except ActivityError:
                facts = None  # the board or chat is down: decided again next poll, never "nothing to do"
            if facts:
                if facts["status"] in ("done", "archived"):
                    return "closed"
                steps = cases.decide(card, state, graph, facts)
                for kind, args in cases.pending(state):
                    try:
                        if kind == "open":
                            cases.opened(state, args["key"], await workflow.execute_activity("open_case_card", args, **ACT))
                        elif facts["binding"] == "":
                            receipt = await workflow.execute_activity("case_reply", {
                                **args, "channel": facts["channel"], "root": facts["root"]}, **ACT)
                            cases.delivered(state, args["key"], receipt or "")
                    except ActivityError:
                        break  # stopped, or the board or chat is down: the rest waits, in order, for the next poll
                self.rows = [{"step": t["kind"], "owner": t["speaker"], "state": state["stage"], "links": []}
                             for t in state["turns"]]
                if any(kind == "end" for kind, _ in steps) and not state["outbox"]:
                    return f"ended {state['outcome']}"
            await workflow.sleep(POLL)
        workflow.continue_as_new(args=[card, graph, state])


@workflow.defn
class SupervisorWorkflow:
    """Supervises one Hermes persona card that Hermes blocked or gave up on for a transient reason (a crash, a failed
    model request, a timeout; `rules.transient_block`). Hermes stops after its `failure_limit` (2); this re-queues the
    card with `hermes kanban unblock` after 5, 15 and 45 minutes and 2 hours of backoff, each time only if the card's
    persona is within its spend cap (D-128), then tells the owner once with options. Ends when the card is done,
    archived or blocked deliberately. A re-queue is not an approval: the card's own persona does the same work again."""

    @workflow.run
    async def run(self, card: str, persona: str, title: str, attempts: int = 0) -> str:
        due, self.told_budget = None, False
        for _ in range(300):
            try:
                c = await workflow.execute_activity("card_state", card, **READ)
            except ActivityError:
                c = None
            now = workflow.now()
            if c:
                if c["status"] in ("done", "archived") or (c["status"] == "blocked" and not c["transient"]):
                    return "settled"
                if c["status"] != "blocked":
                    due = None  # re-queued and working: watch it
                elif due is None:
                    due = now + (BACKOFF[attempts] if attempts < len(BACKOFF) else timedelta(0))
                elif now >= due:
                    try:
                        due = await self.act(card, persona, title, attempts)
                    except ActivityError:  # the office is stopped, or the board or chat is down: not counted, tried later
                        due = POLL
                    if due is None:
                        return "told the owner"
                    attempts, due = (attempts + 1, None) if due == timedelta(0) else (attempts, now + due)
            await workflow.sleep(max(due - now, timedelta(seconds=1)) if due else POLL)
        workflow.continue_as_new(args=[card, persona, title, attempts])

    async def act(self, card, persona, title, attempts):
        """Re-queue the card (returns 0), wait for the budget (returns the wait), or, past the cap, tell the owner once
        (returns None)."""
        message = {"title": json.dumps(title), "persona": persona, "card": card}
        if attempts >= len(BACKOFF):
            await workflow.execute_activity("tell_owner", {**message, "situation": "card-stuck", "attempts": attempts,
                                                           "key": f"card-stuck {card}"}, **ACT)
            return None
        if await workflow.execute_activity("budget", persona, **READ) != "ok":
            if not self.told_budget:  # D-128: nothing re-queued over the cap; said once
                await workflow.execute_activity("tell_owner", {**message, "situation": "budget", "key": card}, **ACT)
                self.told_budget = True
            return timedelta(hours=1)
        await workflow.execute_activity("unblock_card", args=[
            card, f"re-queued by the supervisor after a transient failure ({attempts + 1} of {len(BACKOFF)})"], **ACT)
        return timedelta(0)


@workflow.defn
class ContributionWorkflow:
    """D-132: watches one upstream pull request the owner opened with `deftfolk contribute publish`, read-only, until it
    is merged or closed. New maintainer feedback (reviews, review comments, conversation comments, failed checks) opens
    one `Review round:` card for Product, which writes a fix spec in the fork and drafted replies for the owner; the
    owner approves the spec with `agent:ready` and later runs `deftfolk contribute push` and `reply` themselves. The
    owner is reminded after 1 and 3 days while the maintainers wait (ReminderWorkflow), settled when the owner pushes.
    It holds no authority and writes nothing upstream: its only writes are a board card and posts, both refused while
    the office is stopped, and no card is opened over Product's spend cap (D-128)."""

    def __init__(self):
        self.status = "starting"
        self.poked = False

    @workflow.signal
    def poke(self):
        self.poked = True

    @workflow.query
    def situation(self) -> str:
        return self.status

    @workflow.run
    async def run(self, record: dict, owner: str, state: dict | None = None) -> str:
        state = state or {"seen": [], "rounds": 0, "told": [], "reminder": None}
        url = f"https://github.com/{record['upstream']}/pull/{record['number']}"
        for _ in range(DAY):  # then continue as new with the same state: bounded history
            try:
                facts = await workflow.execute_activity("upstream_pr", args=[record["upstream"], record["number"]], **READ)
            except ActivityError:
                facts, self.status = None, "upstream unreadable, retrying"
            if facts and facts["state"] in ("merged", "closed"):
                if await self.say("tell_crew", [f"Contribution {facts['state']}", f"{record['upstream']}#{record['number']}"]):
                    await self.unremind(state)
                    await self.say("tell_owner", [{"situation": "contribution-closed", "outcome": facts["state"],
                                                   "title": facts["title"], "pr_url": url, "key": f"closed {url}"}])
                    self.status = facts["state"]
                    return facts["state"]
            elif facts:
                if state["reminder"] and facts["head"] != state["reminder"]["head"]:
                    await self.unremind(state)  # the owner pushed a new round: the maintainers are answered
                new = [i for i in facts["feedback"] if i["id"] not in state["seen"]]
                self.status = "watching" if not new else "new feedback"
                if new:
                    await self.round(record, state, facts, new, url)
            try:
                await workflow.wait_condition(lambda: self.poked, timeout=POLL)
            except asyncio.TimeoutError:
                pass
            self.poked = False
        workflow.continue_as_new(args=[record, owner, state])

    async def round(self, record, state, facts, new, url):
        card = round_card(record, new)
        try:
            opened = await workflow.execute_activity("open_card", card, **ACT)
        except ActivityError as e:  # stopped, or the board is down: nothing is marked seen, tried next poll
            self.status = f"review round not opened yet: {getattr(e.cause, 'message', e)}"
            return
        if opened == "over-budget":
            key = f"budget pm {iso(workflow.now())[:10]}"
            if key not in state["told"] and await self.say("tell_owner", [{"situation": "budget", "persona": "pm", "key": key,
                                                                           "url": url}]):
                state["told"] = state["told"][-20:] + [key]
            self.status = "review round waits for Product's budget"
            return
        state["seen"] = (state["seen"] + [i["id"] for i in new])[-500:]
        state["rounds"] += 1
        self.status = f"review round {state['rounds']} opened"
        await self.say("tell_crew", [f"Review round {state['rounds']} opened", f"{record['upstream']}#{record['number']}"])
        message = {"situation": "upstream-feedback", "title": facts["title"], "pr_url": url, "key": card["key"]}
        if await self.say("tell_owner", [message]):
            await self.unremind(state)
            state["reminder"] = {"id": reminder_id("contrib", record["upstream"], record["number"], state["rounds"]),
                                 "head": facts["head"]}
            await remind(state["reminder"]["id"], message, iso(workflow.now()))

    async def say(self, name, args):
        try:
            await workflow.execute_activity(name, args=args, **NUDGE)
            return True
        except ActivityError:
            return False  # stopped or chat down: said later, or not at all for a crew line

    async def unremind(self, state):
        if state.get("reminder"):
            await settle(state["reminder"]["id"])
            state["reminder"] = None


@workflow.defn
class OfficeWorkflow:
    """The starter: every poll, start a delivery for each newly labelled issue, announce new specs once (V2), and
    turn newly completed draft cards into draft workflows. Its memory is carried across continue-as-new.

    D-140 (B-1): nothing one section does can fail or hold the office. Drafts run beside it as abandoned child
    workflows whose outcome is read on a later poll; every section is guarded, and a failing one is said once on #crew
    and tried again every poll; the office's own posts give up after two minutes. Runs started on older code keep the
    old path until they continue as new."""

    def __init__(self):
        self.isolated = False
        self.poked = False  # D-161: a GitHub event (issues, pull requests) asks for a look now
        self.drafting = {}  # card id: the handle of its running DraftWorkflow, started by this run (D-140)

    @workflow.signal
    def poke(self):
        """D-161: look now. Carries nothing; the sections read GitHub and the board as on every poll."""
        self.poked = True

    @workflow.run
    async def run(self, repos: list, owner: str, memory: dict | None = None) -> None:
        memory = memory or {"started": [], "announced": [], "drafted": [], "trying": {}, "requests": [], "primed": False}
        self.isolated = workflow.patched(D140)
        polls = 0
        while True:
            sections = [self.deliveries, self.specs, self.requests, self.drafts]
            if workflow.patched(D129):
                sections += [self.draft_prs, self.cards]
            if workflow.patched(D132):
                sections += [self.contributions]
            if workflow.patched(D154):
                sections += [self.cases]
            if self.isolated:
                await self.guarded(sections, repos, owner, memory)
            else:
                for section in sections:
                    try:  # sections are independent: an outage in one never holds back the others
                        await section(repos, owner, memory)
                    except (ActivityError, ChildWorkflowError):
                        pass  # the delivery workflows report GitHub outages; this section tries again next poll
            if workflow.patched(D161):
                await wait_for_poke(self)
            else:
                await workflow.sleep(POLL)
            polls += 1
            # Continue as new after 200 polls, once no draft this run started is still going (its outcome is read
            # from its handle); a draft that outlives 100 more polls is looked at again by the next run.
            if polls >= 200 and (not self.drafting or polls >= 300):
                break
        workflow.continue_as_new(args=[repos, owner, memory])

    async def guarded(self, sections, repos, owner, memory):
        """D-140: run every section; one that raises anything (an outage, a failed child, a bug) is retried next poll
        and named once on #crew until it works again. Nondeterminism is never swallowed: it must stop the task."""
        failing = memory.setdefault("failing", {})  # section name: whether #crew was told
        for section in sections:
            try:
                await section(repos, owner, memory)
                failing.pop(section.__name__, None)
            except workflow.NondeterminismError:
                raise
            except Exception:  # noqa: BLE001  isolation is the point: the other sections and the office go on
                failing.setdefault(section.__name__, False)
        untold = sorted(name for name, told in failing.items() if not told)
        if untold and await say("tell_crew", ["Office: retrying every poll", "failing: " + ", ".join(untold)], OFFICE_ACT):
            for name in untold:
                failing[name] = True

    async def deliveries(self, repos, owner, memory):
        labelled = await workflow.execute_activity("labelled_issues", repos, **OFFICE_READ)
        keys = [f"{i['repo']}#{i['issue']}@{i['labelled_at']}" for i in labelled]
        for i, key in zip(labelled, keys):
            if key in memory["started"]:
                continue
            try:
                await workflow.start_child_workflow(
                    DeliveryWorkflow.run, args=[i["repo"], i["issue"], owner], id=delivery_id(i['repo'], i['issue']),
                    id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                    parent_close_policy=workflow.ParentClosePolicy.ABANDON)
            except WorkflowAlreadyStartedError:
                pass  # still running: it sees the new approval itself and starts fresh counts
            memory["started"].append(key)
        memory["started"] = [k for k in memory["started"] if k in keys]

    async def specs(self, repos, owner, memory):
        specs = await workflow.execute_activity("spec_ready", repos, **OFFICE_READ)
        keys = [f"{s['repo']}#{s['issue']}" for s in specs]
        for spec, key in zip(specs, keys):
            if key not in memory["announced"]:  # V2: a finished spec reaches the owner once, right away
                message = {"situation": "spec-ready", **spec, "key": key}
                await workflow.execute_activity("tell_owner", message, **(OFFICE_ACT if self.isolated else ACT))
                memory["announced"].append(key)
                if workflow.patched(D129):
                    await remind(reminder_id("spec", key), message, iso(workflow.now()))
        for key in [k for k in memory["announced"] if k not in keys]:  # approved, marked needs:owner or closed
            if workflow.patched(D129):
                await settle(reminder_id("spec", key))
        memory["announced"] = [k for k in memory["announced"] if k in keys]

    async def draft_prs(self, repos, owner, memory):
        """V2: an outbox `[draft]` pull request waiting for the owner's merge is reminded after 24 and 72 hours."""
        prs = await workflow.execute_activity("draft_prs", repos, **OFFICE_READ)
        waiting = memory.setdefault("waiting", [])
        for pr in prs:
            if pr["url"] not in waiting:
                await remind(reminder_id("draft", pr["url"].split("github.com/")[-1]), {
                    "situation": "draft-pr", "title": pr["title"], "pr_url": pr["url"], "key": pr["url"]}, pr["created"])
                waiting.append(pr["url"])
        for url in [u for u in waiting if u not in {p["url"] for p in prs}]:  # merged or closed
            await settle(reminder_id("draft", url.split("github.com/")[-1]))
        memory["waiting"] = [u for u in waiting if u in {p["url"] for p in prs}]

    async def cards(self, repos, owner, memory):
        """Persona cards Hermes gave up on for a transient reason get a supervisor (SupervisorWorkflow)."""
        stuck = await workflow.execute_activity("stuck_cards", **OFFICE_READ)
        seen = memory.setdefault("supervised", [])
        for c in stuck:
            if c["id"] not in seen:
                try:
                    await workflow.start_child_workflow(
                        SupervisorWorkflow.run, args=[c["id"], c["assignee"] or "", c["title"]], id=f"supervise-{c['id']}",
                        id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE, parent_close_policy=workflow.ParentClosePolicy.ABANDON)
                except WorkflowAlreadyStartedError:
                    pass  # already watching it, between re-queues
                seen.append(c["id"])
        memory["supervised"] = [i for i in seen if i in {c["id"] for c in stuck}]

    async def contributions(self, repos, owner, memory):
        """D-132: one ContributionWorkflow per upstream pull request the owner opened with `deftfolk contribute`."""
        records = await workflow.execute_activity("open_contributions", **OFFICE_READ)
        seen = memory.setdefault("contributions", [])
        for record in records:
            wid = contribution_id(record["upstream"], record["number"])
            if wid not in seen:
                try:
                    await workflow.start_child_workflow(
                        ContributionWorkflow.run, args=[record, owner], id=wid,
                        id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
                        parent_close_policy=workflow.ParentClosePolicy.ABANDON)
                except WorkflowAlreadyStartedError:
                    pass
                seen.append(wid)
        memory["contributions"] = [w for w in seen if w in {contribution_id(r["upstream"], r["number"]) for r in records}]

    async def requests(self, repos, owner, memory):
        requests = await workflow.execute_activity("open_requests", **OFFICE_READ)
        for card in requests:
            if card not in memory["requests"]:
                try:
                    await workflow.start_child_workflow(RequestWorkflow.run, card, id=f"request-{card}",
                                                        parent_close_policy=workflow.ParentClosePolicy.ABANDON)
                except WorkflowAlreadyStartedError:
                    pass
                memory["requests"].append(card)
        memory["requests"] = [c for c in memory["requests"] if c in requests]

    async def cases(self, repos, owner, memory):
        """D-154: the host's intake turns the owner's new posts in the case channel into `Case:` parents, then each
        open parent gets a case ledger; both activities do nothing while DEFTFOLK_CASES is off.
        The field graph is read once here, by an activity, and pinned as the case's input."""
        await workflow.execute_activity("case_intake", **OFFICE_ACT)
        open_cases = await workflow.execute_activity("open_cases", **OFFICE_READ)
        followed = memory.setdefault("cases", [])
        for card in open_cases:
            if card not in followed:
                graph = await workflow.execute_activity("case_graph", "field", **OFFICE_READ)
                try:
                    await workflow.start_child_workflow(RequestWorkflow.run, args=[card, graph], id=f"case-{card}",
                                                        parent_close_policy=workflow.ParentClosePolicy.ABANDON)
                except WorkflowAlreadyStartedError:
                    pass
                followed.append(card)
        memory["cases"] = [c for c in followed if c in open_cases]

    async def drafts(self, repos, owner, memory):
        cards = await workflow.execute_activity("done_draft_cards", **OFFICE_READ)
        if self.isolated:
            return await self.draft_children(cards, memory)
        for card in cards:
            if card in memory["drafted"]:
                continue
            if not memory["primed"]:  # the first tick records existing cards silently, like the #crew feed
                memory["drafted"].append(card)
                continue
            first = memory["trying"].setdefault(card, iso(workflow.now()))
            outcome = await workflow.execute_child_workflow(  # the card id is the idempotency key (D-123)
                DraftWorkflow.run, args=[card, first], id=f"draft-{card}", id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE)
            if outcome in ("unavailable", "over-budget"):  # never marked proposed; reported once, retried every poll
                if memory["trying"].get(card + " told") is None:
                    if outcome == "unavailable":
                        await workflow.execute_activity("tell_crew", args=["Draft waiting: GitHub is unavailable, retrying", card], **ACT)
                    else:
                        await workflow.execute_activity("tell_owner", {"situation": "budget", "persona": "draft outbox",
                                                                       "key": card}, **ACT)
                    memory["trying"][card + " told"] = first
                continue
            memory["drafted"].append(card)
            memory["trying"].pop(card, None)
            memory["trying"].pop(card + " told", None)
        memory["drafted"] = [c for c in memory["drafted"] if c in cards]
        memory["primed"] = True

    async def draft_children(self, cards, memory):
        """D-140 (F-1, F-2): each new outbox card gets a DraftWorkflow beside the office (abandoned, so it outlives
        continue-as-new), and the office goes on at once. A finished draft is read from its handle on a later poll:
        "unavailable", "over-budget" or a failed draft workflow is reported once and started again (the card id and
        the first attempt's time keep it idempotent, D-123, D-133); anything else marks the card handled."""
        for card, handle in list(self.drafting.items()):
            if not handle.done():
                continue
            del self.drafting[card]
            try:
                outcome = handle.result()
            except Exception:  # noqa: BLE001  ChildWorkflowError: the draft workflow failed; tried again below
                outcome = "unavailable"
            if outcome in ("unavailable", "over-budget"):  # never marked proposed; reported once, retried every poll
                if memory["trying"].get(card + " told") is None:
                    told = await say("tell_crew", ["Draft waiting: GitHub or chat is unavailable, retrying", card], OFFICE_ACT) \
                        if outcome == "unavailable" else \
                        await say("tell_owner", [{"situation": "budget", "persona": "draft outbox", "key": card}], OFFICE_ACT)
                    if told:
                        memory["trying"][card + " told"] = memory["trying"].get(card, "")
                continue
            memory["drafted"].append(card)
            memory["trying"].pop(card, None)
            memory["trying"].pop(card + " told", None)
        for card in cards:
            if card in memory["drafted"] or card in self.drafting:
                continue
            if not memory["primed"]:  # the first tick records existing cards silently, like the #crew feed
                memory["drafted"].append(card)
                continue
            first = memory["trying"].setdefault(card, iso(workflow.now()))
            try:  # the card id is the idempotency key (D-123); recorded only once it has started (F-5)
                self.drafting[card] = await workflow.start_child_workflow(
                    DraftWorkflow.run, args=[card, first], id=f"draft-{card}", id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                    parent_close_policy=workflow.ParentClosePolicy.ABANDON)
            except WorkflowAlreadyStartedError:
                pass  # a draft an earlier office run started is still going: looked at again next poll
        memory["drafted"] = [c for c in memory["drafted"] if c in cards]
        memory["primed"] = True


WORKFLOWS = [DeliveryWorkflow, DraftWorkflow, RequestWorkflow, OfficeWorkflow, ReminderWorkflow, SupervisorWorkflow,
             ContributionWorkflow]
