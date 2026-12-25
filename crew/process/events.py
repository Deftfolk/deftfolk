"""The GitHub event bridge (D-161): GitHub webhook events become `poke` signals, so a workflow looks now instead of at
its next 5-minute poll. Off unless DEFTFOLK_GITHUB_EVENTS=1.

Deterministic, no model. It verifies each delivery's X-Hub-Signature-256 against the install's webhook secret before
it reads the body, drops anything it cannot verify, and maps a verified event to the workflow ids it concerns:
`delivery-<owner>.<repo>-<issue>` (a pull request resolved to its issue through `Closes #N`, as `delivery_state` does),
every running delivery of the repository when the event names no issue (a check run, a review run), and `office` for
issue and pull request changes (new approvals, specs, draft pull requests). A poke carries no authority: it only says
"look now". The workflow re-reads GitHub and re-checks the owner's approval exactly as on a timer, so a forged,
replayed or duplicate poke can at most cause one extra read. Payload text is untrusted; it only ever chooses which
workflow to wake and is never logged. The 5-minute poll stays: when the bridge or its relay is down, nothing is lost.

Runs in the pod's `events` container (deploy/kube/deftfolk.yaml) with the Temporal address, the webhook secret and the
connected repositories, and nothing else: no App key, no token, no board.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/chief-of-staff"))
from rules import delivery_id  # noqa: E402
from delivery_state import CLOSES, RUN_NAME  # noqa: E402  the same reading of `Closes #N` and run names as the facts

PATH = "/github"
PORT = 8790
MAX_BODY = 5 * 1024 * 1024  # larger deliveries are dropped: the next poll covers them
MAX_REFS = 10  # issues one pull request body may wake
WINDOW = 10.0  # seconds: a second poke to the same workflow within this is dropped (see Bridge.poke)
SECRET_MIN = 32
# The events and actions that can change what a delivery or the office decides. Anything else is acknowledged and dropped.
EVENTS = {
    "issues": {"labeled", "unlabeled", "edited", "closed"},
    "pull_request": {"opened", "synchronize", "closed"},
    "pull_request_review": None,  # every action
    "check_run": {"completed"},
    "workflow_run": {"completed"},
    "issue_comment": None,
}
SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
ALL = "*"  # every running delivery of the repository


def verify(secret: bytes, body: bytes, header: str | None) -> bool:
    """GitHub's X-Hub-Signature-256: `sha256=` and the hex HMAC-SHA256 of the raw body under the webhook secret."""
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header.strip().encode())


def number(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 10**9 else None


def closes(body) -> list[int]:
    """The issues a pull request body closes, as `delivery_state.agent_prs` reads them (at most MAX_REFS)."""
    found = []
    for m in CLOSES.findall(body if isinstance(body, str) else ""):
        if int(m) not in found and number(int(m)):
            found.append(int(m))
    return found[:MAX_REFS]


def targets(event: str, payload: dict, repos: list[str]) -> list[str]:
    """The workflow ids one verified event concerns: delivery ids, `office`, or `<repo>:*` for every running delivery
    of the repository. Empty for events, actions and repositories the office does not follow."""
    if event not in EVENTS or not isinstance(payload, dict):
        return []
    actions = EVENTS[event]
    if actions is not None and payload.get("action") not in actions:
        return []
    name = (payload.get("repository") or {}).get("full_name") if isinstance(payload.get("repository"), dict) else None
    if not isinstance(name, str) or not SLUG.fullmatch(name):
        return []
    repo = next((r for r in repos if r.lower() == name.lower()), None)  # the configured spelling names the workflow
    if repo is None:
        return []
    issues, office, everyone = [], False, False
    obj = lambda key: payload.get(key) if isinstance(payload.get(key), dict) else {}  # noqa: E731
    if event == "issues":
        issues, office = [number(obj("issue").get("number"))], True
    elif event == "issue_comment":
        issue = obj("issue")
        on_pr = "pull_request" in issue  # a comment on a pull request: resolved through its body like the pull request
        issues = closes(issue.get("body")) if on_pr else [number(issue.get("number"))]
        everyone = on_pr and not issues
    elif event in ("pull_request", "pull_request_review"):
        issues = closes(obj("pull_request").get("body"))
        everyone, office = not issues, event == "pull_request"
    elif event == "workflow_run":
        run = obj("workflow_run")
        m = RUN_NAME.fullmatch(str(run.get("display_title") or run.get("name") or ""))
        issues, everyone = ([int(m[1])], False) if m else ([], True)
    elif event == "check_run":
        everyone = True
    ids = [delivery_id(repo, n) for n in issues if n]
    return ids + ([f"{repo}:{ALL}"] if everyone else []) + (["office"] if office else [])


def running_deliveries(repo: str, ids: list[str]) -> list[str]:
    """The delivery ids of one repository among running workflow ids (`delivery-<owner>.<repo>-<digits>` only)."""
    pattern = re.compile(re.escape(delivery_id(repo, 0)[:-1]) + r"\d+")
    return sorted(i for i in ids if pattern.fullmatch(i))


class Bridge:
    """Verified events to pokes. `send(wid)` signals one workflow; `running()` lists running DeliveryWorkflow ids.

    Coalescing: a poke to a workflow that was poked less than WINDOW seconds ago is dropped. That loses nothing: a
    poked workflow (from D-161 on) waits SETTLE (longer than WINDOW) before it reads, so the read that the first poke
    starts happens after the event of the dropped one. A burst (a pull request opened, its checks queued, a label) is
    one signal and one read."""

    def __init__(self, secret: bytes, repos, send, running, clock=time.monotonic):
        self.secret, self.repos, self.send, self.running, self.clock = secret, repos, send, running, clock
        self.last: dict[str, float] = {}
        self.lock = threading.Lock()

    def accept(self, event: str, body: bytes, signature: str | None) -> tuple[int, list[str]]:
        """HTTP status and the workflow ids to poke. Nothing is parsed before the signature verifies."""
        if not verify(self.secret, body, signature):
            return 401, []
        if event == "ping":
            return 200, []
        try:
            payload = json.loads(body)
        except ValueError:
            return 400, []
        return 202, targets(event, payload, self.repos())

    def due(self, wid: str) -> bool:
        with self.lock:
            now = self.clock()
            if now - self.last.get(wid, float("-inf")) < WINDOW:
                return False
            self.last[wid] = now
            if len(self.last) > 1000:  # bounded: forget the oldest
                for old in sorted(self.last, key=self.last.get)[:500]:
                    del self.last[old]
            return True

    async def poke(self, wids: list[str]) -> list[str]:
        """Send one poke to each target still due; a finished or unknown workflow is skipped. Returns the ids poked."""
        expanded = []
        for wid in wids:
            if wid.endswith(":" + ALL):
                expanded += running_deliveries(wid[:-len(ALL) - 1], await self.running())
            else:
                expanded.append(wid)
        sent = []
        for wid in dict.fromkeys(expanded):
            if not self.due(wid):
                continue
            try:
                await self.send(wid)
                sent.append(wid)
            except Exception:  # noqa: BLE001  not running (finished, never started): the poll covers the rest
                pass
        return sent


def handler(bridge: Bridge, loop: asyncio.AbstractEventLoop):
    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "deftfolk-events", ""

        def answer(self, status):
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):  # noqa: N802
            self.answer(200 if self.path == "/healthz" else 404)

        def do_POST(self):  # noqa: N802
            if self.path != PATH:
                return self.answer(404)
            try:
                length = int(self.headers.get("Content-Length") or "-1")
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                return self.answer(413 if length > MAX_BODY else 411)
            body = self.rfile.read(length)
            status, wids = bridge.accept(str(self.headers.get("X-GitHub-Event") or ""), body,
                                         self.headers.get("X-Hub-Signature-256"))
            self.answer(status)
            if wids:
                asyncio.run_coroutine_threadsafe(bridge.poke(wids), loop)

        def log_message(self, fmt, *args):  # the request line and status only: never headers, body or secret
            sys.stderr.write(f"events: {self.command} {self.path.split('?')[0][:40]} {args[1] if len(args) > 1 else ''}\n")

    return Handler


def connected() -> list[str]:
    return [r for r in os.environ.get("DEFTFOLK_REPOS", "").strip('"').split() if SLUG.fullmatch(r)]


async def serve(bridge: Bridge, host: str = "0.0.0.0", port: int = PORT):
    server = ThreadingHTTPServer((host, port), handler(bridge, asyncio.get_running_loop()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"events: listening on {host}:{port}{PATH} for {', '.join(bridge.repos()) or 'no repositories yet'}")
    try:
        await asyncio.Event().wait()
    finally:
        server.shutdown()


async def main():
    if os.environ.get("DEFTFOLK_GITHUB_EVENTS", "").strip() != "1":
        print("events: off (DEFTFOLK_GITHUB_EVENTS is not 1); workflows poll every 5 minutes. Nothing listens.")
        await asyncio.Event().wait()  # the container stays up without a socket, so the pod's restart policy is quiet
    secret = os.environ.get("DEFTFOLK_GITHUB_EVENTS_SECRET", "").strip().encode()
    if len(secret) < SECRET_MIN:
        print("events: refusing to listen: the webhook secret is missing or shorter than 32 characters "
              "(secrets/github-events.env, written by 'deftfolk up')", file=sys.stderr)
        await asyncio.Event().wait()
    from temporalio.client import Client
    from temporalio.service import RPCError
    while True:
        try:
            client = await Client.connect(os.environ.get("TEMPORAL_ADDRESS", "127.0.0.1:7233"))
            break
        except (RPCError, RuntimeError, OSError):
            await asyncio.sleep(5)

    async def send(wid):
        await client.get_workflow_handle(wid).signal("poke")

    async def running():
        query = "WorkflowType = 'DeliveryWorkflow' AND ExecutionStatus = 'Running'"
        return [w.id async for w in client.list_workflows(query)]

    await serve(Bridge(secret, connected, send, running), port=int(os.environ.get("DEFTFOLK_EVENTS_LISTEN_PORT", PORT)))


if __name__ == "__main__":
    asyncio.run(main())
