"""D-161: GitHub events wake the workflows (crew/process/events.py, the `poke` signal, deploy wiring).

The pure parts (signature, event mapping, coalescing, the HTTP endpoint, the forwarder's commands and the switch) run
everywhere; the pokes run real workflows on Temporal's time-skipping test server with the fakes of test_process.
"""
import asyncio
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for sub in ("crew/process", "crew/scripts/chief-of-staff", "crew/scripts/common", "deploy/bin"):
    sys.path.insert(0, str(ROOT / sub))
sys.path.insert(0, str(ROOT / "tests"))

import events  # noqa: E402
import deftfolk_events  # noqa: E402
import test_process as tp  # noqa: E402

SECRET = b"s" * 64
REPOS = ["Org/app", "Org/app-extra"]


def sign(body, secret=SECRET):
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def payload(**kw):
    return {"repository": {"full_name": "Org/app"}, **kw}


class Signature(unittest.TestCase):
    def test_valid_invalid_and_missing(self):
        body = b'{"action": "labeled"}'
        self.assertTrue(events.verify(SECRET, body, sign(body)))
        self.assertFalse(events.verify(SECRET, body, sign(body, b"t" * 64)), "another install's secret")
        self.assertFalse(events.verify(SECRET, body + b" ", sign(body)), "a changed body")
        self.assertFalse(events.verify(SECRET, body, None), "missing")
        self.assertFalse(events.verify(SECRET, body, ""), "empty")
        self.assertFalse(events.verify(SECRET, body, "sha1=" + hashlib.sha1(body).hexdigest()), "the old SHA-1 header")
        self.assertFalse(events.verify(b"", body, sign(body, b"")), "no secret configured verifies nothing")

    def test_nothing_is_parsed_before_the_signature(self):
        bridge = events.Bridge(SECRET, lambda: REPOS, None, None)
        with mock.patch.object(events.json, "loads", side_effect=AssertionError("parsed")):
            self.assertEqual(bridge.accept("issues", b"not json", "sha256=00"), (401, []))
            self.assertEqual(bridge.accept("issues", b"not json", None), (401, []))
        self.assertEqual(bridge.accept("issues", b"not json", sign(b"not json")), (400, []))
        self.assertEqual(bridge.accept("ping", b"{}", sign(b"{}")), (200, []))


class Mapping(unittest.TestCase):
    def t(self, event, data):
        return events.targets(event, data, REPOS)

    def test_issue_events_wake_the_delivery_and_the_office(self):
        for action in ("labeled", "unlabeled", "edited", "closed"):
            self.assertEqual(self.t("issues", payload(action=action, issue={"number": 7})), ["delivery-Org.app-7", "office"])
        self.assertEqual(self.t("issues", payload(action="opened", issue={"number": 7})), [], "not an action it follows")

    def test_pull_requests_resolve_to_their_issue_as_delivery_state_does(self):
        pr = {"number": 11, "body": "Implements it.\n\nCloses #7, fixes #9"}
        for action in ("opened", "synchronize", "closed"):
            self.assertEqual(self.t("pull_request", payload(action=action, pull_request=pr)),
                             ["delivery-Org.app-7", "delivery-Org.app-9", "office"])
        self.assertEqual(self.t("pull_request_review", payload(action="submitted", pull_request=pr)),
                         ["delivery-Org.app-7", "delivery-Org.app-9"])
        self.assertEqual(self.t("pull_request", payload(action="opened", pull_request={"number": 12, "body": None})),
                         ["Org/app:*", "office"], "no `Closes #N`: every running delivery of the repository looks")

    def test_comments_runs_and_checks(self):
        self.assertEqual(self.t("issue_comment", payload(action="created", issue={"number": 7})), ["delivery-Org.app-7"])
        self.assertEqual(self.t("issue_comment", payload(action="created", issue={
            "number": 11, "pull_request": {}, "body": "Closes #7"})), ["delivery-Org.app-7"], "a comment on the pull request")
        self.assertEqual(self.t("workflow_run", payload(action="completed", workflow_run={
            "display_title": "Engineer #7 fix 11"})), ["delivery-Org.app-7"], "the Engineer's run names its issue")
        self.assertEqual(self.t("workflow_run", payload(action="completed", workflow_run={"display_title": "Reviewer #11"})),
                         ["Org/app:*"])
        self.assertEqual(self.t("check_run", payload(action="completed")), ["Org/app:*"])
        self.assertEqual(self.t("check_run", payload(action="created")), [])

    def test_untrusted_payloads_choose_nothing_else(self):
        self.assertEqual(self.t("issues", {"action": "labeled", "repository": {"full_name": "Else/repo"}, "issue": {"number": 7}}),
                         [], "only connected repositories")
        self.assertEqual(self.t("issues", payload(action="labeled", issue={"number": "7; drop"})), ["office"])
        self.assertEqual(self.t("issues", payload(action="labeled", issue={"number": True})), ["office"])
        self.assertEqual(self.t("issues", {"action": "labeled", "repository": {"full_name": "../etc"}, "issue": {"number": 7}}), [])
        self.assertEqual(self.t("push", payload(action="labeled")), [], "events it does not follow")
        self.assertEqual(self.t("issues", ["not", "a", "dict"]), [])
        many = " ".join(f"Closes #{n}" for n in range(1, 50))
        self.assertEqual(len(self.t("pull_request_review", payload(action="submitted", pull_request={"body": many}))),
                         events.MAX_REFS)
        self.assertEqual(self.t("issues", {"action": "closed", "repository": {"full_name": "org/APP"}, "issue": {"number": 7}}),
                         ["delivery-Org.app-7", "office"], "GitHub's spelling, the configured workflow id")

    def test_repository_wide_pokes_only_that_repository(self):
        running = ["delivery-Org.app-7", "delivery-Org.app-extra-7", "delivery-Org.app-8", "office", "delivery-Org.app-x"]
        self.assertEqual(events.running_deliveries("Org/app", running), ["delivery-Org.app-7", "delivery-Org.app-8"])


class Coalescing(unittest.TestCase):
    def test_a_burst_is_one_poke_per_workflow(self):
        sent, now = [], [100.0]

        async def send(wid):
            sent.append(wid)

        async def running():
            return ["delivery-Org.app-7", "delivery-Org.app-8"]

        bridge = events.Bridge(SECRET, lambda: REPOS, send, running, clock=lambda: now[0])
        burst = [["delivery-Org.app-7", "office"], ["Org/app:*"], ["delivery-Org.app-7"], ["office"]]
        for wids in burst:
            asyncio.run(bridge.poke(wids))
        self.assertEqual(sent, ["delivery-Org.app-7", "office", "delivery-Org.app-8"])
        self.assertGreater(tp.delivery.SETTLE.total_seconds() if not tp.SKIP else 15, events.WINDOW,
                           "the workflow settles longer than the bridge drops, so a dropped poke is still read")
        now[0] += events.WINDOW
        asyncio.run(bridge.poke(["delivery-Org.app-7"]))
        self.assertEqual(sent[-1], "delivery-Org.app-7", "after the window it pokes again")

    def test_a_finished_workflow_is_skipped(self):
        async def send(wid):
            raise RuntimeError("workflow not found")

        bridge = events.Bridge(SECRET, lambda: REPOS, send, None)
        self.assertEqual(asyncio.run(bridge.poke(["delivery-Org.app-7"])), [])


class Endpoint(unittest.IsolatedAsyncioTestCase):
    """The HTTP endpoint end to end, on an ephemeral loopback port, with a recording sender."""

    async def test_verified_events_poke_and_the_rest_are_dropped(self):
        sent = []

        async def send(wid):
            sent.append(wid)

        bridge = events.Bridge(SECRET, lambda: REPOS, send, None)
        server = events.ThreadingHTTPServer(("127.0.0.1", 0), events.handler(bridge, asyncio.get_running_loop()))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}"

        def post(body, event="issues", signature=None, path="/github"):
            headers = {"X-GitHub-Event": event, "Content-Type": "application/json"}
            if signature is not None:
                headers["X-Hub-Signature-256"] = signature
            try:
                with urllib.request.urlopen(urllib.request.Request(url + path, body, headers), timeout=5) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                e.close()
                return e.code

        body = json.dumps(payload(action="labeled", issue={"number": 7})).encode()
        loop = asyncio.get_running_loop()
        with mock.patch.object(sys, "stderr") as err:
            self.assertEqual(await loop.run_in_executor(None, post, body, "issues", sign(body, b"x" * 64)), 401)
            self.assertEqual(await loop.run_in_executor(None, post, body, "issues", None), 401)
            self.assertEqual(await loop.run_in_executor(None, post, body, "issues", sign(body), "/other"), 404)
            await asyncio.sleep(0.1)
            self.assertEqual(sent, [], "nothing unverified is poked")
            self.assertEqual(await loop.run_in_executor(None, post, body, "issues", sign(body)), 202)
            for _ in range(50):
                await asyncio.sleep(0.02)
                if sent:
                    break
        self.assertEqual(sent, ["delivery-Org.app-7", "office"])
        logged = "".join(str(c) for c in err.write.call_args_list)
        self.assertNotIn(SECRET.decode(), logged)
        self.assertNotIn("labeled", logged, "never the payload")


class Switch(unittest.IsolatedAsyncioTestCase):
    async def test_off_means_no_bridge(self):
        serve = mock.AsyncMock()
        with mock.patch.dict(os.environ, {"DEFTFOLK_GITHUB_EVENTS": "0", "DEFTFOLK_GITHUB_EVENTS_SECRET": "x" * 64}), \
                mock.patch.object(events, "serve", serve), mock.patch("builtins.print"):
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(events.main(), 0.3)
        serve.assert_not_called()

    async def test_a_short_secret_refuses_to_listen(self):
        serve = mock.AsyncMock()
        with mock.patch.dict(os.environ, {"DEFTFOLK_GITHUB_EVENTS": "1", "DEFTFOLK_GITHUB_EVENTS_SECRET": "short"}), \
                mock.patch.object(events, "serve", serve), mock.patch("builtins.print"):
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(events.main(), 0.3)
        serve.assert_not_called()


class Forwarder(unittest.TestCase):
    ENV = {"DEFTFOLK_GITHUB_EVENTS": "1", "DEFTFOLK_GITHUB_EVENTS_SECRET": "k" * 64, "DEFTFOLK_EVENTS_PORT": "8790",
           "CONNECTED_REPOS": '"Org/app Org/site"'}

    def test_one_forwarder_per_repository_to_the_bridge(self):
        cmds = deftfolk_events.commands(self.ENV)
        self.assertEqual([c[3] for c in cmds], ["--repo=Org/app", "--repo=Org/site"])
        self.assertEqual(cmds[0][:3], ["gh", "webhook", "forward"])
        self.assertIn("--url=http://127.0.0.1:8790/github", cmds[0])
        self.assertEqual(set(cmds[0][4][len("--events="):].split(",")), set(events.EVENTS), "the events the bridge maps")
        self.assertNotIn("k" * 64, " ".join(deftfolk_events.redacted(cmds[0])), "the secret is never printed")

    def test_off_starts_nothing(self):
        popen = mock.Mock()
        with mock.patch("builtins.print"), mock.patch.object(subprocess, "run") as run:
            self.assertEqual(deftfolk_events.forward({**self.ENV, "DEFTFOLK_GITHUB_EVENTS": "0"}, popen=popen), 0)
            self.assertEqual(deftfolk_events.forward({k: v for k, v in self.ENV.items() if k != "DEFTFOLK_GITHUB_EVENTS"},
                                                     popen=popen), 0)
        popen.assert_not_called()
        run.assert_not_called()

    def test_on_supervises_and_restarts(self):
        procs = []

        def popen(cmd):
            p = mock.Mock(returncode=1)
            p.poll.return_value = 1  # exits at once: started again after a pause
            procs.append(cmd)
            return p

        with mock.patch("builtins.print"), mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            deftfolk_events.forward(self.ENV, popen=popen, sleep=lambda s: None, rounds=2)
        self.assertEqual([c[3] for c in procs], ["--repo=Org/app", "--repo=Org/site"] * 2)


class Deploy(unittest.TestCase):
    def test_the_bridge_container_holds_no_credential_but_its_secret(self):
        pod = (ROOT / "deploy/kube/deftfolk.yaml").read_text()
        block = pod[pod.index("    - name: events\n"):pod.index("  volumes:\n")]
        self.assertIn("{containerPort: 8790, hostPort: ${DEFTFOLK_EVENTS_PORT}, hostIP: 127.0.0.1}", block)
        self.assertIn("secretKeyRef: {name: deftfolk-github-events, key: secret}", block)
        self.assertIn('{name: DEFTFOLK_GITHUB_EVENTS, value: "${DEFTFOLK_GITHUB_EVENTS}"}', block)
        mounts = re.findall(r"\{name: ([\w-]+), mountPath", block)
        self.assertEqual(sorted(mounts), ["crew-scripts", "process"], "no App key, profile .env, board or switch")
        self.assertTrue(all("readOnly: true" in line for line in block.splitlines() if "mountPath" in line))

    def test_off_by_default_and_the_secret_is_generated_owner_only(self):
        cli = (ROOT / "deploy/bin/deftfolk").read_text()
        self.assertIn(': "${DEFTFOLK_GITHUB_EVENTS:=0}"', cli)
        self.assertRegex(cli, r"umask 077; printf 'DEFTFOLK_GITHUB_EVENTS_SECRET=%s\\n' \"\$\(openssl rand -hex 32\)\" > \"\$SECRETS/github-events.env\"")
        self.assertIn("#DEFTFOLK_GITHUB_EVENTS=1", (ROOT / "deploy/config.example.env").read_text())
        plist = (ROOT / "deploy/launchd/dev.deftfolk.events.plist").read_text()
        self.assertIn("<string>events</string><string>forward</string>", plist)


@unittest.skipIf(tp.SKIP, tp.SKIP or "")
class Pokes(unittest.IsolatedAsyncioTestCase):
    """A poke wakes the wait on the time-skipping server: the reaction comes well inside one poll (5 minutes).
    The harness of test_process.Process, without inheriting its tests."""
    asyncSetUp, asyncTearDown = tp.Process.asyncSetUp, tp.Process.asyncTearDown
    start_worker, stop_worker, deliver, office, polls = (tp.Process.start_worker, tp.Process.stop_worker,
                                                         tp.Process.deliver, tp.Process.office, tp.Process.polls)

    def reads(self, history, name="issue_facts"):
        return sum(1 for e in history.events if e.HasField("activity_task_scheduled_event_attributes")
                   and e.activity_task_scheduled_event_attributes.activity_type.name == name)

    async def after_poll(self, handle, name="issue_facts"):
        """Skip until a poll has just read, so the next poll is almost 5 minutes away."""
        before = self.reads(await handle.fetch_history(), name)
        for _ in range(80):
            await self.env.sleep(timedelta(seconds=5))
            await asyncio.sleep(0.1)
            now = self.reads(await handle.fetch_history(), name)
            if now > before:
                return now
        self.fail("no poll")

    async def soon(self, until, seconds=40):
        """Skip less than a poll: what happens now happened because of the poke."""
        for _ in range(seconds // 5):
            await self.env.sleep(timedelta(seconds=5))
            await asyncio.sleep(0.1)
            if until():
                return True
        return until()

    async def test_a_poke_wakes_the_delivery(self):
        handle = await self.deliver()
        await self.polls(until=lambda: self.world.dispatches)
        await self.after_poll(handle)
        self.world.finish_runs()
        self.world.open_pr()
        self.assertFalse(await self.soon(lambda: self.chat.posts, 20), "without a poke it waits for the poll")
        await handle.signal(tp.delivery.DeliveryWorkflow.poke)
        self.assertTrue(await self.soon(lambda: self.chat.posts), "the poke made it look now")
        self.assertIn("ready to merge", self.chat.posts[0])

    async def test_a_poke_with_no_change_dispatches_nothing(self):
        handle = await self.deliver()
        await self.polls(until=lambda: self.world.dispatches)
        before = await self.after_poll(handle)
        for _ in range(3):
            await handle.signal(tp.delivery.DeliveryWorkflow.poke)
            await self.soon(lambda: False, 30)
        self.assertEqual(len(self.world.dispatches), 1, "a poke is no approval: nothing new is dispatched")
        self.assertEqual(self.chat.posts, [])
        self.assertGreaterEqual(self.reads(await handle.fetch_history()), before + 3, "each poke re-read the facts")

    async def test_a_burst_of_pokes_is_one_read(self):
        handle = await self.deliver()
        await self.polls(until=lambda: self.world.dispatches)
        before = await self.after_poll(handle)
        await asyncio.gather(*(handle.signal(tp.delivery.DeliveryWorkflow.poke) for _ in range(10)))
        await self.soon(lambda: False, 40)
        self.assertEqual(self.reads(await handle.fetch_history()), before + 1, "ten pokes, one look")

    async def test_a_poke_wakes_the_office_for_a_new_approval(self):
        with self.world.lock:
            self.world.issue["labels"] = []
        await self.office()
        await self.polls(2)
        self.assertEqual(self.world.dispatches, [])
        handle = self.env.client.get_workflow_handle("office")
        await self.after_poll(handle, "labelled_issues")
        self.world.label("2026-12-10T00:20:00Z")
        await handle.signal(tp.delivery.OfficeWorkflow.poke)
        self.assertTrue(await self.soon(lambda: self.world.dispatches, 60), "the new approval started its delivery now")
