"""Delivery, office and draft workflows on Temporal (D-112, D-124). Replaces the per-tick delivery loop (D-100).

One `DeliveryWorkflow` per approved issue (`delivery-<owner>.<repo>-<issue>`) keeps its own attempt counts, waits with
timers, and asks activities to read GitHub, dispatch runs, post to the owner and move the card. It holds no authority:
the dispatch activity re-reads the owner's approval from GitHub before every run, and the Engineer gates itself again
(D-108). The rules themselves are the pure `rules.decide`; owner posts are rendered by `posts.render`.
"""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import ActivityError, WorkflowAlreadyStartedError

with workflow.unsafe.imports_passed_through():
    from draft_path import Rejected, route
    from rules import POLL, decide, delivery_id, fresh, iso

TASK_QUEUE = "deftfolk"

READ = dict(start_to_close_timeout=timedelta(minutes=3), schedule_to_close_timeout=timedelta(minutes=30),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=10), maximum_interval=timedelta(minutes=5)))
OFFICE_READ = dict(READ, schedule_to_close_timeout=timedelta(minutes=5))  # one slow section must not hold the rest
ACT = dict(start_to_close_timeout=timedelta(minutes=3), schedule_to_close_timeout=timedelta(hours=1),
           retry_policy=RetryPolicy(initial_interval=timedelta(seconds=10), maximum_interval=timedelta(minutes=5),
                                    non_retryable_error_types=["NotApproved"]))


@workflow.defn
class DeliveryWorkflow:
    """Delivers one approved issue until its pull request is merged or the issue is closed."""

    def __init__(self):
        self.poked = False
        self.status = "starting"

    @workflow.signal
    def poke(self):
        self.poked = True

    @workflow.query
    def situation(self) -> str:
        return self.status

    @workflow.run
    async def run(self, repo: str, issue: int, owner: str, state: dict | None = None) -> str:
        state = state or fresh()
        card = None
        for _ in range(500):  # then continue as new, so the history stays small over weeks of waiting
            try:
                facts = await workflow.execute_activity("issue_facts", args=[repo, issue, owner], **READ)
                state["told"] = [k for k in state["told"] if k != "unavailable"]
            except ActivityError:  # GitHub is down: never treated as approved or done; tell the owner once
                facts = None
                await self.tell(state, repo, issue, {"situation": "state-unavailable", "key": "unavailable"}, None)
            card = card or await self.attempt("ensure_card", repo, issue)  # the parked tracking card (D-100)
            if facts and card:
                facts["owner"] = owner
                for kind, args in decide(state, facts, iso(workflow.now())):
                    if kind in ("complete", "close"):
                        if await self.attempt("finish_card", card, args.get("url", ""), args.get("reason", "")) is not None:
                            self.status = f"merged {args['url']}" if kind == "complete" else "closed"
                            return self.status
                    elif kind == "wait":
                        self.status = args["why"]
                    elif kind == "tell":
                        await self.tell(state, repo, issue, args, facts)
                    elif kind == "unlabel":
                        await self.attempt("remove_label", repo, issue, args["label"], state["approved_at"])
                    elif kind == "dispatch":
                        await self.dispatch(state, facts, args)
            try:  # the next poll, or sooner when poked
                await workflow.wait_condition(lambda: self.poked, timeout=POLL)
            except asyncio.TimeoutError:
                pass
            self.poked = False
        workflow.continue_as_new(args=[repo, issue, owner, state])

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
        if args["key"] in state["told"]:
            return
        message = {**args, "repo": repo, "issue": issue}
        if facts:
            message.update(title=facts["title"], url=facts["url"])
        if await self.attempt("tell_owner", message):  # said once; a failed post is tried again next poll
            state["told"] = state["told"][-50:] + [args["key"]]

    async def dispatch(self, state, facts, args):
        at = iso(workflow.now())
        request = {"repo": facts["repo"], "issue": facts["issue"], "mode": args["mode"], "pr": args["pr"],
                   "ref": facts["default_branch"], "approved_at": state["approved_at"], "at": at}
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
        self.status = f"dispatched {args['mode']}"


@workflow.defn
class DraftWorkflow:
    """The draft outbox (D-123): one completed outbox card becomes one propose-draft dispatch, or one report.

    Returns "proposed", "rejected" or "unavailable". The office marks the card handled only on the first two, so a
    GitHub outage never loses a draft, and passes the time of the first attempt so a retry finds an earlier dispatch."""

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
        await workflow.execute_activity("tell_crew", args=[f"Draft proposed for {routed.path}", routed.title], **ACT)
        return "proposed"


@workflow.defn
class RequestWorkflow:
    """The progress ledger of one multi-step request: a `Request:` parent card and the child cards the Chief of staff
    opened for it. The `ledger` query returns step, owner persona, state and links; each change is also noted on the
    parent card, where the Chief of staff reads it with its board tools. Ends when the parent card is closed."""

    def __init__(self):
        self.rows: list = []

    @workflow.query
    def ledger(self) -> list:
        return self.rows

    @workflow.run
    async def run(self, card_id: str) -> str:
        told = False
        for _ in range(1000):
            try:
                request = await workflow.execute_activity("read_request", card_id, **READ)
            except ActivityError:
                request = None
            if request:
                rows = [{"step": c["title"], "owner": c.get("assignee") or "", "state": c["status"], "links": c.get("links", [])}
                        for c in request["children"]]
                if rows != self.rows:
                    self.rows = rows
                    await workflow.execute_activity("note_card", args=[card_id, rows], **ACT)
                if request["status"] in ("done", "archived"):
                    return "closed"
                if rows and not told and all(r["state"] in ("done", "archived") for r in rows):
                    await workflow.execute_activity("tell_crew", args=["Request ready: every step is done", request["title"]], **ACT)
                    told = True
            await workflow.sleep(POLL)
        workflow.continue_as_new(card_id)


@workflow.defn
class OfficeWorkflow:
    """The starter: every poll, start a delivery for each newly labelled issue, announce new specs once (V2), and
    turn newly completed draft cards into draft workflows. Its memory is carried across continue-as-new."""

    @workflow.run
    async def run(self, repos: list, owner: str, memory: dict | None = None) -> None:
        memory = memory or {"started": [], "announced": [], "drafted": [], "trying": {}, "requests": [], "primed": False}
        for _ in range(200):
            for section in (self.deliveries, self.specs, self.requests, self.drafts):
                try:  # sections are independent: an outage in one never holds back the others
                    await section(repos, owner, memory)
                except ActivityError:
                    pass  # the delivery workflows report GitHub outages; this section tries again next poll
            await workflow.sleep(POLL)
        workflow.continue_as_new(args=[repos, owner, memory])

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
                await workflow.execute_activity("tell_owner", {"situation": "spec-ready", **spec, "key": key}, **ACT)
                memory["announced"].append(key)
        memory["announced"] = [k for k in memory["announced"] if k in keys]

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

    async def drafts(self, repos, owner, memory):
        cards = await workflow.execute_activity("done_draft_cards", **OFFICE_READ)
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


WORKFLOWS = [DeliveryWorkflow, DraftWorkflow, RequestWorkflow, OfficeWorkflow]
