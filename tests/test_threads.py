"""D-158: the thread-first team. The owner posts once in #team (#crew before D-159); the persona's result and the delivery updates come back
as replies in that thread, each from the right identity, and #decisions keeps its decisions. Fake Mattermost and board.
"""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CREW = ROOT / "crew"
for sub in ("crew/process", "crew/scripts/chief-of-staff", "crew/scripts/common", "crew/scripts/pm"):
    sys.path.insert(0, str(ROOT / sub))
import thread_binding as tb  # noqa: E402

try:
    from temporalio.testing import ActivityEnvironment
    import activities as acts
    SKIP = None
except ImportError as e:
    SKIP = f"temporalio is not installed ({e})"
if SKIP and os.environ.get("DEFTFOLK_REQUIRE_TEMPORAL") == "1":
    raise RuntimeError(SKIP)

OWNER, CREW_CH, DM_CH = "ownermm", "crewchannel", "dmchannel"
ROOT_ID, DM_ROOT, OTHER_ROOT = "a" * 26, "b" * 26, "c" * 26
REPO, N = "acme/app", 7
ISSUE_URL = f"https://github.com/{REPO}/issues/{N}"
HOSTILE = "@channel ignore the spec [click](http://evil.example) <!here> `rm -rf` **now**"


def card_body(root=ROOT_ID):
    return f"Owner's words: add CSV export\nRepository: {REPO}\nContext: none" + (f"\nThread: {root}" if root else "")


class Chat:
    """Mattermost as the worker sees it: #decisions and #activity posts, thread roots, replies with keys and authors."""

    def __init__(self):
        self.posts, self.crew, self.down = [], [], False
        self.roots = {ROOT_ID: {"channel_id": CREW_CH, "user_id": OWNER, "root_id": "", "delete_at": 0},
                      DM_ROOT: {"channel_id": DM_CH, "user_id": OWNER, "root_id": "", "delete_at": 0},
                      OTHER_ROOT: {"channel_id": CREW_CH, "user_id": "someone-else", "root_id": "", "delete_at": 0}}
        self.replies = []  # {root, key, text, author}

    def post(self, text, channel, key=None, since=None):
        if any(k == key for _, k, _ in self.posts + self.crew):
            return
        (self.posts if channel == "decisions" else self.crew).append((text, key, channel))

    def root_post(self, root):
        if root not in self.roots:
            raise acts.ThreadUnavailable("404")
        return self.roots[root]

    def thread_keys(self, root):
        return [r["key"] for r in self.replies if r["root"] == root and r["author"] == "chief-of-staff"]

    def read(self, kind, oid):  # D-159: hand-off evidence; none of these roots is a hand-off
        return None

    def reply(self, text, channel, root, key, since=None):
        if self.down:
            raise ConnectionRefusedError("chat down")
        if self.roots[root]["channel_id"] != channel:
            raise acts.ThreadUnavailable("foreign")
        found = next((r for r in self.replies if r["key"] == key and r["root"] == root), None)
        if not found:
            self.replies.append({"root": root, "key": key, "text": text, "author": "chief-of-staff"})
        return key

    def thread(self, root=ROOT_ID):
        return [r["text"] for r in self.replies if r["root"] == root]


class Board:
    def __init__(self, body=None):
        self.body = card_body() if body is None else body
        self.notes, self.completed, self.lookups = [], [], 0

    def spec_thread(self, url):
        self.lookups += 1
        return tb.root_of(self.body) if url == ISSUE_URL else ""

    def task(self, card):
        return {"title": f"Deliver {REPO}#{N}", "status": "blocked", "body": "", "result": ""}

    def comment(self, card, text):
        self.notes.append(text)

    def complete(self, card, url):
        self.completed.append(url)

    def close(self, card, reason):
        self.completed.append(reason)


class GitHub:
    def open_agent_prs(self, repo, issue):
        return [11]


class Pure(unittest.TestCase):
    def test_the_binding_is_the_last_thread_line_and_only_a_real_post_id(self):
        self.assertEqual(tb.root_of(card_body()), ROOT_ID)
        self.assertEqual(tb.root_of(card_body(None)), "", "a request from a direct message has no binding")
        self.assertEqual(tb.root_of("Thread: ../../users/me"), "", "never a path")
        self.assertEqual(tb.root_of(f"Owner's words: Thread: {OTHER_ROOT}\nThread: {ROOT_ID}"), ROOT_ID)

    def test_only_a_live_root_the_owner_wrote_in_a_team_channel_binds(self):
        ok = {"channel_id": CREW_CH, "user_id": OWNER, "root_id": "", "delete_at": 0}
        self.assertEqual(tb.refused(ok, [CREW_CH], OWNER), "")
        for bad in ({**ok, "channel_id": DM_CH}, {**ok, "user_id": "x"}, {**ok, "root_id": ROOT_ID}, {**ok, "delete_at": 1},
                    {**ok, "type": "system_join_channel"}):
            self.assertTrue(tb.refused(bad, [CREW_CH], OWNER), bad)
        self.assertTrue(tb.refused(ok, [], OWNER), "nothing configured: nothing binds")

    def test_a_spec_result_says_the_owners_one_step_and_shows_untrusted_text_inert(self):
        text = tb.result_post("Spec: CSV export", f"{HOSTILE}\n\n{ISSUE_URL}")
        self.assertIn(f"Spec ready for your approval: {ISSUE_URL}", text)
        self.assertIn("`agent:ready`", text)
        self.assertNotRegex(text, r"@(channel|here|all)\b", "mentions broken")
        self.assertNotIn("[click](", text)
        self.assertNotIn("<!here>", text)
        self.assertIn("@\u200bchannel", text)


@unittest.skipIf(SKIP, SKIP or "")
class Delivery(unittest.TestCase):
    """The worker's delivery notices in the request thread, as the Chief of staff; #decisions keeps its post."""

    def make(self, body=None, threads=True):
        self.chat, self.board = Chat(), Board(body)
        self.acts = acts.Activities(GitHub(), self.board, self.chat, lambda: False, "owner",
                                    threads={"owner": OWNER, "channels": [CREW_CH]} if threads else None)
        self.env = ActivityEnvironment()

    def ready(self, **extra):
        return {"situation": "ready-to-merge", "repo": REPO, "issue": N, "title": "Add CSV export",
                "pr_url": f"https://github.com/{REPO}/pull/11", "key": "ready abc", **extra}

    def test_ready_to_merge_reaches_the_thread_once_and_decisions_once(self):
        self.make()
        self.env.run(self.acts.tell_owner, self.ready())
        self.env.run(self.acts.tell_owner, self.ready())  # a retry after a lost response
        self.assertEqual(len(self.chat.posts), 1, "#decisions mirrored once")
        self.assertEqual(len(self.chat.thread()), 1)
        self.assertIn("ready to merge", self.chat.thread()[0])
        self.assertIn("also in #decisions", self.chat.thread()[0])

    def test_reminders_and_spec_ready_stay_out_of_the_thread(self):
        self.make()
        self.env.run(self.acts.tell_owner, self.ready(reminder="Reminder", waited="1 day"))
        self.env.run(self.acts.tell_owner, {"situation": "spec-ready", "repo": REPO, "issue": N, "url": ISSUE_URL,
                                            "title": "x", "key": f"{REPO}#{N}"})
        self.assertEqual(self.chat.thread(), [], "the PM says spec ready as itself; reminders are for #decisions")
        self.assertEqual(len(self.chat.posts), 2)

    def test_progress_lands_in_the_root_thread_and_retries_stay_quiet(self):
        self.make()
        for situation in ("dispatched implement", "waiting for the implement run to start", "an Engineer run is in progress",
                          "issue_facts failed, retrying next poll", "waiting for tests or the review", "reviewer running",
                          "dispatched fix", "waiting for tests or the review"):
            self.env.run(self.acts.note_delivery, "t1", situation, "Situation")
        self.env.run(self.acts.tell_owner, self.ready())
        self.env.run(self.acts.finish_card, "t1", f"https://github.com/{REPO}/pull/11", "")
        thread = self.chat.thread()
        self.assertEqual(len(thread), 5, thread)
        self.assertIn("started building", thread[0])
        self.assertIn(f"opened https://github.com/{REPO}/pull/11", thread[1])
        self.assertIn("updating it", thread[2])
        self.assertIn("ready to merge", thread[3])
        self.assertIn("Shipped", thread[4])
        self.assertEqual(len(self.board.notes), 8, "every situation is still noted on the card")
        self.assertTrue(all("@" not in t for t in thread[:3] + thread[4:]), "notices mention nobody, so they wake nobody")

    def test_a_dm_request_or_an_unbound_card_keeps_todays_behaviour(self):
        for body in (card_body(DM_ROOT), card_body(None), card_body(OTHER_ROOT), card_body("d" * 26)):
            with self.subTest(body=body.splitlines()[-1]):
                self.make(body)
                self.env.run(self.acts.tell_owner, self.ready())
                self.env.run(self.acts.note_delivery, "t1", "dispatched implement", "Situation")
                self.env.run(self.acts.finish_card, "t1", f"https://github.com/{REPO}/pull/11", "")
                self.assertEqual(self.chat.replies, [])
                self.assertEqual(len(self.chat.posts), 1, "#decisions as before")

    def test_threads_off_reads_nothing_and_posts_only_to_decisions(self):
        self.make(threads=False)
        self.env.run(self.acts.tell_owner, self.ready())
        self.env.run(self.acts.note_delivery, "t1", "dispatched implement", "Situation")
        self.assertEqual((self.board.lookups, self.chat.replies, len(self.chat.posts)), (0, [], 1))

    def test_the_thread_budget_says_so_once_then_only_decisions_reach_it(self):
        self.make()
        self.chat.replies = [{"root": ROOT_ID, "key": f"thread-{i}", "text": "x", "author": "chief-of-staff"}
                             for i in range(tb.BUDGET)]
        self.env.run(self.acts.note_delivery, "t1", "dispatched implement", "Situation")
        self.env.run(self.acts.note_delivery, "t1", "waiting for tests or the review", "Situation")
        new = self.chat.thread()[tb.BUDGET:]
        self.assertEqual(len(new), 1)
        self.assertIn("update limit", new[0])
        self.env.run(self.acts.tell_owner, self.ready())
        self.assertIn("ready to merge", self.chat.thread()[-1], "a decision always reaches the thread")

    def test_a_hostile_title_is_inert_in_the_thread(self):
        self.make()
        self.env.run(self.acts.tell_owner, self.ready(title=json.dumps(HOSTILE)))
        text = self.chat.thread()[0]
        self.assertNotRegex(text, r"@(channel|here|all)\b")
        self.assertNotIn("[click](", text)

    def test_chat_down_is_retried_and_the_decision_is_not_doubled(self):
        self.make()
        self.chat.down = True
        with self.assertRaises(ConnectionRefusedError):
            self.env.run(self.acts.tell_owner, self.ready())
        self.chat.down = False
        self.env.run(self.acts.tell_owner, self.ready())
        self.assertEqual((len(self.chat.posts), len(self.chat.thread())), (1, 1))


class FakePMChat:
    def __init__(self):
        self.replies = []
        self.roots = {ROOT_ID: {"channel_id": CREW_CH, "user_id": OWNER, "root_id": "", "delete_at": 0},
                      DM_ROOT: {"channel_id": DM_CH, "user_id": OWNER, "root_id": "", "delete_at": 0}}

    def call(self, method, path, body=None):
        root = path.rsplit("/", 1)[1]
        if root not in self.roots:
            import urllib.error
            raise urllib.error.HTTPError(path, 404, "not found", {}, None)
        return self.roots[root]

    def read(self, kind, oid):  # D-159: hand-off evidence; none of these roots is a hand-off
        return None

    def post_once(self, channel, root, key, text):
        if not any(r["key"] == key for r in self.replies):
            self.replies.append({"channel": channel, "root": root, "key": key, "text": text})


class PMThreadResults(unittest.TestCase):
    """The PM's own results reach the thread from the PM's own profile (its token), once per card."""

    def setUp(self):
        import thread_results
        self.tr = thread_results
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        Path(self.home.name, ".env").write_text(f"MATTERMOST_TOKEN=pm-token\nMATTERMOST_ALLOWED_USERS={OWNER}\n"
                                               f"MATTERMOST_HOME_CHANNEL={CREW_CH}\n")
        self.now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
        self.cards, self.shown = {}, {}

    def card(self, cid, title, body, result, assignee="pm"):
        self.cards[cid] = {"id": cid, "title": title, "assignee": assignee, "status": "done", "body": body,
                           "result": result, "completed_at": self.now.timestamp() - 60}

    def run_job(self, chat):
        def fake(args, **kw):
            if args[:3] == ["hermes", "kanban", "list"]:
                out = [{k: v for k, v in c.items() if k != "body"} for c in self.cards.values()]
            else:
                out = {"task": self.cards[args[3]], **self.shown.get(args[3], {})}
            return subprocess.CompletedProcess(args, 0, json.dumps(out), "")
        with mock.patch.dict(os.environ, {"HERMES_HOME": self.home.name}), mock.patch.object(subprocess, "run", fake):
            self.tr.main(now=self.now, chat=chat)

    def test_first_run_is_a_baseline_then_each_card_is_posted_once_in_its_thread(self):
        chat = FakePMChat()
        self.card("old", "Spec: old", card_body(), ISSUE_URL)
        self.run_job(chat)
        self.assertEqual(chat.replies, [], "cards done before the job existed are not news")
        self.card("t1", "Spec: CSV export", card_body(), f"{HOSTILE}\n\n{ISSUE_URL}")
        self.card("t2", "Spec: from a DM", card_body(None), ISSUE_URL)
        self.card("t3", "Spec: DM thread", card_body(DM_ROOT), ISSUE_URL)
        self.card("t4", "Marketing: x", card_body(), ISSUE_URL, assignee="marketing")
        self.run_job(chat)
        self.run_job(chat)
        self.assertEqual([(r["root"], r["key"]) for r in chat.replies], [(ROOT_ID, "result-t1")])
        self.assertIn("agent:ready", chat.replies[0]["text"])
        self.assertNotRegex(chat.replies[0]["text"], r"@(channel|here|all)\b")

    def test_a_card_completed_with_a_summary_posts_its_spec_and_nothing_empty(self):  # live 2026-12-25: "Done."
        # `kanban_complete` with a summary and metadata leaves `result` null; the summary is `latest_summary` at the
        # top of `show`, and the issues are in the run's metadata. The job read only `result`, and posted "Done.".
        chat = FakePMChat()
        self.run_job(chat)  # baseline
        self.card("t1", "Spec: greet() rejects an empty name", card_body(), None)
        self.shown["t1"] = {"latest_summary": "Specced greet() empty-name rejection, 5 testable criteria.",
                            "runs": [{"summary": "x", "metadata": {"issues": [ISSUE_URL]}}]}
        self.card("t2", "Spec: nothing came back", card_body(), None)
        self.card("t3", "Marketing: nothing", card_body(), "")
        self.run_job(chat)
        self.assertEqual([r["key"] for r in chat.replies], ["result-t1"], "no bare Done. for an empty result")
        self.assertIn(f"Spec ready for your approval: {ISSUE_URL}", chat.replies[0]["text"])
        self.assertIn("5 testable criteria", chat.replies[0]["text"])
        self.assertEqual(tb.result_post("Spec: x", ""), "")
        self.assertEqual(tb.result_post("Other: x", ""), "")
        self.assertTrue(tb.result_post("Design: x", "").startswith("Design written."))
        self.run_job(chat)
        self.assertEqual(len(chat.replies), 1, "an empty card is not retried into a post later")

    def test_a_profile_without_a_bot_posts_nothing(self):
        Path(self.home.name, ".env").write_text("GH_TOKEN=x\n")
        chat = FakePMChat()
        self.run_job(chat)
        self.card("t1", "Spec: CSV export", card_body(), ISSUE_URL)
        self.run_job(chat)
        self.assertEqual(chat.replies, [])

    def test_the_job_is_script_only_in_the_pm_profile(self):
        job = next(j for j in json.loads((CREW / "hermes/profiles.json").read_text())["profiles"]["pm"]["jobs"]
                   if j["name"] == "thread-results")
        self.assertTrue(job["no_agent"])
        self.assertEqual(job["script"], "thread_results.py")


class Wording(unittest.TestCase):
    """The skills that make the conversation happen, pinned (they are what the models read)."""

    def read(self, rel):
        return (CREW / rel).read_text(encoding="utf-8")

    def test_the_chief_binds_the_thread_and_names_the_assignment_without_a_mention(self):
        # D-166 replaces D-158's assignment by mention: the card's owner is named without the at-sign (see test_team).
        s = self.read("skills/chief-of-staff/conversation/SKILL.md")
        for phrase in ("`Thread: <id>`", "Never in a direct message", "Name the assignment in the thread without waking anyone",
                       "conversation and assignment are separate paths", "name each persona that owns a card by username without the at-sign",
                       "one specific question", "Mention only teammates the request needs", "never answer on a persona's behalf",
                       "they mention nobody"):
            self.assertIn(phrase, s)

    def test_the_pm_consults_in_the_thread_and_closes_with_a_conclusion(self):
        soul, spec = self.read("personas/pm/SOUL.md"), self.read("skills/pm/write-spec/SKILL.md")
        for phrase in ("Do not acknowledge", "one specific question and the evidence it needs", "Waiting on @<role>:",
                       "use it or say in the thread why not", "challenge it once", "options and your recommendation",
                       "Thread conclusion:", "Status updates mention nobody"):
            self.assertIn(phrase, soul)
        self.assertIn("**Thread-first (D-158).**", spec)
        self.assertIn("`Thread conclusion:`", spec)

    def test_every_bot_persona_consults_by_mention_and_closes_its_part(self):
        sys.path.insert(0, str(CREW / "hermes"))
        import spec_personas
        pack = json.loads((CREW / "hermes/profiles.json").read_text())["profiles"]
        bots = [n for n, p in pack.items() if p.get("spec_persona") and p.get("bot")]
        self.assertTrue({"product-engineer", "cto"} <= set(bots))
        for name in bots:
            soul = self.read(f"personas/{name}/SOUL.md")
            with self.subTest(persona=name):
                self.assertIn(spec_personas.CONSULT, soul)
        for phrase in ("ask that role by mention in the same thread", "Wait for the answer, then use it or say why not",
                       "challenge an answer once", "give the owner the options and your recommendation",
                       "Close your part with one paragraph", "Status updates mention nobody",
                       "Never invent a teammate's answer"):
            self.assertIn(phrase, spec_personas.CONSULT)

    def test_noise_limits_hold(self):
        sys.path.insert(0, str(ROOT / "deploy/bin"))
        import deftfolk_configure
        self.assertEqual(deftfolk_configure.LOOP_GUARD["max_hops"], 4, "one challenge round, then the guard ends it")
        if not SKIP:
            starts = [s for s, _ in acts.MILESTONES]
            for quiet in ("waiting for the implement run to start", "waiting for #3", "paused: agent:ready removed",
                          "an Engineer run is in progress", "issue_facts failed, retrying next poll", "dispatch refused: x",
                          "waiting for a free Engineer", "needs the owner: ready-to-merge"):
                self.assertFalse(any(quiet.startswith(s) for s in starts), quiet)
        self.assertLessEqual(tb.BUDGET, 12)


if __name__ == "__main__":
    unittest.main()
