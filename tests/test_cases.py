"""D-154: the field journey (Deftfolk/skills journeys/field.md) through the technical recommendation, with visible peer
dialogue, on fake transports. Follows Deftfolk/skills docs/CLAUDE-CODE.md "First build", steps 1 to 4.

Support, FDE and Product Engineer have no profile in Deftfolk, so they are LABELLED TEST DOUBLES at the board boundary:
each completes its cards from the card it was given (the owner's synthetic request and the thread so far), never from
the expected outcome. PM is a real persona live; here every card is completed by a fake, as the board is a fake. The
tests assert actors, audience, stages, receipts and outcomes, not wording.
"""
import asyncio
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "crew/process"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cases  # noqa: E402  (pure: tested without the Temporal SDK)
import test_process as tp  # noqa: E402

GRAPH = cases.load_graph((ROOT / "crew/spec/workflows/field.json").read_text())
CHANNEL, OWNER_MM, ROOT_POST = "casechan", "owner-mm", "root1"
DOUBLES = {"support", "fde", "product-engineer"}
REQUEST = ("At one installation an import runs twice after reconnecting. Find the cause, propose a fix and verify it. "
           "Sanitized reproduction: replaying operation id op-1 after a timeout gives two records. "
           "Control: two operations op-2 and op-3 with identical content give two records.")
DRIFT = ("At one installation an import runs twice after reconnecting. Sanitized observation: the client retry setting "
         "on that installation was changed to 3; restoring the default removes the duplicate.")
NO_ID = ("At one installation an import runs twice after reconnecting. Sanitized observation: the retried request "
         "carries no operation id, so a retry and an intentional repeat look the same.")


def double(card: dict) -> str:
    """The labelled doubles and a fake PM: a result from the card's own text only (request and thread so far)."""
    role, title, body = card["assignee"], card["title"], card["body"]
    if title.startswith("Case question for"):
        if "Does the spec need" in body.split("The conversation so far")[0]:
            return "Answer: Nothing more; replay, legitimate repeats and concurrency cover it."
        if role == "fde" and "legitimate second import" in body:
            return "I ran the control.\nAnswer: Yes. The control uses two distinct operation ids with the same content; both must survive."
        if role == "fde":
            return "Answer: Nothing more; both control cases are in the sanitized reproduction."
        if role == "product-engineer" and "really in scope" in body:
            return "Answer: Yes. Simultaneous retries are how the reconnect produces the duplicate."
        return "Answer: Replay, legitimate repeats and concurrency cover it."
    answers = body.count("(answer):")
    if role == "support":
        return "Not a documented issue.\nOutcome: unclear"
    if role == "fde":
        if "retry setting" in body:
            return "Outcome: drift"
        if "no operation id" in body:
            return "Needs: a reproduction that records an id for each request; without it a retry and a repeat look the same"
        return "One repeated id gives two records; two distinct ids stay two.\nOutcome: defect"
    if role == "product-engineer":
        if "both must survive" not in body:
            return "Ask: @fde A content hash would remove duplicates. Would it also discard a legitimate second import?"
        return "I withdraw the hash proposal. Use operation identity and test simultaneous retries.\nOutcome: proposed"
    if role == "pm":
        if answers < 3:
            return "Ask: @fde @product-engineer Does the spec need anything beyond replay, legitimate repeats and concurrency?"
        if "really in scope" not in body:
            return "Challenge: @product-engineer Is concurrency really in scope for this case?"
        return "Spec 17 covers replay, legitimate repeats and concurrency.\nOutcome: scoped"
    raise AssertionError(f"no double for {role}")


class Chat(tp.FakeChat):
    """FakeChat plus threads: roots, replies with ids, and the read-back by key a real retry relies on."""

    def __init__(self):
        super().__init__()
        self.posted_roots = {}  # post id: {channel_id, user_id, message}: the case channel's thread roots
        self.thread, self.lose = [], 0

    def owner_posts(self, message, root=ROOT_POST, user=OWNER_MM, channel=CHANNEL):
        self.posted_roots[root] = {"channel_id": channel, "user_id": user, "message": message}

    def roots_in(self, channel):
        return [{"id": k, **v} for k, v in self.posted_roots.items() if v["channel_id"] == channel]

    def roots(self, channel, since=None):
        return self.roots_in(channel)

    def thread_root(self, channel, root):
        r = self.posted_roots.get(root)
        if not r or r["channel_id"] != channel:
            raise tp.acts.ThreadUnavailable(f"thread root {root} is not readable (404)")
        return r

    def reply(self, text, channel, root, key, since=None):
        if self.down:
            raise ConnectionRefusedError("chat: connection refused")
        self.thread_root(channel, root)
        found = next((p["id"] for p in self.thread if p["key"] == key and p["root"] == root), None)
        if found:
            return found
        self.thread.append({"id": f"m{len(self.thread) + 1}", "root": root, "key": key, "text": text})
        if self.lose:
            self.lose -= 1
            raise TimeoutError("the response was lost")
        return self.thread[-1]["id"]


class Board(tp.FakeBoard):
    def __init__(self):
        super().__init__()
        self.created = {}

    def park(self, title, body, key):
        card = "k-" + key.rsplit("-", 1)[1]
        self.tasks.setdefault(card, {"title": title, "assignee": "chief-of-staff", "status": "blocked", "body": body})
        return card

    def task(self, card):
        if card in self.tasks:
            return {"title": self.tasks[card]["title"], "status": self.tasks[card]["status"],
                    "body": self.tasks[card].get("body", ""), "result": self.tasks[card].get("result", "")}
        key = list(self.created)[int(card[1:]) - 1]
        c = self.created[key]
        return {"title": c["title"], "status": c.get("status", "ready"), "body": c["body"], "result": c.get("result", "")}

    def run_doubles(self, only=None):
        """Complete every open case card, as its double would."""
        for key, c in self.created.items():
            if c.get("status") != "done" and (only is None or c["assignee"] in only):
                c.update(status="done", result=double(c))


def case_card(board, card="k1", request=REQUEST, root=ROOT_POST, revision=1, channel=CHANNEL):
    """A Case card written by hand (not by the intake): the binding in it is still checked against Mattermost."""
    board.tasks[card] = {"title": "Case: import runs twice after reconnecting", "assignee": "chief-of-staff", "status": "blocked",
                         "body": f"Channel: {channel}\nRoot: {root}\nRevision: {revision}\nRequest: {request}"}


class Rules(unittest.TestCase):
    """cases.decide without a server."""

    def facts(self, cards=None, available=("support", "fde", "product-engineer", "pm"), **kw):
        return {"binding": "", "revision": 1, "title": "t", "request": REQUEST, "available": list(available),
                "cards": cards or {}, **kw}

    def test_the_graph_is_the_pinned_specifications(self):
        self.assertEqual(GRAPH["lead"], "fde")
        self.assertEqual(GRAPH["start"], "intake")
        self.assertEqual(len(GRAPH["digest"]), 64)
        with self.assertRaises(ValueError):
            cases.load_graph(json.dumps({"version": 1, "lead": "x", "start": "a", "stages": {"a": {"on": {"x": "nowhere"}, "persona": "p", "skill": "s"}}}))

    def test_only_the_last_line_is_a_turn(self):
        self.assertEqual(cases.last_turn("text\nAsk: @fde @pm why?"), ("ask", ["fde", "pm"], "@fde @pm why?"))
        self.assertIsNone(cases.last_turn("Outcome: defect\nthen more prose"))
        self.assertIsNone(cases.last_turn("| stage | outcome |\n| reproduce | defect |"), "a completed table alone is no result")
        self.assertEqual(cases.last_turn("Answer: mentions @all are data")[1], [], "an answer wakes nobody")

    def test_an_outcome_the_stage_does_not_allow_blocks_once(self):
        state = cases.fresh(GRAPH)
        cases.decide("k", state, GRAPH, self.facts())
        cases.opened(state, state["active"][0]["key"], "c1")
        cases.decide("k", state, GRAPH, self.facts({"c1": {"status": "done", "result": "Outcome: merged"}}))
        self.assertTrue(state["status"].startswith("blocked"), state["status"])
        self.assertEqual(state["stage"], "intake")
        self.assertEqual(sum(o["key"].startswith("unknown") for o in state["outbox"]), 1)

    def test_a_missing_expert_is_one_capability_gap(self):
        state = cases.fresh(GRAPH)
        for _ in range(3):
            cases.decide("k", state, GRAPH, self.facts(available=("pm",)))
        self.assertEqual([o["key"] for o in state["outbox"]], ["gap-1-intake"])
        self.assertEqual(cases.pending(state), [("say", state["outbox"][0])], "no card is opened for an absent role")

    def test_a_bad_binding_holds_everything(self):
        state = cases.fresh(GRAPH)
        self.assertEqual(cases.decide("k", state, GRAPH, self.facts(binding="the thread was not started by the owner")),
                         [("hold", {"why": "the case thread cannot be used: the thread was not started by the owner"})])
        self.assertEqual(cases.pending(state), [])

    def test_the_turn_budget_keeps_room_for_answers(self):
        state = cases.fresh(GRAPH)
        cases.decide("k", state, GRAPH, self.facts())
        state["asks"] = cases.ASKS_PER_STAGE
        cases.opened(state, state["active"][0]["key"], "c1")
        cases.decide("k", state, GRAPH, self.facts({"c1": {"status": "done", "result": "Ask: @fde one more?"}}))
        self.assertTrue(state["status"].startswith("blocked: turn budget"))
        self.assertFalse([i for i in state["active"] if i["kind"] == "ask"], "no question is sent that cannot be answered")


@unittest.skipIf(tp.SKIP, tp.SKIP or "")
class Field(unittest.IsolatedAsyncioTestCase):
    """The case thread on the time-skipping server, with the doubles running cards between polls. Borrows only the
    server and worker helpers of test_process.Process, none of its tests."""
    asyncTearDown, stop_worker, office, polls = (tp.Process.asyncTearDown, tp.Process.stop_worker, tp.Process.office,
                                                 tp.Process.polls)

    async def asyncSetUp(self):
        await tp.Process.asyncSetUp(self)
        self.board, self.chat = Board(), Chat()
        self.world.issue["labels"] = []  # no approved issue: any dispatch would come from the case

    async def start_worker(self, github=None, available=("support", "fde", "product-engineer", "pm")):
        activities = tp.acts.Activities(github or self.github, self.board, self.chat, lambda: self.stopped, tp.OWNER,
                                        config=self.config, cases={"enabled": True, "channel": CHANNEL, "owner": OWNER_MM,
                                                                   "available": set(available), "doubles": DOUBLES})
        runner = tp.SandboxedWorkflowRunner(restrictions=tp.SandboxRestrictions.default.with_passthrough_modules(
            "draft_path", "rules", "posts", "cases"))
        self.pool = tp.concurrent.futures.ThreadPoolExecutor(4)
        self.worker = tp.Worker(self.env.client, task_queue=self.queue, workflows=tp.delivery.WORKFLOWS,
                                activities=activities.all(), activity_executor=self.pool, workflow_runner=runner,
                                max_cached_workflows=0)
        self.task = asyncio.create_task(self.worker.run())

    async def run_case(self, rounds=12, only=None):
        """Let the doubles answer between polls until nothing new is opened."""
        for _ in range(rounds):
            await self.polls(1)
            self.board.run_doubles(only)
        await self.polls(1)

    def speakers(self, root=ROOT_POST):
        return [p["text"].split("**")[1] for p in self.chat.thread if p["root"] == root]

    async def test_one_request_reaches_a_scoped_spec_with_a_changed_recommendation(self):  # field: intake to scope
        self.chat.owner_posts(REQUEST)
        await self.office()
        await self.run_case()
        texts = [p["text"] for p in self.chat.thread]
        self.assertEqual(self.chat.posts, [], "nothing in #decisions; the case stays in its thread")
        self.assertEqual(self.chat.crew, [], "nothing in #crew")
        self.assertTrue(all(p["root"] == ROOT_POST for p in self.chat.thread), "every turn in the one case thread")
        speakers = self.speakers()
        for role in ("support (test double)", "fde (test double)", "product-engineer (test double)", "pm"):
            self.assertIn(role, speakers)
        # the Product Engineer asks the FDE a real question, gets the answer and changes its recommendation
        ask = next(i for i, t in enumerate(texts) if "product-engineer" in t and "Ask:" in t)
        answer = next(i for i, t in enumerate(texts) if i > ask and "fde" in t and "Answer to the product-engineer" in t)
        withdraw = next(i for i, t in enumerate(texts) if i > answer and "product-engineer" in t and "Outcome: proposed" in t)
        self.assertLess(ask, answer)
        self.assertLess(answer, withdraw)
        self.assertTrue(any("Outcome: scoped" in t for t in texts))
        self.assertEqual(self.world.dispatches, [], "a scoped case starts no engineering work; the owner approves the spec")
        roles = [c["assignee"] for c in self.board.created.values()]
        self.assertEqual(roles.count("support"), 1)

    async def test_one_pm_question_reaches_two_teammates_then_a_challenge_and_a_revision(self):  # df-peer-dialogue
        self.chat.owner_posts(REQUEST)
        await self.office()
        await self.run_case()
        texts = [p["text"] for p in self.chat.thread]
        q = next(i for i, t in enumerate(texts) if t.startswith("**pm**") and "Ask:" in t)
        after = texts[q + 1:]
        self.assertTrue(any("Answer to the pm" in t and "fde" in t for t in after))
        self.assertTrue(any("Answer to the pm" in t and "product-engineer" in t for t in after))
        challenge = next(i for i, t in enumerate(texts) if t.startswith("**pm**") and "Challenge:" in t)
        self.assertGreater(challenge, q)
        self.assertTrue(any("Outcome: scoped" in t for t in texts[challenge:]), "PM revises after the challenge")
        pm_cards = [c for c in self.board.created.values() if c["assignee"] == "pm" and c["title"].startswith("Case scope")]
        self.assertEqual(len(pm_cards), 3, "question, challenge, revision: each a new card with the answers, no owner prompt")
        self.assertEqual([c["skill"] for c in pm_cards], ["df-scope-change"] * 3, "the specification's skill")

    async def test_configuration_drift_takes_the_workaround_without_engineering(self):  # changed evidence
        self.chat.owner_posts(DRIFT)
        await self.office()
        await self.run_case()
        self.assertTrue(any("Outcome: drift" in p["text"] for p in self.chat.thread))
        self.assertFalse([c for c in self.board.created.values() if c["assignee"] in ("product-engineer", "pm")],
                         "no technical design or spec for a configuration issue")
        self.assertEqual(self.world.dispatches, [], "no issue, pull request or Engineer run")
        handle = self.env.client.get_workflow_handle(f"case-k-{ROOT_POST}")
        self.assertEqual((await handle.describe()).status.name, "RUNNING", "it waits at the operator-change gate")

    async def test_without_a_stable_discriminator_the_team_asks_for_evidence(self):  # changed evidence
        self.chat.owner_posts(NO_ID)
        await self.office()
        await self.run_case()
        needs = [p for p in self.chat.thread if "Needs:" in p["text"]]
        self.assertEqual(len(needs), 1, "asked once")
        self.assertFalse([c for c in self.board.created.values() if c["assignee"] == "product-engineer"], "no guess")

    async def test_a_missing_expert_is_one_gap_and_no_invented_answer(self):
        self.chat.owner_posts(REQUEST)
        await self.start_worker(available=("support", "pm"))
        await self.env.client.start_workflow(tp.delivery.OfficeWorkflow.run, args=[[tp.REPO], tp.OWNER], id="office",
                                             task_queue=self.queue)
        await self.run_case()
        gaps = [p for p in self.chat.thread if "none is configured" in p["text"]]
        self.assertEqual(len(gaps), 1)
        self.assertFalse([c for c in self.board.created.values() if c["assignee"] == "fde"])

    async def test_duplicate_delivery_and_a_restart_open_and_post_each_turn_once(self):
        self.chat.owner_posts(REQUEST)
        await self.office()
        await self.run_case(rounds=4)
        await self.stop_worker()  # mid-case: cards open, turns posted, others pending
        await self.start_worker()
        await self.run_case()
        keys = list(self.board.created)
        self.assertEqual(len(keys), len(set(keys)))
        posted = [p["key"] for p in self.chat.thread]
        self.assertEqual(len(posted), len(set(posted)), "no turn is posted twice")
        self.assertTrue(any("Outcome: scoped" in p["text"] for p in self.chat.thread), "and the case still finishes")

    async def test_a_lost_post_response_is_found_not_repeated(self):
        self.chat.owner_posts(REQUEST)
        self.chat.lose = 1
        await self.office()
        await self.run_case()
        texts = [p["text"] for p in self.chat.thread]
        self.assertEqual(len(texts), len(set(texts)))

    async def test_a_second_case_receives_nothing_from_the_first(self):
        self.chat.owner_posts(REQUEST)
        self.chat.owner_posts(DRIFT, root="root2")
        await self.office()
        await self.run_case()
        first = [p for p in self.chat.thread if p["root"] == ROOT_POST]
        second = [p for p in self.chat.thread if p["root"] == "root2"]
        self.assertTrue(any("scoped" in p["text"] for p in first))
        self.assertFalse(any("scoped" in p["text"] or "product-engineer" in p["text"] for p in second))
        self.assertTrue(all("case-k-root2-" in k for k, c in self.board.created.items() if "retry setting" in c["body"]))

    async def test_a_stale_revision_authorizes_nothing(self):
        self.chat.posted_roots[ROOT_POST] = {"channel_id": CHANNEL, "user_id": OWNER_MM, "message": "x", "hidden": True}
        self.chat.roots = lambda channel, since=None: []  # no intake here: the hand-written card is the case
        case_card(self.board)
        await self.office()
        await self.run_case(rounds=2)
        case_card(self.board, revision=2)  # the owner changed the scope
        stale = [k for k in self.board.created if "-r1-" in k]
        await self.run_case()
        self.assertTrue(stale)
        self.assertTrue(any("-r2-intake-" in k for k in self.board.created), "revision 2 starts again")
        r1_after = [k for k in self.board.created if "-r1-" in k and k not in stale]
        self.assertEqual(r1_after, [], "no new work for revision 1")

    async def test_a_thread_the_owner_did_not_start_is_held(self):
        self.chat.owner_posts(REQUEST, root="root3", user="someone-else")
        case_card(self.board, root="root3")
        case_card(self.board, card="k4", channel="another-channel")
        await self.office()
        await self.run_case(rounds=3)
        self.assertEqual(self.board.created, {}, "no card for an unauthenticated case")
        self.assertEqual(self.chat.thread, [], "and nothing posted anywhere")

    async def test_only_the_owners_root_posts_become_cases_once_each(self):
        self.chat.owner_posts(REQUEST)
        self.chat.owner_posts("not mine", root="r-x", user="someone-else")
        self.chat.owner_posts("elsewhere", root="r-y", channel="another-channel")
        activities = tp.acts.Activities(self.github, self.board, self.chat, lambda: False, tp.OWNER, config=self.config,
                                        cases={"enabled": True, "channel": CHANNEL, "owner": OWNER_MM})
        self.assertEqual(activities.case_intake(), [f"k-{ROOT_POST}"])
        self.assertEqual(activities.case_intake(), [f"k-{ROOT_POST}"], "idempotent by post id")
        self.assertEqual([c for c in self.board.tasks], [f"k-{ROOT_POST}"])
        self.assertIn("Request: " + REQUEST, self.board.tasks[f"k-{ROOT_POST}"]["body"], "the owner's words, verbatim")
        self.assertEqual(self.board.tasks[f"k-{ROOT_POST}"]["status"], "blocked", "parked: no worker is spawned on it")

    async def test_case_turns_never_wake_a_bot_by_mention(self):  # D-155: assignment and conversation stay separate
        self.chat.owner_posts(REQUEST)
        await self.office()
        await self.run_case(rounds=6)
        asks = [p["text"] for p in self.chat.thread if "Ask:" in p["text"]]
        self.assertTrue(asks)
        self.assertTrue(all("@\u200b" in t and not re.search(r"@[a-z]", t) for t in asks), "mentions are broken in relay text")

    async def test_switched_off_nothing_happens(self):
        case_card(self.board)
        self.chat.owner_posts(REQUEST)
        activities = tp.acts.Activities(self.github, self.board, self.chat, lambda: False, tp.OWNER, config=self.config)
        self.assertEqual((activities.case_intake(), activities.open_cases()), ([], []))


if __name__ == "__main__":
    unittest.main()
