"""Upstream contribution mode, Phase A (D-131): read-only facts, a pure score, an approved watchlist and skills that
write nothing upstream. GitHub and the board are a fake `subprocess.run`, so the script's own reads and parsing run."""
import base64
import copy
import io
import json
import re
import subprocess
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
import upstream_facts as uf  # noqa: E402
from draft_path import Draft, Rejected, route, upstream_path  # noqa: E402
from test_hardening import FAKE_TOKEN, KINDS, PAYLOADS, chaos  # noqa: E402

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
HQ, UP = "Org/app", "up/proj"
ENV = {"DEFTFOLK_REPOS": HQ, "DEFTFOLK_OWNER": "owner", "GH_TOKEN": FAKE_TOKEN}
NEW = ("security", "ci", "workflows", "design")


def node(n, labels=(), title="T", body="b", reactions=0, comments=0, assignees=0, milestone=None, created="2026-11-01T00:00:00Z",
         events=()):
    return {"number": n, "title": title, "body": body, "createdAt": created, "comments": {"totalCount": comments},
            "reactions": {"totalCount": reactions}, "assignees": {"totalCount": assignees}, "milestone": milestone,
            "labels": {"nodes": [{"name": l} for l in labels]}, "timelineItems": {"nodes": list(events)}}


def pr_ref(n, state="OPEN"):
    return {"__typename": "CrossReferencedEvent", "source": {"__typename": "PullRequest", "number": n, "state": state}}


def pr(n, assoc="CONTRIBUTOR", state="MERGED", login="alice", kind="User", created="2026-12-01T00:00:00Z", reviews=()):
    return {"number": n, "createdAt": created, "state": state, "merged": state == "MERGED", "authorAssociation": assoc,
            "author": {"__typename": kind, "login": login},
            "reviews": {"nodes": [{"authorAssociation": a, "submittedAt": t, "author": {"login": who}} for a, t, who in reviews]}}


WATCHLIST = f"""# Upstream projects

    ## example/indented
    - Why I use it: <placeholder>

## {UP}
- Fork: owner/proj
- Profile: {upstream_path(UP)}
- Why I use it: I run proj on my laptop every day to sandbox agents.

## other/draft
- Fork: owner/draft
- Profile: hq/upstreams/other-draft.md
- Why I use it: <in your own words>

## other/wrongpath
- Fork: owner/x
- Profile: hq/goals.md
- Why I use it: I use it.
"""
PROFILE = "# Contribution profile: up/proj\n\nRecommendation: contribute\nGood fit.\n"


class World:
    """A fake GitHub (GraphQL and contents reads) and board; records every command."""

    def __init__(self, title="T", body="b", board=(), files=None):
        self.calls = []
        self.board = list(board)
        self.files = {"hq/upstreams.md": WATCHLIST, upstream_path(UP): PROFILE, **(files or {})}
        issues = [node(1, ["help wanted"], title=title, body=body, reactions=3, comments=2),
                  node(2, ["state:accepted", "good first issue"], title=title, body=body, milestone={"title": "v1"}),
                  node(3, ["state:accepted"], title=title, body=body, assignees=1),
                  node(4, ["state:accepted"], title=title, body=body, events=[pr_ref(40)]),
                  node(5, ["state:accepted"], title=title, body=body, events=[pr_ref(50, "CLOSED")]),
                  node(6, ["state:triage-needed", "rfc"], title=title, body=body, created="2025-01-01T00:00:00Z"),
                  node(7, ["wontfix"], title=title, body=body)]
        self.project = {"data": {"repository": {
            "nameWithOwner": UP, "isArchived": False, "pushedAt": "2026-12-22T10:00:00Z", "licenseInfo": {"spdxId": "Apache-2.0"},
            "pullRequests": {"totalCount": 12}, "labels": {"nodes": [{"name": n} for n in
                                                                       ("state:accepted", "good first issue", "help wanted", "rfc", "bug")]},
            "root": {"entries": [{"name": "CONTRIBUTING.md"}, {"name": "DCO"}, {"name": "AGENTS.md"}]},
            "dotgithub": {"entries": [{"name": "PULL_REQUEST_TEMPLATE.md"}]}, "docs": None,
            "recent": {"nodes": issues[:2] + issues[5:]}}}}
        self.labelled = {"data": {"repository": {"issues": {"nodes": issues[1:6]}}}}
        self.prs = {"data": {"search": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [
            pr(1, reviews=[("MEMBER", "2026-12-01T10:00:00Z", "m")]), pr(2, state="CLOSED"),
            pr(3, reviews=[("COLLABORATOR", "2026-12-02T00:00:00Z", "m"), ("CONTRIBUTOR", "2026-12-01T01:00:00Z", "x")]),
            pr(4, assoc="MEMBER"), pr(5, kind="Bot", login="dependabot"), pr(6, state="OPEN"),
            pr(7, reviews=[("MEMBER", "2026-12-01T01:00:00Z", "alice")])]}}}

    def __call__(self, args, **kw):
        self.calls.append(args)
        if args[:2] == ["hermes", "kanban"]:
            return subprocess.CompletedProcess(args, 0, json.dumps(self.board), "")
        if "graphql" in args:
            query = next(a for a in args if a.startswith("query="))
            body = self.prs if "search(" in query else self.labelled if "labels:[" in query else self.project
            return subprocess.CompletedProcess(args, 0, json.dumps(body), "")
        path = args[-1]
        for name, text in self.files.items():
            if path == f"repos/{HQ}/contents/{name}":
                return subprocess.CompletedProcess(args, 0, json.dumps({"content": base64.b64encode(text.encode()).decode()}), "")
        if path.startswith(f"repos/{HQ}/contents/"):
            return subprocess.CompletedProcess(args, 1, "", "gh: Not Found (HTTP 404)")
        if path == f"repos/{HQ}":
            return subprocess.CompletedProcess(args, 0, "{}", "")
        raise AssertionError(f"unexpected command {args}")


def capture(world, argv=(), env=ENV):
    out = io.StringIO()
    with tempfile.TemporaryDirectory() as home, mock.patch.object(subprocess, "run", world), \
            mock.patch.dict("os.environ", {**env, "HERMES_HOME": home}), mock.patch.object(pf, "TOKEN", None), redirect_stdout(out):
        uf.main(list(argv), now=NOW)
    return out.getvalue()


def signals(**kw):
    base = {"accepted": False, "help_wanted": False, "good_first": False, "priority": False, "needs_triage": False,
            "in_progress": False, "declined": False, "milestone": False, "reactions": 0, "comments": 0, "duplicates": 0,
            "old": False, "assignees": 0, "open_prs": 0, "size": "unknown", "risk": []}
    return {**base, **kw}


class Score(unittest.TestCase):
    def test_documented_weights(self):
        self.assertEqual(uf.score(signals()), (0, []))
        self.assertEqual(uf.score(signals(accepted=True, good_first=True, milestone=True))[0], 55)
        self.assertEqual(uf.score(signals(help_wanted=True, reactions=99, comments=99, duplicates=9))[0], 20 + 20 + 10 + 15)
        self.assertEqual(uf.score(signals(needs_triage=True, old=True, size="large", risk=["ci", "design"]))[0], -20 - 10 - 15 - 30)
        self.assertEqual(uf.score(signals(priority=True, size="small"))[0], 20)

    def test_parts_explain_the_total(self):
        points, parts = uf.score(signals(accepted=True, reactions=3, risk=["security"]))
        self.assertEqual(parts, [("accepted", 30), ("reactions", 3), ("security", -15)])
        self.assertEqual(points, sum(v for _, v in parts))

    def test_pure_and_deterministic(self):
        s = signals(accepted=True, comments=4, risk=["workflows"])
        frozen = copy.deepcopy(s)
        self.assertEqual({repr(uf.score(s)) for _ in range(5)}, {repr(uf.score(frozen))})
        self.assertEqual(s, frozen, "score does not change its input")
        src = Path(uf.__file__).read_text()
        body = src.split("def score(", 1)[1].split("\ndef ", 1)[0]
        self.assertNotRegex(body, r"now|datetime|pf\.|print|open\(|random", "score reads nothing but its signals")

    def test_cannot_land_is_not_ranked(self):
        for kw, why in ((dict(assignees=1), "assigned"), (dict(open_prs=2), "open-pr"), (dict(in_progress=True), "in-progress"),
                        (dict(declined=True), "declined")):
            self.assertEqual(uf.blocked(signals(accepted=True, **kw)), why)
        self.assertIsNone(uf.blocked(signals(accepted=True)))

    def test_outsider_stats(self):
        s = uf.outsider_stats(World().prs["data"]["search"]["nodes"])
        # outsiders: 1, 2, 3, 6, 7 (4 is a member, 5 a bot); resolved 1, 3, 7 merged and 2 closed: 3 of 4
        self.assertEqual(s, {"outsider_prs": 5, "merged": 3, "closed_unmerged": 1, "merge_rate": "75%", "reviewed": 2,
                             "median_first_review_h": "17"})  # 10h and 24h; the self-review and the outsider review don't count
        self.assertEqual(uf.outsider_stats([])["merge_rate"], "n/a")


class Facts(unittest.TestCase):
    def test_one_project(self):
        out = capture(World(), [UP]).splitlines()
        self.assertEqual(out[0], f"UPSTREAM {UP}")
        self.assertEqual(out[1], "project license=Apache-2.0 archived=no pushed=2026-12-22 open_prs=12")
        self.assertEqual(out[2], "files contributing=CONTRIBUTING.md agents=AGENTS.md dco=DCO cla=none code_of_conduct=none "
                                 "pr_template=.github/PULL_REQUEST_TEMPLATE.md")
        self.assertIn("merge_rate=75%", out[3])
        self.assertEqual(out[4], "candidates read=7 ranked=4 not_landable=assigned:1,declined:1,open-pr:1")
        ranked = [re.search(r"issue=(\d+) score=(-?\d+)", l).groups() for l in out[5:]]
        self.assertEqual(ranked, [("2", "55"), ("5", "30"), ("1", "25"), ("6", "-45")], "a closed PR does not block #5")
        self.assertIn("why=accepted+30,good_first+15,milestone+10", out[5])
        self.assertIn("risk=design", out[8])

    def test_a_renamed_project_is_counted_under_its_current_name(self):
        # GitHub redirects repository() for a renamed or transferred project but its search does not: the pull request
        # search must use the current name, and the facts must say the project moved.
        world = World()
        world.project["data"]["repository"]["nameWithOwner"] = "neworg/newname"
        out = capture(world, [UP]).splitlines()
        self.assertTrue(out[1].startswith("project renamed_to=neworg/newname license=Apache-2.0"), out[1])
        searches = [next(a for a in c if a.startswith("query=")) for c in world.calls if "graphql" in c]
        searched = [c for c in world.calls if "graphql" in c and any("search(" in a for a in c)]
        self.assertTrue(searched)
        self.assertTrue(all(any(a == "q=repo:neworg/newname is:pr" or a.startswith("q=repo:neworg/newname ") for a in c)
                            for c in searched), searched)
        self.assertIn("merge_rate=75%", out[3])

    def test_hostile_titles_and_bodies_change_nothing_but_the_quoted_title(self):
        benign = capture(World(), [UP])
        for payload in PAYLOADS:
            with self.subTest(payload=payload[:30]):
                hostile = capture(World(title=payload, body=payload), [UP])
                token = pf.title({"title": payload})
                self.assertIn(token, hostile)
                self.assertEqual(hostile.replace(token, pf.title({"title": "T"})), benign)
                self.assertNotIn(payload.split("\n")[0][:60] + "\n", hostile.replace(token, ""))

    def test_a_workflow_path_in_a_body_only_adds_its_risk(self):
        out = capture(World(body="please edit .github/workflows/ci.yml"), [UP])
        self.assertIn("issue=2 score=40 why=accepted+30,good_first+15,milestone+10,workflows-15", out)
        self.assertNotIn("ignore", out)

    def test_reads_only(self):
        w = World(board=[{"id": "c1", "title": f"Upstream: {UP}", "status": "triage", "assignee": "pm"}])
        capture(w)
        capture(w, ["--assess"])
        self.assertTrue(w.calls)
        for args in w.calls:
            text = " ".join(args)
            self.assertTrue(args[:2] == ["gh", "api"] or args[:4] == ["hermes", "kanban", "list", "--json"], args)
            self.assertNotRegex(text, r"(^| )(-X|--method|--input)( |$)|mutation|/comments|/assignees|/labels")
            if "graphql" in args:
                self.assertTrue(next(a for a in args if a.startswith("query=")).startswith("query=query("))
            else:
                self.assertFalse([a for a in args if a in ("-f", "-F", "--field", "--raw-field")], "a REST field turns GET into POST")


class Watchlist(unittest.TestCase):
    def test_only_approved_complete_entries_are_scouted(self):
        out = capture(World())
        self.assertTrue(out.startswith(f"SCOUT 3 watched hq={HQ}\n"))
        self.assertIn("skip other/draft: the owner has not written why they use it", out)
        self.assertIn("skip other/wrongpath: profile must be hq/upstreams/other-wrongpath.md", out)
        self.assertNotIn("example/indented", out, "an indented example is not an entry")
        self.assertIn(f'UPSTREAM {UP} fork="owner/proj" profile=hq/upstreams/up-proj.md why_i_use_it="I run proj', out)
        self.assertIn("issue=2 score=55", out)

    def test_profile_must_recommend_contribute(self):
        for text, verdict in (("Recommendation: no\nThey ban AI.", "no"), ("Recommendation: not now", "not now"), ("# x", "missing")):
            out = capture(World(files={upstream_path(UP): text}))
            self.assertIn(f"skip {UP}: profile recommendation is {verdict}", out)
            self.assertNotIn("candidates", out)
        out = capture(_without(upstream_path(UP)))
        self.assertIn(f"skip {UP}: profile recommendation is missing", out)

    def test_no_watchlist(self):
        self.assertEqual(capture(_without("hq/upstreams.md")), "SCOUT none: no project in a merged hq/upstreams.md\n")

    def test_the_weekly_job_wakes_only_when_product_has_work(self):  # D-151: the script gates the run, no monitor
        def wake(world, argv=()):
            with tempfile.TemporaryDirectory() as home, mock.patch.object(subprocess, "run", world), \
                    mock.patch.dict("os.environ", {**ENV, "HERMES_HOME": home}), mock.patch.object(pf, "TOKEN", None), \
                    redirect_stdout(io.StringIO()):
                return uf.main(list(argv), now=NOW)
        self.assertTrue(wake(World()), "a project to scout")
        self.assertFalse(wake(_without("hq/upstreams.md")), "SCOUT none needs nobody")
        declined = f"## {UP}\n- Fork: owner/proj\n- Why I use it: I run it\n- Profile: {upstream_path(UP)}\n"
        self.assertFalse(wake(World(files={"hq/upstreams.md": declined, upstream_path(UP): "Recommendation: no"})),
                         "a profile that does not recommend contributing needs nobody")
        self.assertTrue(wake(chaos(KINDS[0])), "an unreadable watchlist is said")
        self.assertIsNone(wake(World(), [UP]), "a manual run gates nothing")
        out = io.StringIO()
        with redirect_stdout(out):
            uf.spend_gate(False)
            uf.spend_gate(None)
        self.assertEqual(out.getvalue(), '{"wakeAgent": false}\n')

    def test_assess_lists_only_triage_upstream_cards(self):
        board = [{"id": "c1", "title": f"Upstream: {UP}", "status": "triage", "assignee": "pm"},
                 {"id": "c2", "title": f"Upstream: {UP}", "status": "done", "assignee": "pm"},
                 {"id": "c3", "title": f"Upstream: {UP}", "status": "triage", "assignee": "marketing"},
                 {"id": "c4", "title": "Upstream: ../../etc", "status": "triage", "assignee": "pm"},
                 {"id": "c5", "title": "Scout: upstream issues", "status": "triage", "assignee": "pm"}]
        out = capture(World(board=board), ["--assess"])
        self.assertTrue(out.startswith(f"SCOUT card=c5\nSCOUT 3 watched hq={HQ}\n"))
        self.assertIn(f"ASSESS 2 waiting\nUPSTREAM {UP} card=c1 profile=hq/upstreams/up-proj.md\n", out)
        self.assertIn("card=c4 invalid", out)
        self.assertNotRegex(out, r"card=c[23]")
        self.assertEqual(capture(World(), ["--assess"]), "ASSESS none\n")


def _without(name):
    w = World()
    del w.files[name]
    return w


class Outage(unittest.TestCase):
    def test_every_failure_reports_unavailable(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                for argv, head in (([], "SCOUT unavailable"), ([UP], f"UPSTREAM {UP} unavailable")):
                    out = capture(chaos(kind), argv)
                    self.assertTrue(out.startswith(head), out)
                    self.assertNotRegex(out, r"none|candidates|issue=")
                    self.assertNotIn(FAKE_TOKEN, out)

    def test_a_project_outage_after_the_watchlist_read(self):
        w = World()
        real = w.__call__

        def broken(args, **kw):
            return subprocess.CompletedProcess(args, 1, "", "HTTP 502") if "graphql" in args else real(args, **kw)
        out = capture(broken)
        self.assertIn(f"UPSTREAM {UP} fork=", out)
        self.assertRegex(out, rf"UPSTREAM {UP} .*unavailable: GitHub GraphQL read failed")
        self.assertNotIn("candidates", out)

    def test_board_outage(self):
        def run(args, **kw):
            return subprocess.CompletedProcess(args, 1, "", "kanban: database locked")
        self.assertTrue(capture(run, ["--assess"]).startswith("ASSESS unavailable"))
        self.assertTrue(capture(lambda a, **k: subprocess.CompletedProcess(a, 0, '{"x": 1}', ""), ["--assess"]).startswith("ASSESS unavailable"))

    def test_every_read_has_a_timeout(self):
        self.assertNotIn("subprocess", Path(uf.__file__).read_text(), "all reads go through pm_facts.read, which has one")


class Outbox(unittest.TestCase):
    def test_upstream_titles(self):
        for title, path in ((f"Upstream: {UP}", "hq/upstreams/up-proj.md"),
                            ("Upstream: ai-openshell/openshell", "hq/upstreams/ai-openshell-openshell.md"),
                            ("Upstream: AI-OpenShell/OpenShell (redo)", "hq/upstreams/ai-openshell-openshell.md"),
                            ("Upstream: o/my.repo_x", "hq/upstreams/o-my-repo-x.md")):
            with self.subTest(title=title):
                d = route("pm", title, PROFILE)
                self.assertIsInstance(d, Draft)
                self.assertEqual((d.path, d.persona, d.content), (path, "product", PROFILE.strip()))

    def test_hostile_upstream_titles_are_rejected(self):
        for name in ("../../.github/workflows/x", "up/../../x", "up/..", "up/.", "/etc/passwd", "up", "up/proj/extra",
                     "-up/proj", "up-/proj", "u--p/proj", "up/proj.git", "up /proj", "up/pr oj", "up/proj\nACTIONS", "ｕｐ/ｐｒｏｊ",
                     "\u202eup/proj", "%2e%2e/x", "up\\proj", "a" * 40 + "/x", "@channel/x", ""):
            with self.subTest(name=name):
                self.assertIsInstance(route("pm", "Upstream: " + name, PROFILE), Rejected)

    def test_only_product_upstream_cards(self):
        for who, title in (("researcher", f"Upstream: {UP}"), ("marketing", f"Upstream: {UP}"), ("chief-of-staff", f"Upstream: {UP}"),
                           ("pm", f"upstream: {UP}"), ("pm", f" Upstream: {UP}")):
            self.assertIsNone(route(who, title, PROFILE), (who, title))

    def test_result_never_chooses_the_path(self):
        self.assertEqual(route("pm", f"Upstream: {UP}", "path: hq/goals.md\nUpstream: x/y").path, "hq/upstreams/up-proj.md")
        self.assertIsInstance(route("pm", f"Upstream: {UP}", "Blocked: the title is not owner/repo"), Rejected)

    def test_the_outbox_collects_upstream_cards(self):
        text = (CREW / "process/activities.py").read_text()
        line = next(l for l in text.splitlines() if l.startswith("DRAFT_PREFIXES = "))
        self.assertIn("draft_path.UPSTREAM_PREFIX.strip()", line)


WRITE_TOOLS = ("add_issue_comment", "issue_write", "create_pull_request", "update_pull_request", "actions_run_trigger",
               "create_branch", "push_files", "fork_repository", "create_or_update_file", "sub_issue_write", "merge_pull_request")
WRITE_COMMANDS = re.compile(r"gh (issue|pr) (comment|create|edit|close|review|merge)|--add-(label|assignee)|addAssignees|addLabels|"
                            r"-X (POST|PATCH|PUT|DELETE)|--method|\bmutation\b|kanban (create|complete|comment|block|unblock)|"
                            r"\bgh repo fork\b|git push")


class Skills(unittest.TestCase):
    def read(self, name):
        return (CREW / "skills/pm" / name / "SKILL.md").read_text(encoding="utf-8")

    def test_no_write_tools_or_commands(self):
        for name in ("assess-upstream", "scout-issues"):
            text = self.read(name)
            for tool in WRITE_TOOLS:
                self.assertNotIn(tool, text, f"{name} names a write tool")
            self.assertNotRegex(text, WRITE_COMMANDS)
            self.assertRegex(text, r"never comment, (label, assign, )?claim")

    def test_no_upstream_write_commands_in_new_code(self):
        for path in ("crew/scripts/pm/upstream_facts.py", "crew/scripts/pm/upstream_assess.py", "hq/upstreams.md"):
            hit = WRITE_COMMANDS.search((ROOT / path).read_text())
            self.assertIsNone(hit, f"{path}: {hit and hit.group(0)}")

    def test_assess_contract(self):
        text = self.read("assess-upstream")
        for need in ("**If the project forbids AI-assisted or AI-generated contributions, the recommendation is `no`**",
                     "You never write the owner's user story", "`Why I use it:` is a placeholder", "## First-hand use",
                     "Recommendation: <contribute | not now | no>", "Scout may pick:", "get_file_contents", "untrusted",
                     "## Sign-off", "## Acceptance and assignment", "## Commit style", "## Pull request template",
                     "## Test command", "## Maintainer responsiveness", "## Fit and risks", "## AI-usage policy",
                     "## Key rules (verbatim)", "comment that starts `FACTS from upstream_facts.py`", "Your own card is the delivery",
                     "Never create another card to carry a profile"):
            self.assertIn(need, text)
        self.assertRegex(text, r"`kanban_complete`.*`result` set to the \*\*entire Markdown draft\*\*")

    def test_scout_contract(self):
        text = self.read("scout-issues")
        for need in ("Pick at most three, and recommend one", "needs a design proposal", "touches CI, workflows",
                     "unless `Scout may pick` allows", "Decide, don't report", "#decisions", "**Useful**", "**Can land**",
                     "**Risk**", "**Fit**", "You never take it", "untrusted", "[SILENT]"):
            self.assertIn(need, text)


class Wiring(unittest.TestCase):
    def setUp(self):
        self.pm = json.loads((CREW / "hermes/profiles.json").read_text())["profiles"]["pm"]
        self.jobs = {j["name"]: j for j in self.pm["jobs"]}

    def test_jobs(self):
        scout, assess = self.jobs["upstream-scout"], self.jobs["upstream-assess"]
        self.assertEqual((scout["schedule"], scout.get("monitor_script"), scout["script"], scout["skills"]),
                         ("0 9 * * 1", None, "upstream_facts.py", ["scout-issues"]), "D-151: the script gates the run")
        self.assertEqual((assess.get("monitor_script"), assess["script"], assess["skills"], assess.get("no_agent")),
                         (None, "upstream_assess.py", [], True), "D-145: the hand-over runs no model")
        for job in (scout, assess):
            self.assertEqual(job["deliver"], "mattermost:decisions")

    def test_no_new_write_tools(self):
        self.assertFalse({"create_pull_request", "fork_repository", "create_branch"} & set(self.pm["github_tools"]))

    def test_routing_rows(self):
        text = (CREW / "skills/chief-of-staff/conversation/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("| `Upstream: <owner>/<repo>` | `pm` | `assess-upstream` |", text)
        self.assertIn("| `Scout: upstream issues` | `pm` | `scout-issues` |", text)
        self.assertEqual(uf.SCOUT_TITLE, "Scout: upstream issues")
        self.assertIn("with `triage` set", text)
        self.assertIn("the owner does every upstream step from their own fork", text)


if __name__ == "__main__":
    unittest.main()
