"""D-145: a research question asked in chat gets an answer in #decisions; upstream candidates are a shortlist the owner
chooses from; Product never starts an assessment by itself; page extraction is the owner's choice.

The answer job's reads are faked at pm_facts.read / gh_list and upstream_facts.project, so its own selection, waiting,
formatting and bookkeeping run."""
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
import upstream_assess as ua  # noqa: E402
import upstream_facts as uf  # noqa: E402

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
          "Your next step: choose one and ask the Chief of staff \"should I contribute to <owner/repo>?\"")
FACTS = ["project license=Apache-2.0 archived=no pushed=2026-12-23 open_prs=40",
         "files contributing=CONTRIBUTING.md agents=none dco=none cla=none code_of_conduct=code-of-conduct.md pr_template=none",
         "outsiders window=90d sampled_prs=200 outsider_prs=133 merged=72 closed_unmerged=61 merge_rate=54% reviewed=90 "
         "median_first_review_h=13",
         "candidates read=60 ranked=33 not_landable=assigned:4",
         'issue=12 score=40 why=good_first+15,help_wanted+20,small+10,comments+3 created=2026-11-01 reactions=0 comments=3 '
         'size=small risk=none title="Add docs"',
         'issue=14 score=20 why=help_wanted+20 created=2026-11-02 reactions=0 comments=0 size=unknown risk=none title="X"']


def card(cid, title, assignee="pm", status="done", done_ago=600, result=""):
    return {"id": cid, "title": title, "assignee": assignee, "status": status, "completed_at": T - done_ago, "result": result}


RESEARCH = card("t_r1", f"Research: {QUESTION}", assignee="researcher", done_ago=900, result="# brief")
REVIEW = card("t_v1", f"Review research: {QUESTION}", done_ago=300, result=ANSWER)
PR = {"title": f"[draft] Research: {QUESTION}", "head": {"ref": "draft/researcher/123"}, "state": "open", "merged_at": None,
      "html_url": f"https://github.com/{HQ}/pull/112"}


class Board:
    """A fake `hermes kanban list|show --json` and pull request list; counts the GitHub reads."""

    def __init__(self, cards, prs=(PR,), shown=None, fail_board=False):
        self.cards, self.prs, self.shown, self.fail_board, self.project_calls = cards, list(prs), shown or {}, fail_board, []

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

    def project(self, repo, now):
        self.project_calls.append(repo)
        return FACTS


def run(board, home, repos=HQ):
    with mock.patch.dict(os.environ, {"HERMES_HOME": home, "DEFTFOLK_REPOS": repos}), \
            mock.patch.object(pf, "read", board.read), mock.patch.object(pf, "gh_list", board.gh_list), \
            mock.patch.object(uf, "project", board.project), redirect_stdout(io.StringIO()) as out:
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

    def test_answer_has_the_reply_the_brief_link_and_github_facts_once(self):
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            board = Board([RESEARCH, REVIEW])
            out = run(board, home)
            self.assertIn(f"**Research answered:** {QUESTION}", out)
            self.assertIn("Start with: kubernetes-sigs/agent-sandbox", out)
            self.assertIn(f"The brief: https://github.com/{HQ}/pull/112 (open)", out)
            self.assertIn("@\u200bchannel", out, "a mention in model text cannot ping the channel")
            self.assertNotIn("@channel", out)
            self.assertEqual(board.project_calls, ["kubernetes-sigs/agent-sandbox", "ai-openshell/openshell"],
                             "only exact owner/repo names from the Candidates line are read")
            self.assertIn("- kubernetes-sigs/agent-sandbox: license Apache-2.0, last push 2026-12-23; contributing guide "
                          "CONTRIBUTING.md; no DCO or CLA file; outsider pull requests in 90 days: 72 merged of 133 decided "
                          "(54%), median first maintainer review 13 h; landable open issues 33 (of the top 2, 1 labelled "
                          "good first issue)", out)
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

    def test_github_facts_failure_is_named_not_hidden(self):
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            board = Board([RESEARCH, REVIEW])
            board.project = lambda repo, now: (_ for _ in ()).throw(RuntimeError("GitHub GraphQL read failed: timeout"))
            out = run(board, home)
            self.assertIn("- kubernetes-sigs/agent-sandbox: GitHub facts unavailable (GitHub GraphQL read failed: timeout)", out)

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

    def test_candidates_are_exact_names_at_most_five(self):
        self.assertEqual(ra.candidates("Candidates: a/b, `c/d`, https://github.com/e/f, a/b, x, ../y, g/h.git"),
                         ["a/b", "c/d", "e/f"])
        self.assertEqual(len(ra.candidates("Candidates: " + ", ".join(f"o/r{i}" for i in range(9)))), ra.MAX_CANDIDATES)
        self.assertEqual(ra.candidates("no line here"), [])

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

    def test_answers_name_a_renamed_project_and_never_print_n_a_hours(self):
        lines = ["project renamed_to=neworg/new license=Apache-2.0 archived=no pushed=2026-12-24 open_prs=3",
                 "files contributing=CONTRIBUTING.md agents=none dco=DCO cla=none code_of_conduct=none pr_template=none",
                 "outsiders window=90d sampled_prs=0 outsider_prs=0 merged=0 closed_unmerged=0 merge_rate=n/a reviewed=0 median_first_review_h=n/a",
                 "candidates read=0 ranked=0 not_landable=none"]
        with mock.patch.object(ra.uf, "project", return_value=lines):
            line = ra.facts_line("old/name", NOW)
        self.assertIn("(now neworg/new; GitHub redirects the old name)", line)
        self.assertIn("DCO file DCO", line)
        self.assertNotIn("n/a h", line)

    def test_answer_job_is_script_only_and_goes_to_decisions(self):
        job = next(j for j in self.pm["jobs"] if j["name"] == "answers")
        self.assertEqual((job["script"], job.get("no_agent"), job["deliver"], job["skills"]),
                         ("answers.py", True, "mattermost:decisions", []))

    def test_product_writes_the_answer_into_the_result(self):
        for need in ("`result` set to the **whole answer**", "`Candidates: <owner/repo>, <owner/repo>, …`", "#decisions",
                     "`Start with: <owner/repo>`", "should I contribute to <owner/repo>?"):
            self.assertIn(need, self.skill)

    def test_product_never_starts_an_assessment_from_a_shortlist(self):  # live t_8cfbc712
        self.assertIn("**Never open an `Upstream:`, `Scout:` or `Spec:` card, or any other card, for a project on a shortlist**",
                      self.skill)
        self.assertIn("never an `Upstream:` card", self.skill.split("## Check before you hand off")[1])
        self.assertIn("only that opens an `Upstream:` card; nobody picks for them", self.chief)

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


class FakeCli:
    """`hermes kanban` as the hand-over sees it: list, show, create (idempotent by key), comment, unblock, archive."""

    def __init__(self, cards, fail_board=False):
        self.cards = {c["id"]: {"comments": [], **c} for c in cards}
        self.keys, self.writes, self.fail_board, self.n = {}, [], fail_board, 0

    def read(self, args, what, raw=False):
        verb = args[2]
        if verb == "list":
            if self.fail_board:
                raise RuntimeError("board read failed: down")
            return [{k: v for k, v in c.items() if k != "comments"} for c in self.cards.values() if c["status"] != "archived"]
        if verb == "show":
            c = self.cards[args[4]]
            return {"task": {k: v for k, v in c.items() if k != "comments"}, "comments": c["comments"]}
        self.writes.append(tuple(args[2:]))
        if verb == "create":
            key = args[args.index("--idempotency-key") + 1]
            if key not in self.keys:
                self.n += 1
                cid = f"t_new{self.n}"
                self.cards[cid] = {"id": cid, "title": args[3], "assignee": args[args.index("--assignee") + 1],
                                   "skills": [args[args.index("--skill") + 1]], "status": "blocked", "comments": []}
                self.keys[key] = cid
            out = json.dumps(self.cards[self.keys[key]] | {"comments": None})
        elif verb == "comment":
            self.cards[args[-2]]["comments"].append({"body": args[-1]})
            out = "Comment added"
        elif verb == "unblock":
            self.cards[args[3]]["status"] = "ready"
            out = "Unblocked"
        elif verb == "archive":
            self.cards[args[3]]["status"] = "archived"
            out = "Archived"
        else:
            raise AssertionError(args)
        return mock.Mock(returncode=0, stdout=out, stderr="")


UP_CARD = {"id": "t_tri", "title": "Upstream: kubernetes-sigs/agent-sandbox", "assignee": "pm", "status": "triage",
           "body": "Owner's words: \"should I contribute to kubernetes-sigs/agent-sandbox?\""}


def hand(cli, home, project=lambda repo, now: FACTS, scout=None):
    with mock.patch.dict(os.environ, {"HERMES_HOME": home}), mock.patch.object(pf, "read", cli.read), \
            mock.patch.object(uf, "project", project), mock.patch.object(uf, "scout", scout or (lambda now: print("SCOUT 1 watched hq=Org/hq"))), \
            redirect_stdout(io.StringIO()) as out:
        ua.main(now=NOW)
    return out.getvalue()


class HandOver(unittest.TestCase):  # D-145: triage cards cannot be completed, so the job hands them over with facts
    def test_triage_card_becomes_a_ready_card_with_one_facts_comment(self):
        with tempfile.TemporaryDirectory() as home:
            cli = FakeCli([UP_CARD])
            self.assertEqual(hand(cli, home), "")
            new = cli.cards["t_new1"]
            self.assertEqual((new["title"], new["assignee"], new["skills"], new["status"]),
                             (UP_CARD["title"], "pm", ["assess-upstream"], "ready"), "same title: the outbox path comes from it")
            self.assertEqual(len(new["comments"]), 1)
            self.assertTrue(new["comments"][0]["body"].startswith(ua.FACTS_MARK))
            self.assertIn("UPSTREAM kubernetes-sigs/agent-sandbox card=t_tri profile=hq/upstreams/kubernetes-sigs-agent-sandbox.md",
                          new["comments"][0]["body"])
            self.assertIn(FACTS[0], new["comments"][0]["body"])
            self.assertEqual(cli.cards["t_tri"]["status"], "archived")
            self.assertIn("--initial-status", cli.writes[0])
            self.assertEqual([w[0] for w in cli.writes], ["create", "comment", "unblock", "comment", "archive"])
            self.assertEqual(hand(cli, home), "")
            self.assertEqual(len(cli.writes), 5, "nothing left to do on the next run")

    def test_a_run_cut_short_is_finished_without_a_second_comment(self):
        with tempfile.TemporaryDirectory() as home:
            cli = FakeCli([UP_CARD])
            real = cli.read

            def stop_at_unblock(args, what, raw=False):
                if args[2] == "unblock":
                    raise RuntimeError("board write failed (unblock): locked")
                return real(args, what, raw)
            cli.read = stop_at_unblock
            self.assertIn("the board refused the hand-over", hand(cli, home))
            self.assertEqual((cli.cards["t_new1"]["status"], cli.cards["t_tri"]["status"]), ("blocked", "triage"))
            cli.read = real
            self.assertEqual(hand(cli, home), "")
            self.assertEqual(len(cli.cards["t_new1"]["comments"]), 1, "never double-comment")
            self.assertEqual((cli.cards["t_new1"]["status"], cli.cards["t_tri"]["status"]), ("ready", "archived"))
            self.assertEqual(cli.n, 1, "the idempotency key finds the card made before")

    def test_a_card_already_moved_is_not_commented_or_unblocked_again(self):
        with tempfile.TemporaryDirectory() as home:
            cli = FakeCli([UP_CARD])
            cli.keys["handover-t_tri"] = "t_w"
            cli.cards["t_w"] = {"id": "t_w", "title": UP_CARD["title"], "assignee": "pm", "status": "running", "comments": []}
            hand(cli, home)
            self.assertEqual([w[0] for w in cli.writes], ["create", "comment", "archive"])
            self.assertEqual(cli.cards["t_w"]["comments"], [])

    def test_a_failed_read_keeps_triage_and_is_told_once(self):
        with tempfile.TemporaryDirectory() as home:
            cli = FakeCli([UP_CARD])
            down = lambda repo, now: (_ for _ in ()).throw(RuntimeError("GitHub GraphQL read failed: timeout"))
            out = hand(cli, home, project=down)
            self.assertIn("Card t_tri \"Upstream: kubernetes-sigs/agent-sandbox\" waits in triage: GitHub cannot be read", out)
            self.assertEqual(cli.writes, [], "never a card without its facts")
            self.assertEqual(hand(cli, home, project=down), "", "told once")
            self.assertEqual(hand(cli, home), "")
            self.assertEqual(cli.cards["t_tri"]["status"], "archived")

    def test_invalid_title_and_board_failure(self):
        with tempfile.TemporaryDirectory() as home:
            cli = FakeCli([dict(UP_CARD, title="Upstream: the sandbox one")])
            self.assertIn("Ask again with the project as owner/repo", hand(cli, home))
            self.assertEqual(cli.writes, [])
        with tempfile.TemporaryDirectory() as home:
            self.assertIn("the board cannot be read", hand(FakeCli([], fail_board=True), home))

    def test_scout_card_goes_to_scout_issues_with_its_facts(self):
        with tempfile.TemporaryDirectory() as home:
            cli = FakeCli([dict(UP_CARD, id="t_sc", title="Scout: upstream issues")])
            hand(cli, home)
            new = cli.cards["t_new1"]
            self.assertEqual(new["skills"], ["scout-issues"])
            self.assertIn("SCOUT card=t_sc\nSCOUT 1 watched hq=Org/hq", new["comments"][0]["body"])
        with tempfile.TemporaryDirectory() as home:
            cli = FakeCli([dict(UP_CARD, id="t_sc", title="Scout: upstream issues")])
            out = hand(cli, home, scout=lambda now: print("SCOUT unavailable: DEFTFOLK_REPOS is not set"))
            self.assertIn("waits in triage", out)
            self.assertEqual(cli.writes, [])

    def test_only_these_board_verbs_and_no_model(self):
        text = (CREW / "scripts/pm/upstream_assess.py").read_text()
        self.assertEqual(set(re.findall(r'cli\(\["([a-z]+)"', text)), {"create", "comment", "unblock", "archive"})
        self.assertNotIn('"specify"', text, "specify asks a model to rewrite the title, which names the outbox file")

    def test_product_never_creates_an_upstream_card_itself(self):  # live t_8cfbc712, PRs #109 and #113
        for skill in (CREW / "skills/pm").glob("*/SKILL.md"):
            text = skill.read_text()
            self.assertNotRegex(text, r"kanban_create`?[^.\n]*title `Upstream:", skill.parent.name)
        assess = (CREW / "skills/pm/assess-upstream/SKILL.md").read_text()
        self.assertIn("Never create another card to carry a profile", assess)
        self.assertNotIn("`task_id` set to the block's `card=` id", assess, "the worker completes its own card")
        scout = (CREW / "skills/pm/scout-issues/SKILL.md").read_text()
        self.assertIn("Finish your card with `kanban_complete`", scout)


class ProfileAndScoutAnswers(unittest.TestCase):
    def test_finished_profile_and_scout_cards_are_posted_once(self):
        prof = card("t_p", "Upstream: up/proj", done_ago=300,
                    result="# Contribution profile: up/proj\n\nRecommendation: contribute\nWelcoming.\n")
        scout = card("t_s", "Scout: upstream issues", done_ago=300, result="**Upstream issues this week**\n- up/proj#3")
        pr = dict(PR, title="[draft] Upstream: up/proj", head={"ref": "draft/product/9"}, html_url=f"https://github.com/{HQ}/pull/9")
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            out = run(Board([prof, scout], prs=[pr]), home)
            self.assertIn("**Contribution profile for up/proj:** contribute. Welcoming.", out)
            self.assertIn(f"The profile: https://github.com/{HQ}/pull/9 (open).", out)
            self.assertIn("add the project's section to hq/upstreams.md", out)
            self.assertIn("**Upstream issues you asked for:**", out)
            self.assertIn("up/proj#3", out)
            self.assertEqual(run(Board([prof, scout], prs=[pr]), home), "")

    def test_profile_waits_for_its_pull_request_and_blocked_is_told(self):
        prof = card("t_p", "Upstream: up/proj", done_ago=300, result="Recommendation: no\nThey forbid AI.")
        with tempfile.TemporaryDirectory() as home:
            seed(home)
            self.assertEqual(run(Board([prof], prs=[]), home), "")
            blocked = dict(prof, result="Blocked: the facts are missing")
            self.assertIn("not written. Blocked: the facts are missing", run(Board([blocked], prs=[]), home))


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

    def test_upstream_profile(self):
        profile = ("# Contribution profile: up/proj\n\nRecommendation: contribute\nWelcoming and active.\n\n## Project facts\n"
                   "License: Apache-2.0.\n\n## AI-usage policy\nAllowed with conditions.\n\n## Sign-off\nDCO on every commit.\n")
        body = self.body("hq/upstreams/up-proj.md", profile, title="Upstream: up/proj", persona="product")
        for need in ("A contribution profile for a public project", "Recommendation: contribute - Welcoming and active.",
                     "Project facts: License: Apache-2.0.", "AI-usage policy: Allowed with conditions.", "Sign-off: DCO on every commit.",
                     "add its section to hq/upstreams.md", "Nothing is written to the upstream project"):
            self.assertIn(need, body)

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
