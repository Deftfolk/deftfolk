"""D-145: a research question asked in chat gets an answer in #decisions; upstream candidates are a shortlist the owner
chooses from; Product never starts an assessment by itself; page extraction is the owner's choice.

The answer job's reads are faked at pm_facts.read / gh_list, so its own selection, waiting, formatting and bookkeeping
run. D-167: no scored project facts are added to an answer; judging a project is a persona's work."""
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CREW = ROOT / "crew"
sys.path.insert(0, str(CREW / "scripts/pm"))
sys.path.insert(0, str(CREW / "scripts/common"))
import pm_facts as pf  # noqa: E402
import answers as ra  # noqa: E402

spec = importlib.util.spec_from_file_location("deftfolk_configure", ROOT / "deploy/bin/deftfolk_configure.py")
configure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configure)

NOW = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)
T = NOW.timestamp()
HQ = "Org/hq"
QUESTION = "Which open-source agent-sandbox project is the best first upstream to contribute to?"
ANSWER = ("Brief passed. Start with: kubernetes-sigs/agent-sandbox, it fits your Kubernetes work.\n"
          "1. kubernetes-sigs/agent-sandbox: Kubernetes-native; CLA via the CNCF bot\n"
          "2. ai-openshell/openshell: you already run it; guide read\n"
          "Candidates: kubernetes-sigs/agent-sandbox, ai-openshell/openshell, not a repo, ../x\n"
          "Ping @channel now\n"
          "Your next step: choose one and tell the Chief of staff \"contribute to <owner/repo>\"")


def card(cid, title, assignee="pm", status="done", done_ago=600, result=""):
    return {"id": cid, "title": title, "assignee": assignee, "status": status, "completed_at": T - done_ago, "result": result}


RESEARCH = card("t_r1", f"Research: {QUESTION}", assignee="researcher", done_ago=900, result="# brief")
REVIEW = card("t_v1", f"Review research: {QUESTION}", done_ago=300, result=ANSWER)
PR = {"title": f"[draft] Research: {QUESTION}", "head": {"ref": "draft/researcher/123"}, "state": "open", "merged_at": None,
      "html_url": f"https://github.com/{HQ}/pull/112"}


class Board:
    """A fake `hermes kanban list|show --json` and pull request list; counts the GitHub reads."""

    def __init__(self, cards, prs=(PR,), shown=None, fail_board=False):
        self.cards, self.prs, self.shown, self.fail_board = cards, list(prs), shown or {}, fail_board

    def read(self, args, what, raw=False):
        if args[:4] == ["hermes", "kanban", "list", "--json"]:
            if self.fail_board:
                raise RuntimeError("board read failed: down")
            return self.cards
        if args[:4] == ["hermes", "kanban", "show", "--json"]:
            return {"parents": ["t_r1"], "latest_summary": "", **self.shown.get(args[4], {})}
        raise AssertionError(f"unexpected read {args}")

    def gh_list(self, path):
        assert path.startswith(f"repos/{HQ}/pulls?state=all"), path
        return self.prs


def run(board, home, repos=HQ):
    with mock.patch.dict(os.environ, {"HERMES_HOME": home, "DEFTFOLK_REPOS": repos}), \
            mock.patch.object(pf, "read", board.read), mock.patch.object(pf, "gh_list", board.gh_list), \
            redirect_stdout(io.StringIO()) as out:
        ra.main(now=NOW)
    return out.getvalue()


def seed(home, ids=()):
    Path(home, ra.STATE).write_text(json.dumps(list(ids)))


class AnswerJob(unittest.TestCase):
    def test_first_run_records_what_is_done_and_posts_nothing(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(run(Board([RESEARCH, REVIEW]), home), "")
            self.assertEqual(json.loads(Path(home, ra.STATE).read_text()), ["t_v1"])
            self.assertEqual(run(Board([RESEARCH, REVIEW]), home), "", "an old review is never news")

    def test_answer_has_the_reply_and_the_brief_link_once(self):
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            board = Board([RESEARCH, REVIEW])
            out = run(board, home)
            self.assertIn(f"**Research answered:** {QUESTION}", out)
            self.assertIn("Start with: kubernetes-sigs/agent-sandbox", out)
            self.assertIn(f"The brief: https://github.com/{HQ}/pull/112 (open)", out)
            self.assertIn("@\u200bchannel", out, "a mention in model text cannot ping the channel")
            self.assertNotIn("@channel", out)
            self.assertNotIn("outsider pull requests", out, "D-167: no scored facts")
            self.assertEqual(run(Board([RESEARCH, REVIEW]), home), "", "each answer is posted once")

    def test_waits_for_the_brief_pull_request_then_posts_without_it(self):
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            self.assertEqual(run(Board([RESEARCH, REVIEW], prs=[]), home), "", "the outbox opens it a few minutes later")
            self.assertEqual(json.loads(Path(home, ra.STATE).read_text()), [], "a waiting answer is not recorded")
            late = dict(REVIEW, completed_at=T - ra.PR_WAIT - 1)
            out = run(Board([RESEARCH, late], prs=[]), home)
            self.assertIn("The brief's draft pull request was not found; if proposing it failed, you are told separately.", out)

    def test_a_pull_request_for_another_brief_or_branch_is_not_the_link(self):
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            other = [dict(PR, title="[draft] Research: something else"), dict(PR, head={"ref": "feature/x"})]
            self.assertEqual(run(Board([RESEARCH, REVIEW], prs=other), home), "")

    def test_answer_left_in_the_summary_is_still_posted(self):  # live t_562c99f0: result empty, summary holds it
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            quiet = dict(REVIEW, result="")
            out = run(Board([RESEARCH, quiet], shown={"t_v1": {"latest_summary": "Brief reviewed: passes."}}), home)
            self.assertIn("Brief reviewed: passes.", out)

    def test_board_failure_posts_and_records_nothing(self):
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            self.assertEqual(run(Board([], fail_board=True), home), "")
            self.assertEqual(json.loads(Path(home, ra.STATE).read_text()), [])

    def test_only_finished_recent_review_cards_of_product(self):
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            cards = [RESEARCH, dict(REVIEW, status="running"), dict(REVIEW, id="t_v2", assignee="researcher"),
                     dict(REVIEW, id="t_v3", title=f"Research: {QUESTION}"), dict(REVIEW, id="t_v4", completed_at=T - ra.MAX_AGE - 1)]
            self.assertEqual(run(Board(cards), home), "")

    def test_no_connected_repository_reads_nothing(self):
        with tempfile.TemporaryDirectory() as home:
            board = Board([RESEARCH, REVIEW], fail_board=True)
            self.assertEqual(run(board, home, repos=""), "")
            self.assertFalse(Path(home, ra.STATE).exists())

    def test_long_answers_are_capped(self):
        text = ra.clean("\n".join(["x" * 200] * 50))
        self.assertLessEqual(len(text), ra.MAX_ANSWER + 4)
        self.assertNotIn("\x1b", ra.clean("a\x1b[31mred"))

    def test_the_script_never_writes(self):
        text = (CREW / "scripts/pm/answers.py").read_text()
        self.assertNotRegex(text, r"kanban\", \"(create|complete|comment|block|archive|specify)|-X\b|--method|\bPOST\b|\bPATCH\b")


class Wiring(unittest.TestCase):
    def setUp(self):
        self.pm = json.loads((CREW / "hermes/profiles.json").read_text())["profiles"]["pm"]
        self.skill = (CREW / "skills/pm/research/SKILL.md").read_text()
        self.deep = (CREW / "skills/researcher/deep-research/SKILL.md").read_text()
        self.chief = (CREW / "skills/chief-of-staff/conversation/SKILL.md").read_text()

    def test_the_chief_states_only_what_it_checked(self):
        # Live 2026-12-24: the Chief told the owner page reading was enabled when it was not, and guessed about a deploy.
        self.assertIn("Say only what you checked", self.chief)
        for phrase in ("never guess whether something was deployed", "I could not check X"):
            self.assertIn(phrase, self.chief)

    def test_answer_job_is_script_only_and_goes_to_decisions(self):
        job = next(j for j in self.pm["jobs"] if j["name"] == "answers")
        self.assertEqual((job["script"], job.get("no_agent"), job["deliver"], job["skills"]),
                         ("answers.py", True, "mattermost:decisions", []))

    def test_product_writes_the_answer_into_the_result(self):
        for need in ("`result` set to the **whole answer**", "`Candidates: <owner/repo>, <owner/repo>, …`", "#decisions",
                     "`Start with: <owner/repo>`", "contribute to <owner/repo>\"; the Open-source Maintainer then assesses it"):
            self.assertIn(need, self.skill)

    def test_product_never_starts_an_assessment_from_a_shortlist(self):  # live t_8cfbc712
        self.assertIn("**Never open a card, or ask the Open-source Maintainer, for a project on a shortlist**", self.skill)
        self.assertIn("nothing for a project on a shortlist", self.skill.split("## Check before you hand off")[1])
        self.assertIn("the owner then names one, which goes to the Open-source Maintainer as in step 4a", self.chief)

    def test_which_project_questions_are_shortlists_with_owner_context(self):
        self.assertIn("| `Research: upstream candidates for <topic>` | `pm` | `research` |", self.chief)
        for need in ("`hq/profile.md`", "`Shape: shortlist`", "never Build or Not now", "first three sections"):
            self.assertIn(need, self.skill)
        for need in ("Start with <owner/repo>", "## Candidates", "[read|snippet|unverified]", "Kubernetes SIGs",
                     "https://raw.githubusercontent.com/<owner>/<repo>/HEAD/<file>", "never Build, Not now or No"):
            self.assertIn(need, self.deep)

    def test_snippet_only_briefs_are_preliminary_and_sent_back_at_most_once(self):  # live t_562c99f0 passed one
        for need in ("**preliminary**", "more than half are `[snippet]` or `unverified`", "**Send it back at most once.**",
                     "`Research: <the same question> (second pass)`", "Never send back a second pass",
                     "`Preliminary: <why", "at most one second pass"):
            self.assertIn(need, self.skill)

    def test_a_second_pass_brief_lands_on_the_same_file(self):
        from draft_path import route
        first = route("researcher", f"Research: {QUESTION}", "# b\n## Sources\n- https://x.org")
        second = route("researcher", f"Research: {QUESTION} (second pass)", "# b\n## Sources\n- https://x.org")
        self.assertEqual(first.path, second.path)

    def test_owner_profile_is_a_template_only(self):
        text = (ROOT / "hq/profile.md").read_text()
        bullets = re.findall(r"(?m)^- (.*)$", text)
        self.assertEqual(len(bullets), 4)
        self.assertTrue(all(b.startswith("<") and b.endswith(">") for b in bullets), "placeholders only, no personal data")
        self.assertIn("Only you write this file", text)


class ResearchEffort(unittest.TestCase):  # D-145: deep research reasons harder than routing, owner-configurable
    def test_researcher_effort_comes_from_models_json(self):
        pack = json.loads((CREW / "hermes/profiles.json").read_text())
        self.assertEqual(pack["profiles"]["researcher"]["model"]["extra_body"], {"reasoning_effort": "{{research_reasoning_effort}}"})
        for name in ("chief-of-staff", "pm", "marketing"):
            self.assertEqual(pack["profiles"][name]["model"]["extra_body"], {"reasoning_effort": "low"}, name)
        example = json.loads((CREW / "models.example.json").read_text())
        filled = configure.fill(pack["profiles"]["researcher"], configure.model_settings(example))
        self.assertEqual(filled["model"]["extra_body"]["reasoning_effort"], "medium")

    def test_default_and_refusal(self):
        self.assertEqual(configure.model_settings({})["research_reasoning_effort"], "medium")
        self.assertEqual(configure.model_settings({"research_reasoning_effort": "High"})["research_reasoning_effort"], "high")
        with self.assertRaises(SystemExit):
            configure.model_settings({"research_reasoning_effort": "max"})


class PageExtraction(unittest.TestCase):
    WEB = {"toolsets": ["skills", "web", "search"]}

    def test_only_web_readers_get_a_setting(self):
        self.assertIsNone(configure.web_extract({"toolsets": ["skills", "kanban"]}, {"WEB_EXTRACT_BACKEND": "tavily"}, {}))

    def test_empty_means_none(self):
        self.assertEqual(configure.web_extract(self.WEB, {}, {}), ("", {}))

    def test_self_hosted_firecrawl_needs_no_key(self):
        env = {"WEB_EXTRACT_BACKEND": "firecrawl", "FIRECRAWL_API_URL": "http://host.containers.internal:3002"}
        self.assertEqual(configure.web_extract(self.WEB, env, {}), ("firecrawl", {"FIRECRAWL_API_URL": env["FIRECRAWL_API_URL"]}))

    def test_only_the_chosen_backends_key_is_forwarded(self):
        secrets = {"TAVILY_API_KEY": "k1", "EXA_API_KEY": "k2"}
        self.assertEqual(configure.web_extract(self.WEB, {"WEB_EXTRACT_BACKEND": "Tavily"}, secrets),
                         ("tavily", {"TAVILY_API_KEY": "k1"}))

    def test_refusals(self):
        for env, secrets in (({"WEB_EXTRACT_BACKEND": "searxng"}, {}),  # search-only: cannot read pages
                             ({"WEB_EXTRACT_BACKEND": "browser"}, {}),
                             ({"WEB_EXTRACT_BACKEND": "tavily", "FIRECRAWL_API_URL": "http://x:3002"}, {}),
                             ({"WEB_EXTRACT_BACKEND": "firecrawl", "FIRECRAWL_API_URL": "file:///etc/passwd"}, {}),
                             ({"WEB_EXTRACT_BACKEND": "exa"}, {"GH_TOKEN": "x"})):  # never forward other secrets
            with self.subTest(env=env), self.assertRaises(SystemExit):
                configure.web_extract(self.WEB, env, secrets)

    def test_pack_researcher_gets_it_and_is_still_low_trust(self):
        pack = json.loads((CREW / "hermes/profiles.json").read_text())
        holders = [n for n, p in pack["profiles"].items() if configure.web_extract(p, {}, {}) is not None]
        self.assertEqual(holders, ["researcher"])
        configure.check_low_trust(pack)
        self.assertNotIn("web.extract_backend", json.dumps(pack["profiles"]["researcher"].get("config", {})),
                         "the owner chooses it in config.env, not the crew pack")

    def test_documented_for_the_owner(self):
        example = (ROOT / "deploy/config.example.env").read_text()
        self.assertRegex(example, r"(?m)^WEB_EXTRACT_BACKEND=$")
        self.assertRegex(example, r"(?m)^FIRECRAWL_API_URL=$")
        guide = (ROOT / "docs/install.md").read_text()
        for need in ("**Page reading for the Researcher (optional, D-145).**", "FIRECRAWL_API_URL", "secrets/web.env",
                     "Run it outside the Deftfolk pod"):
            self.assertIn(need, guide)


class DraftBody(unittest.TestCase):
    """The outbox pull request says what the draft is, what asked for it, what it says, its limits and what merging
    does, built from the path, persona, title and content only; untrusted text cannot ping or inject Markdown."""

    def body(self, path, content, title="Research: Which sandbox?", persona="researcher"):
        text = (CREW / "actions/propose-draft.yml").read_text()
        script = re.search(r"python3 - <<'PY'\n(.*?)\n\s*PY\n", text, re.S).group(1)
        script = "\n".join(line[10:] for line in script.splitlines())
        with tempfile.TemporaryDirectory() as tmp:
            script = script.replace("/tmp/body.md", f"{tmp}/body.md")
            env = {"DRAFT_PATH": path, "PERSONA": persona, "DRAFT_TITLE": title, "DRAFT_CONTENT": content}
            with mock.patch.dict(os.environ, env):
                exec(compile(script, "propose-draft body", "exec"), {})
            return Path(tmp, "body.md").read_text()

    def test_copies_stay_in_sync(self):
        self.assertEqual((CREW / "actions/propose-draft.yml").read_text(), (ROOT / ".github/workflows/propose-draft.yml").read_text())
        self.assertNotIn("Edit it as you like; merging it approves it", (CREW / "actions/propose-draft.yml").read_text())

    def test_research_brief(self):
        brief = ("# Which sandbox\n## Recommendation\nStart with kubernetes-sigs/agent-sandbox, it fits.\n## Candidates\n"
                 "### kubernetes-sigs/agent-sandbox (https://github.com/kubernetes-sigs/agent-sandbox)\n- License: Apache [snippet]\n"
                 "### ai-openshell/openshell (https://github.com/ai-openshell/openshell)\n## Open questions\n"
                 "Page extraction was unavailable: every claim rests on search snippets.\n")
        body = self.body("hq/research/which-sandbox.md", brief)
        for need in ("**What this is:** A research brief", "`hq/research/which-sandbox.md`", "the researcher crew member",
                     "the work card \"Research: Which sandbox?\"", "Recommendation: Start with kubernetes-sigs/agent-sandbox, it fits.",
                     "Candidates: kubernetes-sigs/agent-sandbox, ai-openshell/openshell",
                     "Every claim rests on search-result snippets", "It starts no work"):
            self.assertIn(need, body)
        self.assertNotRegex(body, r"\b(D|F|AT)-\d+", "no internal shorthand")

    def test_untrusted_text_cannot_ping_or_inject(self):
        brief = "## Recommendation\n@channel [click](https://evil.example) `x` " + "y" * 500 + "\n"
        body = self.body("hq/research/x.md", brief, title="Research: @all <img src=x>")
        self.assertNotIn("@channel", body)
        self.assertNotIn("@all", body)
        self.assertNotIn("[click](", body)
        self.assertNotIn(" <img", body)
        self.assertIn("\\<img src=x\\>", body, "Markdown and HTML are escaped")
        self.assertLess(max(len(line) for line in body.splitlines()), 700)

    def test_practices_draft(self):  # D-149: the owner adopts a proposed AGENTS.md by copying it; merging writes only hq/
        draft = ("# AGENTS.md for acme/widgets (proposed)\n## Build and test\n- Test: `pytest -q` (source: .github/workflows/ci.yml)\n"
                 "## Questions for the owner\n- Which Python version?\n- How to run one test?\n## Sources read\n- .github/workflows/ci.yml\n")
        body = self.body("hq/practices/acme-widgets.md", draft, title="Practices: acme/widgets @all", persona="product")
        for need in ("A proposed AGENTS.md for another connected repository", "`hq/practices/acme-widgets.md`",
                     "It changes nothing in the repository it describes", "copy the file to AGENTS.md at that repository's root yourself",
                     "Open questions for you: 2"):
            self.assertIn(need, body)
        self.assertNotIn("@all", body)

    def test_every_kind_says_what_merging_does(self):
        for path, need in (("hq/goals.md", "replaces hq/goals.md"), ("hq/designs/a.md", "builds nothing"),
                           ("hq/marketing/positioning.md", "Nothing is published"), ("hq/product/a.md", "starts no work"),
                           ("hq/practices/a-b.md", "changes nothing in the repository it describes")):
            self.assertIn(need, self.body(path, "# x\n", title="Draft: x", persona="product"), path)


if __name__ == "__main__":
    unittest.main()
