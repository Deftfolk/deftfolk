"""Activities for the delivery, office and draft workflows (D-124). Temporal retries and times out each one.

The logic that guards authority lives here and runs against fakes in the tests: the stop switch (D-108 item 10), the
owner's approval read fresh from GitHub before every dispatch (D-108), the target check (audit 3), idempotent
dispatch (a retried activity never starts a second run), and one-shape owner posts with fixed options (D-114, D-120).
The backends (`LiveGitHub`, `HermesBoard`, `Mattermost`) only move bytes.
"""
import base64
import hashlib
import json
import os
import re
import threading
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from temporalio import activity
from temporalio.exceptions import ApplicationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/chief-of-staff"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/common"))
import activity_feed  # noqa: E402
import draft_path  # noqa: E402
from posts import render  # noqa: E402
import delivery_state as ds  # noqa: E402
from rules import transient_block  # noqa: E402
import cases  # noqa: E402
import thread_binding as tb  # noqa: E402

WORKFLOW_FILE = {"implement": ds.WORKFLOW, "fix": ds.WORKFLOW, "supersede": ds.WORKFLOW, "review": ds.REVIEW_WORKFLOW}
DRAFT_WORKFLOW = "propose-draft.yml"
RELEASE = activity_feed.AUTHORS["[release] "]  # propose-draft opens `[draft]` pull requests with the release App
MAX_ENGINEERS = 2  # Engineer runs at once across all repositories; at most one per repository (as in D-100)
LINK = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(?:issues|pull)/\d+")
DISPATCH_LOCK = threading.Lock()  # one worker process: check-then-dispatch is atomic across workflows
DELIVER_TITLE = re.compile(r"^Deliver ([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")
# D-158: delivery situations that are news for the owner's thread, by the start of the situation the workflow notes.
# Fixed wording only; everything else (waiting, retrying, holds) stays on the tracking card, so retries stay quiet.
MILESTONES = (("dispatched implement", "started"), ("waiting for tests or the review", "pr"), ("dispatched review", "pr"),
              ("reviewer running", "pr"), ("dispatched fix", "fix"), ("dispatched supersede", "fix"))
DRAFT_PREFIXES = tuple(prefix.strip() for prefix, _, _ in draft_path.OUTBOX.values()) + (draft_path.UPSTREAM_PREFIX.strip(), draft_path.DESIGN_PREFIX.strip(), draft_path.PRACTICES_PREFIX.strip())

def delivery_iso(t, seconds=0):
    return (t + timedelta(seconds=seconds)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


BUDGET_PERSONA = {"product": "pm", "release-growth": "release"}  # draft-outbox and workflow names to spend personas

# D-164: the move from the SQLite dev server to PostgreSQL starts every workflow afresh, so a decision the owner was told
# before the move is told again by a new activity, whose dedupe window (B-2) starts at its own schedule. For the first
# CUTOVER_WINDOW after the move, a post also looks back CUTOVER_LOOKBACK before it: the same workflow id, channel, key
# and text found there means the owner already has that post. Reminders' own 1- and 3-day posts fall inside the window.
CUTOVER_LOOKBACK, CUTOVER_WINDOW = timedelta(days=7), timedelta(days=4)


def cutover_time(value):
    """The cut-over time from DEFTFOLK_TEMPORAL_CUTOVER (ISO 8601, UTC), or None when unset or unreadable."""
    try:
        return datetime.fromisoformat((value or "").strip().replace("Z", "+00:00")) if (value or "").strip() else None
    except ValueError:
        return None


def dedupe_since(scheduled, cutover):
    """Where a post's duplicate check starts: the activity's first schedule, or before the cut-over for a post first
    scheduled within CUTOVER_WINDOW after it."""
    if cutover is None or scheduled is None:
        return scheduled
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=timezone.utc)
    if cutover <= scheduled < cutover + CUTOVER_WINDOW:
        return cutover - CUTOVER_LOOKBACK
    return scheduled


def check_budget(persona, now):
    """D-128: spend caps, read fresh before every dispatch. "ok" only when `spend.allowed` (ok or warn); over a cap,
    spend unavailable (no price, no cap, a stale gh-aw ledger, an unreadable state.db), an unknown persona or a missing
    meter are all "over": hard caps fail closed. Paths: DEFTFOLK_CONFIG_DIR, DEFTFOLK_SPEND_LEDGER and HERMES_HOME
    (see crew/scripts/common/spend.py)."""
    try:
        import spend
    except ImportError:
        return "over"
    persona = BUDGET_PERSONA.get(persona, persona)
    if persona not in spend.PERSONAS:
        return "over"
    return "ok" if spend.allowed(spend.check_budget(persona, now)) else "over"


def refuse(message):
    """Not approved, or not a valid target: never retried; the workflow reads the facts again and tells the owner."""
    return ApplicationError(message, type="NotApproved", non_retryable=True)


def config_dir():
    """The owner's local config, mounted read-only (D-128): the crew can read it and never change it."""
    return Path(os.environ.get("DEFTFOLK_CONFIG_DIR") or "/run/deftfolk-config")


def read_json(path, default):
    """A missing file is the default; an unreadable or malformed one raises, so it is never read as "none" (D-122)."""
    if not path.exists():
        return default
    data = json.loads(path.read_text())
    if not isinstance(data, type(default)):
        raise ValueError(f"{path.name}: unexpected content")
    return data


def epoch_iso(value):
    """Board timestamps as ISO 8601 UTC, whether the CLI gives epoch seconds or a string."""
    if isinstance(value, (int, float)):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(value))
    return str(value or "")


CREW = Path(__file__).resolve().parents[1]
CASE_LINE = re.compile(r"^(Channel|Root|Project|Revision):\s*(\S+)\s*$", re.M)


class Activities:
    def __init__(self, github, board, chat, switch, owner, repos=list, config=None, cases=None, threads=None, cutover=None):
        self.github, self.board, self.chat, self.switch, self.owner = github, board, chat, switch, owner
        self.cutover = cutover  # D-164: when Temporal moved to PostgreSQL (a datetime), or None
        self.repos = repos  # read at each call, so a newly connected repository needs no restart
        self.config = Path(config) if config else config_dir()
        self.recent = []
        # D-154: {"enabled", "channel" (the private case channel id), "owner" (the owner's Mattermost user id),
        # "available" (roles the board can run), "doubles" (labelled test doubles, offline only)}
        self.cases = cases or {"enabled": False}
        # D-158: {"owner" (the owner's Mattermost user id), "channels" (team channel ids a request thread may be in),
        # "crew" (the crew bots' usernames, for D-159 hand-off roots)}; without it nothing is posted in threads and
        # delivery reports only to #decisions, as before
        self.threads = threads or {}
        self.bound = {}  # "owner/repo#N": the thread root its spec card is bound to (only found bindings are kept)

    def upstreams(self):
        """D-132: contribution forks and their upstream (config/upstreams.json, written by `deftfolk connect --upstream`)."""
        return read_json(self.config / "upstreams.json", {})

    def running(self):
        if self.switch():  # the stop switch: retried with backoff, so work resumes only after `deftfolk resume`
            raise ApplicationError("the office is stopped", type="OfficeStopped")

    @activity.defn(name="issue_facts")
    def issue_facts(self, repo: str, issue: int, owner: str) -> dict:
        facts = self.github.facts(repo, issue, owner)
        upstream = (self.upstreams().get(repo) or {}).get("upstream")
        if upstream:  # D-132: a contribution fork; a review pass waits for Product's explainer on this head
            facts["upstream"] = upstream
            pr = facts.get("pr")
            facts["explained"] = bool(pr) and self.board.done_since(f"Explain: {repo}#{pr['number']}", pr["head_date"])
        return facts

    @activity.defn(name="open_card")
    def open_card(self, card: dict) -> str:
        """A persona card the process opens (D-132: `Explain:` and `Review round:` for Product). Idempotent by `key`;
        refused while stopped; nothing opened over the persona's spend cap (D-128)."""
        self.running()
        if check_budget(card["assignee"], activity.info().current_attempt_scheduled_time) == "over":
            return "over-budget"
        return self.board.create(card["title"], card["assignee"], card["skill"], card["body"], card["key"])

    @activity.defn(name="open_contributions")
    def open_contributions(self) -> list:
        """Upstream pull requests the owner opened with `deftfolk contribute publish` (config/contributions.json)."""
        return [c for c in read_json(self.config / "contributions.json", {}).get("contributions", [])
                if c.get("state") == "open" and c.get("upstream") and c.get("number")]

    @activity.defn(name="upstream_pr")
    def upstream_pr(self, upstream: str, number: int) -> dict:
        """The upstream pull request, read-only: state, head, maintainer feedback and failed checks (D-132)."""
        return self.github.upstream_pr(upstream, number, self.owner)

    @activity.defn(name="labelled_issues")
    def labelled_issues(self, repos: list) -> list:
        return [{"repo": r, "issue": i["number"], "labelled_at": self.github.label_time(r, i["number"], "agent:ready")}
                for r in repos or self.repos() for i in self.github.labelled(r, "agent:ready")]

    @activity.defn(name="spec_ready")
    def spec_ready(self, repos: list) -> list:
        return [{"repo": r, "issue": i["number"], "url": i["html_url"], "title": ds.quoted(i["title"])}
                for r in repos or self.repos() for i in self.github.labelled(r, "triage:done")
                if not {l["name"] for l in i.get("labels", [])} & {"agent:ready", "needs:owner"}]

    @activity.defn(name="dispatch")
    def dispatch(self, req: dict) -> str:
        self.running()
        repo, issue, mode, pr = req["repo"], req["issue"], req["mode"], req["pr"]
        who, changed_by, approved_at = self.github.approval(repo, issue, self.owner)  # fresh, every time (D-108)
        if who != self.owner or changed_by or approved_at != req["approved_at"]:
            raise refuse(f"{repo}#{issue}: the owner's approval changed (approver {who}, changed by {changed_by})")
        if pr is not None and pr not in self.github.open_agent_prs(repo, issue):
            raise refuse(f"{repo}#{issue}: #{pr} is not an open Engineer pull request that closes this issue")
        found = self.started(req)
        if found:
            return f"already started:{found}" if found is not True else "already started"
        if activity.info().attempt > 1:  # a previous attempt may have dispatched just before a crash: let it show
            for _ in range(6):
                time.sleep(self.github.settle)
                found = self.started(req)
                if found:
                    return f"already started:{found}" if found is not True else "already started"
        if check_budget("reviewer" if mode == "review" else "engineer", activity.info().current_attempt_scheduled_time) == "over":
            return "over-budget"
        inputs = {"pull_request_number": str(pr)} if mode == "review" else \
            {"issue_number": str(issue), "mode": mode, "pull_request_number": "" if pr is None else str(pr)}
        with DISPATCH_LOCK:
            if mode != "review" and self.busy(req):
                return "busy"
            run = self.github.dispatch(repo, WORKFLOW_FILE[mode], req["ref"], inputs)
            if mode != "review":
                self.recent.append(req)
        return f"dispatched:{run}" if run else "dispatched"  # B-3: the workflow matches the run by this id

    def busy(self, req):
        """Bounded concurrency: one Engineer run per repository and MAX_ENGINEERS in all. Counts runs GitHub shows as
        active, plus this worker's dispatches from the last two minutes whose run does not show yet."""
        now = delivery_iso(activity.info().current_attempt_scheduled_time, -120)
        self.recent = [r for r in self.recent if r["at"] >= now and not self.started(r)]
        active = {r: sum(x["status"] in ds.ACTIVE for runs in self.github.engineer_runs(r).values() for x in runs)
                  for r in set(self.repos()) | {req["repo"]}}
        for r in self.recent:
            active[r["repo"]] = active.get(r["repo"], 0) + 1
        return active[req["repo"]] >= 1 or sum(active.values()) >= MAX_ENGINEERS

    def started(self, req):
        """The run of this dispatch, if GitHub shows one: its id, or True for a run without one. A lost dispatch
        response leaves only the name and time to go by (B-3, F-4), so a run of the same name that the workflow already
        saw when it decided (`seen`, a stale run or a skewed clock) never counts as this dispatch's run."""
        seen = set(req.get("seen") or ())
        if req["mode"] == "review":
            runs = [r for r in self.github.review_runs(req["repo"]) if r["pr"] == req["pr"]]
        else:
            runs = [r for r in self.github.engineer_runs(req["repo"]).get(int(req["issue"]), [])
                    if r["mode"] == req["mode"] and r["pr"] == req["pr"]]
        found = [r for r in runs if r["created"] >= req["at"] and not (r.get("id") and r["id"] in seen)]
        return (found[0].get("id") or True) if found else None

    @activity.defn(name="tell_owner")
    def tell_owner(self, message: dict) -> None:
        self.running()  # bots are silent while the office is stopped (AT-15)
        self.post(render(message), "decisions", message.get("key", ""))
        # D-158: a delivery decision also reaches the owner's request thread, once; #decisions keeps the full post.
        # Not a reminder (the thread is told once), not spec-ready (the PM says that in the thread as itself).
        # D-159: spec-ready does reach a hand-off thread the Chief of staff opened, which the PM cannot verify (only the
        # bot in a direct message can read it), so the PM posts nothing there.
        if message.get("repo") and message.get("issue") and not message.get("reminder") \
                and (message.get("situation") != "spec-ready"
                     or (self.thread_for(message["repo"], message["issue"]) or {}).get("handoff")):
            self.thread_say(message["repo"], message["issue"], f"decision-{message['situation']}-{message.get('key', '')}",
                            render(message).splitlines()[0] + " The decision is also in #decisions.", budgeted=False)

    def thread_for(self, repo, issue):
        """D-158: the owner's request thread for an issue, checked now, or None. The binding is the `Thread:` line of
        the Spec (or Design) card whose result links the issue; the root must be a live root the owner wrote in a team
        channel, or a verified hand-off root (D-159, thread_binding.check). A request from a direct message, or a card
        without the line, has none."""
        if not self.threads.get("owner"):
            return None
        key = f"{repo}#{issue}"
        if key not in self.bound:
            root = self.board.spec_thread(f"https://github.com/{repo}/issues/{issue}")
            if not root:
                return None  # looked up again next time: the spec card may finish later
            self.bound[key] = root
        try:
            post = self.chat.root_post(self.bound[key])
        except ThreadUnavailable:
            return None
        if tb.check(post, self.threads.get("channels") or (), self.threads["owner"], self.threads.get("crew") or (),
                    self.chat.read):
            return None
        return {"channel": post["channel_id"], "root": self.bound[key], "handoff": post.get("user_id") != self.threads["owner"]}

    def thread_say(self, repo, issue, what, text, budgeted=True):
        """One notice from the Chief of staff in the issue's request thread, once per `what`: the key is the issue and
        `what`, not the workflow, so a continued or restarted workflow finds its earlier post. Notices count against
        the thread's budget (tb.BUDGET); the first one over it says so once, and later ones go only to the card and
        #decisions. Fixed wording and refs only, so no notice mentions or wakes anyone."""
        bound = self.thread_for(repo, issue)
        if not bound:
            return None
        key = "thread-" + hashlib.sha256(f"{repo}#{issue}\n{what}".encode()).hexdigest()[:19]
        mine = self.chat.thread_keys(bound["root"])
        if key in mine:
            return None
        if budgeted and sum(k.startswith("thread-") for k in mine) >= tb.BUDGET:
            key, text = "budget-" + key[7:7 + 19], ("This thread reached its update limit; further delivery updates "
                                                    "are on the tracking card and in #decisions.")
            if any(k.startswith("budget-") for k in mine):
                return None
        try:
            return self.chat.reply(text, bound["channel"], bound["root"], key)
        except ThreadUnavailable:
            return None  # deleted since: nothing goes anywhere wider

    @activity.defn(name="tell_crew")
    def tell_crew(self, what: str, title: str) -> None:
        """One line to the #activity feed (D-114; #crew before D-159), the title neutralised like every feed line. The
        activity keeps its name, which running workflows schedule."""
        self.running()
        self.post(f"{what}: {activity_feed.shown(title)}", "activity", what)

    def post(self, text, channel, key):
        """B-2 (F-3): every post carries a stable dedupe key from the workflow, the post's own key and its text, and
        the activity's first scheduled time, so a retry after a lost response finds the post instead of repeating it."""
        info = activity.info()
        dedupe = hashlib.sha256("\n".join((info.workflow_id, channel, str(key), text)).encode()).hexdigest()[:26]
        self.chat.post(text, channel, key=dedupe, since=dedupe_since(info.scheduled_time, self.cutover))

    @activity.defn(name="remove_label")
    def remove_label(self, repo: str, issue: int, label: str, approved_at: str) -> None:
        self.running()
        if label != "needs:owner":
            raise refuse(f"only needs:owner is ever removed, not {label}")
        if self.github.label_time(repo, issue, "agent:ready") != approved_at or \
                not self.github.label_time(repo, issue, "needs:owner") < approved_at:
            raise refuse("needs:owner is not older than the owner's latest approval")
        self.github.remove_label(repo, issue, label)

    @activity.defn(name="ensure_card")
    def ensure_card(self, repo: str, issue: int) -> str:
        return self.board.ensure(repo, issue)

    @activity.defn(name="finish_card")
    def finish_card(self, card: str, url: str, reason: str) -> None:
        """The delivery ended: merged (`url`), or closed for `reason` (closed without a merge, or proposed upstream,
        D-132). D-151: a closed delivery's card is archived with the reason, never blocked: a parked card is already
        blocked, and Hermes refuses to block a blocked, triage or todo card, so the close looped on "cannot block"
        (live #43 to #45). Nothing on a closed delivery waits for the owner; GitHub records the close."""
        if url:
            self.board.complete(card, url)
        else:
            self.board.close(card, reason)
        ref = self.delivery_ref(card)
        if ref:  # D-158: the end of the delivery, in the owner's request thread
            self.thread_say(*ref, "finished", f"Shipped: the owner merged {url}." if url else
                            f"Closed without a merge: {' '.join(reason.split())[:120]}.", budgeted=False)

    def delivery_ref(self, card):
        """(repo, issue) of a `Deliver owner/repo#N` tracking card, when threads are on and the title is exactly that."""
        if not self.threads.get("owner"):
            return None
        m = DELIVER_TITLE.match(self.board.task(card).get("title") or "")
        return (m.group(1), int(m.group(2))) if m else None

    @activity.defn(name="open_requests")
    def open_requests(self) -> list:
        return self.board.open(("Request:",))

    @activity.defn(name="read_request")
    def read_request(self, card: str) -> dict:
        request = self.board.request(card)
        for child in request["children"]:  # links only, never the result's text
            child["links"] = sorted(set(LINK.findall(child.pop("result", "") or "")))[:5]
        return request

    # --- D-154: cases, a private case thread carried through a pinned journey graph (cases.py) ---

    @activity.defn(name="case_intake")
    def case_intake(self) -> list:
        """D-154: the host's intake. Each root post the owner wrote in the configured case channel (the last day)
        becomes one parked `Case:` card, idempotent by post id. Posts by anyone else, replies and bot posts are not
        cases. The owner's words go in verbatim as the request, which every card quotes as untrusted data."""
        if not self.cases.get("enabled") or not self.cases.get("channel"):
            return []
        self.running()
        made = []
        for post in self.chat.roots(self.cases["channel"]):
            if post.get("user_id") != self.cases.get("owner") or not (post.get("message") or "").strip():
                continue
            first = " ".join(post["message"].split())[:60]
            body = f"Channel: {self.cases['channel']}\nRoot: {post['id']}\nRevision: 1\nRequest: {post['message']}"
            made.append(self.board.park(f"Case: {first}", body, f"case-root-{post['id']}"))
        return made

    @activity.defn(name="open_cases")
    def open_cases(self) -> list:
        """Open `Case:` parent cards; none while the switch (DEFTFOLK_CASES) is off."""
        return self.board.open(("Case:",)) if self.cases.get("enabled") else []

    @activity.defn(name="case_graph")
    def case_graph(self, name: str) -> dict:
        """A journey graph from the pinned specification in the crew release (crew/spec/workflows, D-153), validated
        and with its digest. Read here, once, so the workflow pins it as an input and never reads files on replay."""
        return cases.load_graph((CREW / "spec/workflows" / f"{name}.json").read_text())

    @activity.defn(name="read_case")
    def read_case(self, req: dict) -> dict:
        """The case parent and the case's own cards, read fresh. The binding is checked here, never trusted from the
        card: the channel must be the configured case channel and the root a live thread root the owner wrote."""
        parent = self.board.task(req["card"])
        fields = dict(CASE_LINE.findall(parent.get("body") or ""))
        channel, root = fields.get("Channel", ""), fields.get("Root", "")
        binding = ""
        if not self.cases.get("channel") or channel != self.cases["channel"]:
            binding = "the case is not in the configured case channel"
        else:
            try:
                author = self.chat.thread_root(channel, root).get("user_id")
                if author != self.cases.get("owner"):
                    binding = "the thread was not started by the owner"
            except ThreadUnavailable as e:
                binding = str(e)
        request = (parent.get("body") or "").split("Request:", 1)[-1].strip() if "Request:" in (parent.get("body") or "") else ""
        revision = int(fields["Revision"]) if fields.get("Revision", "").isdigit() else 1
        cards = {c: {k: v for k, v in self.board.task(c).items() if k in ("status", "result")} for c in req.get("cards", [])}
        return {"status": parent.get("status", ""), "title": (parent.get("title") or "")[len("Case:"):].strip(),
                "binding": binding, "channel": channel, "root": root, "revision": revision, "request": request,
                "available": sorted(self.cases.get("available", ())), "cards": cards}

    @activity.defn(name="open_case_card")
    def open_case_card(self, card: dict) -> str:
        """One stage or question card, idempotent by key: a retry or restart finds the same card."""
        self.running()
        return self.board.create(card["title"], card["role"], card["skill"], card["body"], card["key"])

    @activity.defn(name="case_reply")
    def case_reply(self, req: dict) -> str:
        """One turn in the case thread, posted by the Chief of staff bot as an attributed relay (D-150: the worker
        holds only that bot's token). Returns the post id, the turn's receipt. A test double says so."""
        self.running()
        who = req["speaker"] + (" (test double)" if req["speaker"] in self.cases.get("doubles", ()) else "")
        text = f"**{who}** via team relay: {activity_feed.shown(req['text'], cases.SHOWN)[1:-1]}"
        info = activity.info()
        key = hashlib.sha256("\n".join((info.workflow_id, req["channel"], req["root"], req["key"])).encode()).hexdigest()[:26]
        return self.chat.reply(text, req["channel"], req["root"], key, since=info.scheduled_time)

    @activity.defn(name="note_card")
    def note_card(self, card: str, rows: list) -> None:
        self.board.comment(card, "Ledger (written by the request workflow):\n" + "\n".join(
            f"- {r['step'][:80]} | {r['owner']} | {r['state']} | {' '.join(r['links']) or '-'}" for r in rows))

    @activity.defn(name="note_delivery")
    def note_delivery(self, card: str, text: str, kind: str = "Order") -> None:
        """One line on a delivery's tracking card. D-147 "Order": why the issue waits for another, or that it no longer
        does. D-151 "Situation": the delivery's latest situation, noted on each change; the Chief of staff answers
        status from the newest one. Fixed wording from the workflow; refs and validated paths only."""
        self.running()
        if kind not in ("Order", "Situation"):
            raise refuse(f"unknown delivery note {kind!r}")
        self.board.comment(card, f"{kind} (written by the delivery workflow): " + " ".join(text.split())[:300])
        milestone = next((m for start, m in MILESTONES if text.startswith(start)), None) if kind == "Situation" else None
        ref = self.delivery_ref(card) if milestone else None
        if ref:  # D-158: progress the owner wants to see in the request thread; the rest stays on the card
            self.thread_milestone(*ref, milestone)

    def thread_milestone(self, repo, issue, milestone):
        if milestone == "started":
            return self.thread_say(repo, issue, "started", "The Engineer started building this from the spec you approved.")
        prs = self.github.open_agent_prs(repo, issue)
        if not prs:
            return None
        n = max(prs)
        url = f"https://github.com/{repo}/pull/{n}"
        if milestone == "pr":
            return self.thread_say(repo, issue, f"pr-{n}", f"The Engineer opened {url}. The tests and the independent "
                                                            "Reviewer check it next.")
        return self.thread_say(repo, issue, f"fix-{n}", f"The tests, a conflict or the Reviewer's verdict sent {url} "
                                                        "back; the Engineer is updating it.")

    @activity.defn(name="done_draft_cards")
    def done_draft_cards(self) -> list:
        return self.board.done(DRAFT_PREFIXES)

    @activity.defn(name="read_card")
    def read_card(self, card: str) -> dict:
        return self.board.card(card)

    @activity.defn(name="dispatch_draft")
    def dispatch_draft(self, req: dict) -> str:
        self.running()
        repo = (self.repos() or [self.github.home_repo])[0]  # the HQ repository: the first connected one (D-115)
        if any(r["name"] == f"Draft {req['path']}" and r["created"] >= req["at"] for r in self.github.runs(repo, DRAFT_WORKFLOW)):
            return "already started"
        # No budget gate here: the model work is already done and paid for, and proposing a draft runs no model.
        # Caps hold new work (D-128); they must not strand a finished draft (live 2026-12-24).
        self.github.dispatch(repo, DRAFT_WORKFLOW, self.github.default_branch(repo),
                             {"path": req["path"], "title": req["title"], "content": req["content"], "persona": req["persona"]})
        return "dispatched"

    @activity.defn(name="draft_status")
    def draft_status(self, req: dict) -> dict:
        """D-133: what became of one draft since its first attempt, read fresh and read-only: the propose-draft runs
        named `Draft <path>` (oldest first, with status and conclusion) and the open `[draft]` pull request by the
        release App, opened since then, that changes exactly that path. A failed read raises: never "no pull request"."""
        repo = (self.repos() or [self.github.home_repo])[0]
        runs = sorted((r for r in self.github.runs(repo, DRAFT_WORKFLOW)
                       if r["name"] == f"Draft {req['path']}" and r["created"] >= req["at"]), key=lambda r: r["created"])
        prs = [p for p in self.github.open_prs(repo) if p["user"]["login"] == RELEASE and p["title"].startswith("[draft] ")
               and p["created_at"] >= req["at"]]
        pr = next((p["html_url"] for p in prs if req["path"] in self.github.pr_files(repo, p["number"])), None)
        return {"runs": [{k: r.get(k) for k in ("created", "status", "conclusion", "url")} for r in runs], "pr": pr}

    @activity.defn(name="draft_prs")
    def draft_prs(self, repos: list) -> list:
        """Open outbox `[draft]` pull requests in the HQ repository, waiting for the owner's merge (V2 reminders)."""
        repo = (repos or self.repos() or [self.github.home_repo])[0]
        return [{"url": p["html_url"], "title": ds.quoted(p["title"]), "created": p["created_at"]}
                for p in self.github.open_prs(repo) if p["user"]["login"] == RELEASE and p["title"].startswith("[draft] ")]

    @activity.defn(name="stuck_cards")
    def stuck_cards(self) -> list:
        return self.board.stuck()

    @activity.defn(name="card_state")
    def card_state(self, card: str) -> dict:
        return self.board.state(card)

    @activity.defn(name="budget")
    def budget(self, persona: str) -> str:
        return check_budget(persona, activity.info().current_attempt_scheduled_time)

    @activity.defn(name="unblock_card")
    def unblock_card(self, card: str, reason: str) -> None:
        self.running()
        state = self.board.state(card)
        if state["status"] != "blocked" or not state["transient"]:  # read again: never re-queue a deliberate block
            raise refuse(f"card {card} is not blocked for a transient reason")
        self.board.unblock(card, reason)

    def all(self):
        return [self.open_card, self.open_contributions, self.upstream_pr, self.draft_prs, self.stuck_cards, self.card_state, self.budget, self.unblock_card, self.issue_facts, self.labelled_issues, self.spec_ready, self.dispatch, self.tell_owner, self.tell_crew, self.remove_label,
                self.ensure_card, self.finish_card, self.done_draft_cards, self.read_card, self.dispatch_draft, self.draft_status,
                self.open_requests, self.read_request, self.note_card, self.note_delivery,
                self.case_intake, self.open_cases, self.case_graph, self.read_case, self.open_case_card, self.case_reply]


# --- Live backends. Not exercised offline; the live trial checks them (docs/decisions.md D-124). ---

class LiveGitHub:
    """Reads with the Chief of staff profile's read-only token (delivery_state); writes with a short-lived token of the
    Chief of staff App, narrowed to `actions` and `issues` on the one repository (D-32)."""
    settle = 10

    def __init__(self, app_id, installation_id, key_path, repos):
        self.app_id, self.installation_id, self.key_path = app_id, installation_id, key_path
        self.home_repo = repos[0] if repos else ""
        ds.TOKEN = ds.profile_token()

    facts = staticmethod(ds.issue_facts)
    engineer_runs = staticmethod(ds.runs_by_issue)
    review_runs = staticmethod(ds.review_runs)
    labelled = staticmethod(ds.labelled)

    def approval(self, repo, issue, owner):
        return ds.approval(repo, issue, owner)

    def label_time(self, repo, issue, label):
        return ds.labelled_at(ds.timeline(repo, issue)["timelineItems"]["nodes"], label)[0]

    def open_agent_prs(self, repo, issue):
        return [p["number"] for p in ds.agent_prs(repo, issue) if p["state"] == "open"]

    def runs(self, repo, workflow_file):
        return [{"name": r.get("display_title") or "", "created": r["created_at"], "status": r.get("status"),
                 "conclusion": r.get("conclusion"), "url": r.get("html_url") or ""}
                for r in ds.gh_pages(f"repos/{repo}/actions/workflows/{workflow_file}/runs?per_page=100&created=>={ds.since(2)}",
                                     "workflow_runs")]

    def pr_files(self, repo, number):
        """Every file a pull request changes (all pages), by name."""
        return [f["filename"] for f in ds.gh_pages(f"repos/{repo}/pulls/{int(number)}/files?per_page=100")]

    def open_prs(self, repo):
        return ds.gh_pages(f"repos/{repo}/pulls?state=open&per_page=100")

    def default_branch(self, repo):
        return ds.gh(f"repos/{repo}")["default_branch"]

    MAINTAINERS = {"OWNER", "MEMBER", "COLLABORATOR"}

    def upstream_pr(self, upstream, number, owner):
        """Read-only (D-132): the upstream pull request's state and head, every review, review comment and conversation
        comment by a maintainer (author association OWNER, MEMBER or COLLABORATOR; never the owner or a bot), and the
        failed check runs on its head. Texts are untrusted and only travel, fenced, into a Product card."""
        pr = ds.gh(f"repos/{upstream}/pulls/{number}")
        head = pr["head"]["sha"]
        items = []
        for kind, path, key in (("review", f"pulls/{number}/reviews", "submitted_at"),
                                ("line", f"pulls/{number}/comments", "created_at"),
                                ("comment", f"issues/{number}/comments", "created_at")):
            for c in ds.gh_pages(f"repos/{upstream}/{path}?per_page=100"):
                user = c.get("user") or {}
                if user.get("login") == owner or user.get("type") == "Bot" or c.get("author_association") not in self.MAINTAINERS:
                    continue
                if kind == "review" and not (c.get("body") or "").strip() and c.get("state") != "CHANGES_REQUESTED":
                    continue  # an empty approval or comment shell: its line comments are listed on their own
                items.append({"id": f"{kind}-{c['id']}", "kind": kind, "author": user.get("login", ""), "at": c.get(key) or "",
                              "url": c.get("html_url", ""), "path": c.get("path") or "", "state": c.get("state") or "",
                              "body": (c.get("body") or "")[:1500]})
        for run in ds.gh(f"repos/{upstream}/commits/{head}/check-runs?per_page=100").get("check_runs", []):
            if run.get("conclusion") in ("failure", "timed_out", "cancelled", "action_required"):
                items.append({"id": f"check-{head[:7]}-{run['name']}", "kind": "check", "author": (run.get("app") or {}).get("slug", ""),
                              "at": run.get("completed_at") or "", "url": run.get("html_url", ""), "path": "",
                              "state": run["conclusion"], "body": f"check {run['name']}: {run['conclusion']}"})
        state = "merged" if pr.get("merged_at") else pr["state"]
        return {"state": state, "head": head[:7], "url": pr["html_url"], "title": ds.quoted(pr.get("title")),
                "feedback": sorted(items, key=lambda i: (i["at"], i["id"]))}

    def token(self, repo):
        def b64(data):
            return base64.urlsafe_b64encode(data).rstrip(b"=")
        now = int(time.time())
        body = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode()) + b"." + \
            b64(json.dumps({"iat": now - 60, "exp": now + 540, "iss": self.app_id}).encode())
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", self.key_path], input=body, capture_output=True,
                             timeout=30, check=True).stdout
        jwt = (body + b"." + b64(sig)).decode()
        return self.api("POST", f"app/installations/{self.installation_id}/access_tokens", jwt,
                        {"repositories": [repo.split("/", 1)[1]], "permissions": {"actions": "write", "issues": "write"}})["token"]

    def api(self, method, path, token, body=None):
        req = urllib.request.Request(f"https://api.github.com/{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        return json.loads(data) if data else {}

    def dispatch(self, repo, workflow_file, ref, inputs):
        """Returns the run id GitHub created, when it says (B-3): `return_run_details` turns the 204 into a 200 with
        `workflow_run_id` (GitHub changelog 2026-02-19). None when it does not, and the caller falls back to the name."""
        data = self.api("POST", f"repos/{repo}/actions/workflows/{workflow_file}/dispatches", self.token(repo),
                        {"ref": ref, "inputs": inputs, "return_run_details": True})
        run = data.get("workflow_run_id") if isinstance(data, dict) else None
        return int(run) if isinstance(run, int) or (isinstance(run, str) and run.isdigit()) else None

    def remove_label(self, repo, issue, label):
        self.api("DELETE", f"repos/{repo}/issues/{issue}/labels/{urllib.request.quote(label)}", self.token(repo))


class HermesBoard:
    """The Hermes board through its CLI, on the shared data volume (D-17 cards, D-65 completion contracts)."""

    def hermes(self, *args):
        r = subprocess.run(["hermes", "kanban", *args], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(f"board: {r.stderr.strip()[:200]}")
        return r.stdout

    CLAIMABLE = ("ready", "running")  # statuses a Hermes worker can be spawned on
    PARKED = "parked by the delivery workflow; its latest situation is in the comments"

    def ensure(self, repo, issue):
        """The one open `Deliver <repo>#<n>` card: the oldest open card with that exact title is adopted (the old loop
        created them without the idempotency key) and any others are completed as duplicates."""
        title = f"Deliver {repo}#{issue}"
        same = sorted((t for t in json.loads(self.hermes("list", "--json"))
                       if t.get("title") == title and t.get("status") not in ("done", "archived")), key=lambda t: t.get("created_at") or 0)
        if same:
            card, status = str(same[0]["id"]), same[0].get("status")
            for extra in same[1:]:
                try:
                    self.hermes("complete", str(extra["id"]), "--result", f"Duplicate of {card}; the delivery workflow tracks that card.")
                except RuntimeError:  # its completion contract wants a merged pull request: archive it instead
                    self.hermes("archive", str(extra["id"]))
        else:  # D-151: created parked, so no worker is ever spawned on it (live: Chief runs 62, 64 and 65 between
            # a `ready` create and the block after it)
            out = json.loads(self.hermes(
                "create", title, "--assignee", "chief-of-staff",  # no completion contract: GitHub's merge decides (D-135)
                "--idempotency-key", f"deliver-{repo}-{issue}", "--initial-status", "blocked", "--json",
                "--body", f"Tracking card for {repo}#{issue}. The delivery workflow completes it when the pull request is "
                          "merged, and notes each change of the delivery's situation as a comment."))
            card, status = str(out.get("id") or out.get("task", {}).get("id")), "blocked"
        if status in self.CLAIMABLE:  # an adopted card a worker could claim; blocked, triage and todo stay as they are
            try:
                self.hermes("block", card, self.PARKED, "--kind", "dependency")
            except RuntimeError:
                if self.status(card) in self.CLAIMABLE:
                    raise  # still claimable: a real failure, retried
        return card

    def status(self, card):
        shown = json.loads(self.hermes("show", card, "--json"))
        return shown.get("task", shown).get("status", "")

    def park(self, title, body, key):
        """D-154: a `Case:` parent, created blocked so no worker is spawned on it (like the Deliver cards, D-151), once
        per idempotency key. Returns its id."""
        out = json.loads(self.hermes("create", title, "--assignee", "chief-of-staff", "--idempotency-key", key,
                                     "--initial-status", "blocked", "--json", "--body", body))
        return str(out.get("id") or out.get("task", {}).get("id"))

    SPEC_THREAD_CARDS = 30  # newest finished Spec or Design cards with a `Thread:` line read per lookup

    def spec_thread(self, issue_url):
        """D-158: the `Thread:` root of the newest finished Spec or Design card that links `issue_url`, or "".

        A persona completes a card with `kanban_complete` and a summary plus `{"issues": [...]}` metadata, which leaves
        the card's `result` empty, and `list` carries neither the summary nor the run metadata (live 2026-12-25: none
        of the nine finished Spec cards had a result, so no issue ever bound). So only cards whose body has a
        `Thread:` line are read, newest first and bounded, with `show`: the result, the latest summary, and each run's
        summary and `issues` metadata."""
        cards = sorted((t for t in json.loads(self.hermes("list", "--json"))
                        if str(t.get("title", "")).startswith(("Spec:", "Design:")) and t.get("status") in ("done", "archived")),
                       key=lambda t: t.get("created_at") or 0, reverse=True)
        for t in cards:
            if issue_url in tb.ISSUE.findall(f"{t.get('result') or ''} {t.get('summary') or ''}"):
                root = tb.root_of(self.task(str(t["id"]))["body"])
                if root:
                    return root
        threaded = [t for t in cards if "body" not in t or tb.root_of(t.get("body") or "")][:self.SPEC_THREAD_CARDS]
        for t in threaded:
            try:
                shown = json.loads(self.hermes("show", str(t["id"]), "--json"))
            except (RuntimeError, ValueError):
                continue  # gone or unreadable since the list: no binding from it now, looked up again next time
            task = shown.get("task", shown)
            if issue_url in self.card_issues(shown):
                root = tb.root_of(task.get("body") or "")
                if root:
                    return root
        return ""

    @staticmethod
    def card_issues(shown):
        """The issue links a finished card names (D-158): in its result, its latest summary, and each run's summary and
        `issues` metadata, as `show --json` returns them."""
        task = shown.get("task", shown)
        texts = [str(task.get("result") or ""), str(task.get("summary") or ""), str(shown.get("latest_summary") or "")]
        for run in shown.get("runs") or []:
            if isinstance(run, dict):
                texts.append(str(run.get("summary") or ""))
                issues = (run.get("metadata") or {}).get("issues") if isinstance(run.get("metadata"), dict) else None
                if isinstance(issues, list):
                    texts += [str(i) for i in issues[:20]]
        return tb.ISSUE.findall(" ".join(texts))

    def task(self, card):
        """One card's title, status, body and result (D-154)."""
        shown = json.loads(self.hermes("show", card, "--json"))
        t = shown.get("task", shown)
        return {k: t.get(k) or "" for k in ("title", "status", "body", "result")}

    def create(self, title, assignee, skill, body, key):
        """A persona card, once per idempotency key (D-132). Returns its id."""
        out = json.loads(self.hermes("create", title, "--assignee", assignee, "--skill", skill, "--idempotency-key", key,
                                     "--json", "--body", body))
        return str(out.get("id") or out.get("task", {}).get("id"))

    def done_since(self, title, since):
        """Is there a done card with exactly this title created at or after `since` (an ISO time)?"""
        return any(t.get("title") == title and epoch_iso(t.get("created_at")) >= since
                   for t in json.loads(self.hermes("list", "--status", "done", "--json")))

    def close(self, card, reason):
        """D-151: a closed delivery's card, archived with its reason (Hermes archives from any state). A refusal is
        never retried: an archived, done or deleted card is the end. Only the board being unreadable, or the card still
        open after the archive, raises; the workflow tries again next poll."""
        for args in (("comment", card, f"Finished: {reason}."), ("archive", card)):
            try:
                self.hermes(*args)
            except RuntimeError:
                pass  # already archived (no comment, no second archive) is checked below
        try:
            status = self.status(card)
        except RuntimeError as e:
            if "no such task" in str(e).lower():
                return  # deleted: nothing left to finish
            raise
        if status not in ("archived", "done"):
            raise RuntimeError(f"board: card {card} is still {status} after archiving")

    def complete(self, card, url):
        """GitHub is the authority on completion (D-135): the owner merged `url`. A card created with Hermes's PR
        completion contract can refuse forever once the merged branch is deleted (live: head_sha None, checks [] ->
        'infra'), so a refused or already-terminal card is archived with the merge recorded instead."""
        try:
            self.hermes("complete", card, "--summary", f"Merged by the owner: {url}", "--metadata", json.dumps({"published_pr": url}))
        except RuntimeError:
            try:
                self.hermes("comment", card, f"Merged by the owner: {url}. Completed from GitHub, the authority (D-135).")
                self.hermes("archive", card)
            except RuntimeError:
                pass  # already archived or gone: the merge on GitHub is what counts

    def done(self, prefixes):
        return [str(c["id"]) for c in json.loads(self.hermes("list", "--status", "done", "--json"))
                if str(c.get("title", "")).startswith(prefixes)]

    def open(self, prefixes):
        return [str(c["id"]) for c in json.loads(self.hermes("list", "--json"))
                if str(c.get("title", "")).startswith(prefixes) and c.get("status") not in ("done", "archived")]

    def request(self, card):
        tasks = json.loads(self.hermes("list", "--json"))
        parent = next(t for t in tasks if str(t["id"]) == card)
        children = [{"id": str(t["id"]), "title": t.get("title", ""), "assignee": t.get("assignee"), "status": t.get("status", ""),
                     "result": t.get("result") or ""} for t in tasks if card in [str(p) for p in t.get("parents") or []]]
        return {"title": parent.get("title", ""), "status": parent.get("status", ""), "children": children}

    def comment(self, card, text):
        self.hermes("comment", card, text)

    def stuck(self):
        """Blocked cards whose newest block or failure is transient (`rules.transient_block`), read with `show`."""
        cards = []
        for t in json.loads(self.hermes("list", "--status", "blocked", "--json")):
            shown = json.loads(self.hermes("show", str(t["id"]), "--json"))
            if transient_block(t.get("title") or "", shown.get("events") or []):
                cards.append({"id": str(t["id"]), "title": t.get("title") or "", "assignee": t.get("assignee") or ""})
        return cards

    def state(self, card):
        shown = json.loads(self.hermes("show", card, "--json"))
        task = shown.get("task", shown)
        return {"status": task.get("status", ""), "transient": transient_block(task.get("title") or "", shown.get("events") or [])}

    def unblock(self, card, reason):
        self.hermes("unblock", card, "--reason", reason)

    def card(self, card):
        data = json.loads(self.hermes("show", card, "--json"))
        task = data.get("task", data)
        return {"id": card, "title": task.get("title", ""), "assignee": task.get("assignee"), "result": task.get("result") or ""}


class ThreadUnavailable(Exception):
    """A threaded reply's root is deleted, missing, in another channel or not a thread root: hold the reply and never
    post it anywhere wider (df-mattermost-thread)."""


class Mattermost:
    """Posts as the Chief of staff bot: decisions to #decisions, the feed to #activity (D-114, D-159).

    Idempotent by key (B-2, F-3). Mattermost deduplicates a `pending_post_id` only for 30 seconds, in one server's
    memory, and does not store it (server `deduplicateCreatePost`, `pendingPostIDsCacheTTL`), which does not cover a
    retry after 10 seconds to 5 minutes or a restart. So the key also goes into the post's props, which are stored, and
    before posting the channel's posts since the activity was first scheduled are read back: a post by this bot with
    the same key means an earlier attempt succeeded and only its response was lost. A failed read raises (retried),
    never "not posted"."""
    KEY = "deftfolk_key"
    READ = {"post": "posts", "channel": "channels", "user": "users"}  # D-159: what thread_binding.check reads
    SKEW = 60  # seconds of clock difference allowed between the worker and Mattermost

    def __init__(self, url, token, channels):
        self.url, self.token, self.channels = url, token, channels
        self.me = None

    def call(self, method, path, body=None):
        req = urllib.request.Request(f"{self.url}/api/v4/{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
        return json.loads(data) if data else {}

    def posted(self, channel_id, key, since, root=""):
        """The id of this bot's post with `key` in the channel (and thread `root`, "" for none) since `since` (a
        datetime, or None for the last day), or None."""
        if self.me is None:
            self.me = self.call("GET", "users/me")["id"]
        start = since.timestamp() if since else time.time() - 86400
        data = self.call("GET", f"channels/{channel_id}/posts?since={int((start - self.SKEW) * 1000)}")
        return next((p.get("id") or True for p in (data.get("posts") or {}).values()
                     if p.get("user_id") == self.me and (p.get("props") or {}).get(self.KEY) == key
                     and (p.get("root_id") or "") == root), None)

    def thread_root(self, channel_id, root):
        """The root post of a thread in this channel. Raises ThreadUnavailable when it is deleted, missing, in another
        channel or itself a reply; other read failures raise as they are (retried, never "no thread")."""
        try:
            parent = self.call("GET", f"posts/{root}")
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                raise ThreadUnavailable(f"thread root {root} is not readable ({e.code})") from None
            raise
        if parent.get("channel_id") != channel_id or parent.get("delete_at") or parent.get("root_id"):
            raise ThreadUnavailable(f"post {root} is not a live thread root in this channel")
        return parent

    def root_post(self, root):
        """D-158: a post by id, for a thread binding the caller then checks. 403 and 404 raise ThreadUnavailable."""
        try:
            return self.call("GET", f"posts/{root}")
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                raise ThreadUnavailable(f"thread root {root} is not readable ({e.code})") from None
            raise

    def read(self, kind, oid):
        """D-159: a "post", "channel" or "user" by id for thread_binding.check, or None when it cannot be read (403, 404:
        a direct message this bot is not in). Other failures raise (retried)."""
        try:
            return self.call("GET", f"{self.READ[kind]}/{oid}")
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            raise

    def thread_keys(self, root):
        """D-158: the keys of this bot's posts in one thread (the whole thread, whatever its age)."""
        if self.me is None:
            self.me = self.call("GET", "users/me")["id"]
        data = self.call("GET", f"posts/{root}/thread")
        return [(p.get("props") or {}).get(self.KEY) for p in (data.get("posts") or {}).values()
                if p.get("user_id") == self.me and (p.get("props") or {}).get(self.KEY)]

    def roots(self, channel_id, since=None):
        """Live thread roots in the channel since `since` (a datetime; the last day by default), oldest first."""
        start = since.timestamp() if since else time.time() - 86400
        data = self.call("GET", f"channels/{channel_id}/posts?since={int((start - self.SKEW) * 1000)}")
        posts = [p for p in (data.get("posts") or {}).values()
                 if not p.get("root_id") and not p.get("delete_at") and not p.get("type")]  # no system messages
        return sorted(posts, key=lambda p: p.get("create_at", 0))

    def reply(self, text, channel_id, root, key, since=None):
        """A reply in one thread, as this bot; returns the server's post id (the receipt). The root is checked first:
        a deleted, missing or foreign root raises ThreadUnavailable and nothing is posted. A retry after a lost
        response finds the earlier post by key, author and root and returns its id instead of posting again."""
        self.thread_root(channel_id, root)
        found = self.posted(channel_id, key, since, root)
        if found:
            return found
        body = {"channel_id": channel_id, "message": text, "root_id": root, "pending_post_id": key, "props": {self.KEY: key}}
        return self.call("POST", "posts", body).get("id")

    def post(self, text, channel, key=None, since=None):
        if channel == "activity" and not self.channels.get(channel):
            return  # D-159: no #activity on this install yet: the feed posts nothing, and never anywhere else
        body = {"channel_id": self.channels[channel], "message": text}
        if key:
            if self.posted(body["channel_id"], key, since):
                return  # an earlier attempt posted it; its response was lost
            body.update(pending_post_id=key, props={self.KEY: key})
        self.call("POST", "posts", body)


def chat_channels(env):
    """The worker's channels from the Chief of staff's profile (D-159): #decisions, the #activity feed and #team, where
    request threads live. A profile configured before D-159 has no DEFTFOLK_TEAM_CHANNEL, and its DEFTFOLK_CREW_CHANNEL
    still holds the id of #crew, which is now #team (renamed in place): the threads keep it and the feed is off until
    `deftfolk configure` runs. The feed never posts into #team."""
    team, feed = env.get("DEFTFOLK_TEAM_CHANNEL", ""), env.get("DEFTFOLK_CREW_CHANNEL", "")
    if not team:
        team, feed = feed, ""
    return {"decisions": env.get("MATTERMOST_HOME_CHANNEL", ""), "activity": "" if feed == team else feed, "team": team}


def profile_env(home):
    path = Path(home) / ".env"
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line) if path.exists() else ()
    return {k.strip(): v.strip() for k, v in pairs}


def stop_file(path):
    return lambda: os.path.exists(path)
