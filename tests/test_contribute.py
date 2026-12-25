"""Offline tests for upstream contribution mode, Phases B and C (D-132): the owner's `deftfolk contribute` command, fork
mode in `connect`, and the static rule that no crew App code path writes upstream.

`gh` is an in-process fake that records every call; git is real, against local bare repositories standing in for the
upstream project and the crew's fork. Nothing reaches GitHub.
"""
import importlib.util
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"deploy/bin/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


contribute = load("deftfolk_contribute")
connect = load("deftfolk_connect")

FORK, UP, OWNER = "Deftfolk/proj", "up/proj", "owner"


def sh(*args, cwd=None, env=None):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                       env={"GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@x", "GIT_COMMITTER_NAME": "x",
                            "GIT_COMMITTER_EMAIL": "x@x", "PATH": "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin",
                            "HOME": cwd or "/tmp", **(env or {})})
    if r.returncode != 0:
        raise AssertionError(f"{args}: {r.stderr}")
    return r.stdout.strip()


class FakeGH:
    """GET routes by path (query ignored); every other call is recorded as a write and answered plainly."""

    def __init__(self):
        self.routes, self.calls = {}, []

    @property
    def writes(self):
        return [c for c in self.calls if c[0] != "api" or "-X" in c]

    def __call__(self, *args, input=None):
        self.calls.append(args)
        if args[0] == "api" and "-X" not in args:
            path = [a for a in args[1:] if not a.startswith("--")][0].split("?")[0]
            if path not in self.routes:
                raise RuntimeError(f"HTTP 404: {path}")
            value = self.routes[path]
            return json.dumps([value] if "--slurp" in args else value)
        if args[:2] == ("pr", "create"):
            return f"https://github.com/{UP}/pull/42\n"
        return "{}" if args[0] == "api" else ""


class World:
    """An upstream bare repository, the crew's fork (main mirrors upstream; deftfolk/base adds the crew overlay) and an
    Engineer branch with a reviewed change."""

    def __init__(self, tmp):
        self.tmp = Path(tmp)
        remotes = self.tmp / "remotes"
        (remotes / "up").mkdir(parents=True)
        (remotes / "Deftfolk").mkdir()
        self.up, self.fork = remotes / "up/proj.git", remotes / "Deftfolk/proj.git"
        work = self.tmp / "work"
        sh("git", "init", "-q", "-b", "main", str(work))
        (work / "src").mkdir()
        (work / "src/parser.py").write_text("def parse(text):\n    return text.split('\\n')\n")
        (work / ".github").mkdir()
        (work / ".github/pull_request_template.md").write_text("## Summary\n<!-- what and why -->\n\n## Related issue\n\n"
                                                              "## Testing\n\n- [ ] I understand this change\n")
        sh("git", "add", "-A", cwd=work)
        sh("git", "commit", "-qm", "upstream start", cwd=work)
        sh("git", "clone", "-q", "--bare", str(work), str(self.up))
        sh("git", "clone", "-q", "--bare", str(work), str(self.fork))
        self.work = self.tmp / "forkwork"
        sh("git", "clone", "-q", str(self.fork), str(self.work))
        sh("git", "checkout", "-q", "-b", "deftfolk/base", cwd=self.work)
        (self.work / ".github/workflows").mkdir()
        (self.work / ".github/workflows/engineer.lock.yml").write_text("crew overlay\n")
        sh("git", "add", "-A", cwd=self.work)
        sh("git", "commit", "-qm", "Connect Deftfolk crew", cwd=self.work)
        sh("git", "push", "-q", "origin", "deftfolk/base", cwd=self.work)
        sh("git", "checkout", "-q", "-b", "agent/fix-parser", cwd=self.work)
        (self.work / "src/parser.py").write_text("def parse(text):\n    return [l for l in text.split('\\n') if l]\n")
        sh("git", "commit", "-qam", "Drop empty lines", cwd=self.work)
        (self.work / "tests").mkdir()
        (self.work / "tests/test_parser.py").write_text("from src.parser import parse\n\ndef test(): assert parse('a\\n\\nb') == ['a', 'b']\n")
        sh("git", "add", "-A", cwd=self.work)
        sh("git", "commit", "-qm", "Add a test", cwd=self.work)
        sh("git", "push", "-q", "origin", "agent/fix-parser", cwd=self.work)
        self.head = sh("git", "rev-parse", "HEAD", cwd=self.work)

    def branches(self, repo):
        return sh("git", "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads", cwd=str(repo))

    def log(self, branch, fmt="%an <%ae>%n%B%x00"):
        return [c.strip() for c in sh("git", "log", f"--format={fmt}", branch, cwd=str(self.fork)).split("\x00") if c.strip()]


class Contribute(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        tmp = Path(self.tmpdir.name)
        self.world = World(tmp)
        self.dir = tmp / "deftfolk"
        (self.dir / "config").mkdir(parents=True)
        (self.dir / "config/upstreams.json").write_text(json.dumps({FORK: {"upstream": UP, **connect.FORK_DEFAULTS}}))
        self.gh = FakeGH()
        self.git_calls = []
        real_git = contribute.git

        def git(*args, **kw):
            self.git_calls.append(args)
            return real_git(*args, **kw)
        for patch in (mock.patch.object(contribute, "DIR", self.dir), mock.patch.object(contribute, "gh", self.gh),
                      mock.patch.object(contribute, "GIT_BASE", str(tmp / "remotes")), mock.patch.object(contribute, "git", git),
                      mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)
        self.route_pr(3, "agent/fix-parser", self.world.head)
        self.gh.routes.update({
            "user": {"login": OWNER, "name": "Olive Owner", "id": 101},
            f"repos/{FORK}/issues/2": {"number": 2, "title": "Fix the parser dropping nothing",
                                       "body": f"Upstream issue: https://github.com/{UP}/issues/5\n\n**Problem** Empty lines "
                                               "reach the caller.\n\n**Acceptance criteria**\n1. `parse` drops empty lines"},
            f"repos/{UP}/issues/5": {"number": 5, "state": "open", "title": "Parser keeps empty lines",
                                     "labels": [{"name": "state:accepted"}, {"name": "bug"}], "assignees": [{"login": OWNER}]},
            f"repos/{UP}": {"default_branch": "main"},
        })

    def tearDown(self):
        self.tmpdir.cleanup()

    def route_pr(self, n, ref, head, review="pass", title="[agent] Fix the parser", body="Closes #2\n\n## Testing\n- ran pytest: 1 passed"):
        self.gh.routes[f"repos/{FORK}/pulls/{n}"] = {
            "number": n, "state": "open", "user": {"login": contribute.ENGINEER}, "title": title, "body": body,
            "head": {"sha": head, "ref": ref}, "base": {"ref": "deftfolk/base"}}
        self.gh.routes[f"repos/{FORK}/pulls/{n}/reviews"] = [] if review is None else [{
            "user": {"login": contribute.REVIEWER}, "state": "CHANGES_REQUESTED" if review == "changes" else "COMMENTED",
            "body": "1. met\nVerdict: all criteria met", "commit_id": head if review != "old" else "0" * 40}]

    def refused(self, fn, *args, match):
        before = (self.world.branches(self.world.fork), self.world.branches(self.world.up))
        with self.assertRaises(contribute.Refused) as cm:
            fn(*args)
        self.assertRegex(str(cm.exception), match)
        self.assertEqual(self.gh.writes, [], "a refusal changes nothing on GitHub")
        self.assertEqual((self.world.branches(self.world.fork), self.world.branches(self.world.up)), before)
        self.assertFalse((self.dir / "config/contributions.json").exists())

    # --- preconditions and refusals ---

    def test_refused_when_not_assigned_only_if_the_fork_asks_for_it(self):
        # D-167: no project's rule applies to another; an assignee is required only when this fork's entry says so
        self.gh.routes[f"repos/{UP}/issues/5"]["assignees"] = [{"login": "someone"}]
        (self.dir / "config/upstreams.json").write_text(json.dumps({FORK: {"upstream": UP, "require_assignee": True}}))
        self.refused(contribute.publish, FORK, 3, True, match="not assigned to you")

    def test_refused_when_not_accepted_only_if_the_fork_names_a_label(self):
        self.gh.routes[f"repos/{UP}/issues/5"]["labels"] = [{"name": "state:triage"}]
        (self.dir / "config/upstreams.json").write_text(json.dumps({FORK: {"upstream": UP, "accepted_label": "state:accepted"}}))
        self.refused(contribute.publish, FORK, 3, True, match="not accepted")

    def test_no_label_or_assignee_rule_by_default(self):
        prof = contribute.profile(FORK)
        self.assertEqual(prof["accepted"], [])
        self.assertFalse(prof.get("require_assignee"))
        issue = {"state": "open", "labels": [{"name": "bug"}], "assignees": []}
        self.gh.routes[f"repos/{UP}/issues/5"].update(issue)
        self.assertEqual(contribute.check_upstream_issue(UP, 5, prof, "owner")["state"], "open")

    def test_profile_may_name_another_acceptance_label(self):
        (self.dir / "config/upstreams.json").write_text(json.dumps({FORK: {"upstream": UP, "accepted_label": ["help wanted"]}}))
        self.gh.routes[f"repos/{UP}/issues/5"]["labels"] = [{"name": "state:accepted"}]
        self.refused(contribute.publish, FORK, 3, True, match="needs help wanted")

    def test_refused_without_a_review_pass(self):
        for review, why in ((None, "has not reviewed"), ("changes", "not a pass"), ("old", "older commit")):
            with self.subTest(review=review):
                self.route_pr(3, "agent/fix-parser", self.world.head, review=review)
                self.refused(contribute.publish, FORK, 3, True, match=why)

    def test_refused_on_a_forbidden_path(self):
        sh("git", "checkout", "-q", "agent/fix-parser", cwd=self.world.work)
        (self.world.work / ".github/workflows/ci.yml").write_text("on: push\n")
        sh("git", "add", "-A", cwd=self.world.work)
        sh("git", "commit", "-qm", "Touch CI", cwd=self.world.work)
        sh("git", "push", "-q", "origin", "agent/fix-parser", cwd=self.world.work)
        self.route_pr(3, "agent/fix-parser", sh("git", "rev-parse", "HEAD", cwd=self.world.work))
        self.refused(contribute.publish, FORK, 3, True, match=r"does not accept from you: \.github/workflows/ci\.yml")

    def test_refused_for_a_pull_request_that_is_not_the_engineers(self):
        self.gh.routes[f"repos/{FORK}/pulls/3"]["user"] = {"login": "stranger"}
        self.refused(contribute.publish, FORK, 3, True, match="not an Engineer pull request")

    def test_refused_for_a_repository_that_is_not_a_contribution_fork(self):
        self.refused(contribute.publish, "Deftfolk/other", 3, True, match="not a contribution fork")

    def test_refused_unless_confirmed(self):
        with mock.patch("builtins.input", lambda _: "no"):
            self.refused(contribute.publish, FORK, 3, False, match="not confirmed")

    # --- commit construction ---

    def test_publish_makes_one_owner_commit_from_upstream_main(self):
        record = contribute.publish(FORK, 3, True)
        branch = "contrib/5-parser-keeps-empty-lines"
        self.assertEqual(record["branch"], branch)
        commits = self.world.log(branch)
        self.assertEqual(len(commits), 2, "upstream's start plus exactly one commit")
        author, header, *rest = commits[0].splitlines()
        self.assertEqual(author, "Olive Owner <101+owner@users.noreply.github.com>")
        self.assertEqual(header, "fix: fix the parser")
        self.assertRegex(header, r"^(feat|fix|docs|test|refactor|perf|build|ci|chore)(\([\w./-]+\))?!?: \S")
        self.assertEqual(rest[-1], "Signed-off-by: Olive Owner <101+owner@users.noreply.github.com>")
        committer = sh("git", "log", "-1", "--format=%cn <%ce>", branch, cwd=str(self.world.fork))
        self.assertEqual(committer, "Olive Owner <101+owner@users.noreply.github.com>")
        files = sh("git", "diff", "--name-only", f"{branch}~1", branch, cwd=str(self.world.fork)).split()
        self.assertEqual(files, ["src/parser.py", "tests/test_parser.py"], "the net diff only: no crew overlay")
        self.assertEqual(sh("git", "rev-parse", f"{branch}~1", cwd=str(self.world.fork)),
                         sh("git", "rev-parse", "main", cwd=str(self.world.up)), "branched from upstream main")
        create = next(c for c in self.gh.calls if c[:2] == ("pr", "create"))
        self.assertEqual(create[create.index("-R") + 1], UP)
        self.assertEqual(create[create.index("--head") + 1], f"Deftfolk:{branch}")
        self.assertEqual(self.world.branches(self.world.up).split()[0], "main", "nothing is pushed to upstream itself")
        self.assertEqual(len(self.world.branches(self.world.up).splitlines()), 1)
        # the internal pull request and spec are closed as proposed, on the fork only
        writes = [c for c in self.gh.writes if c[:2] != ("pr", "create")]
        self.assertTrue(all(any(FORK in str(x) for x in c) for c in writes), writes)
        self.assertFalse([c for c in writes if any(f"repos/{UP}" in str(x) or x == UP for x in c)], "only the pull request itself goes upstream")
        self.assertIn(("pr", "close", "3", "-R", FORK), writes)
        self.assertIn(("issue", "edit", "2", "-R", FORK, "--add-label", "upstream:proposed"), writes)
        saved = json.loads((self.dir / "config/contributions.json").read_text())["contributions"]
        self.assertEqual((saved[0]["number"], saved[0]["state"], saved[0]["published_head"]), (42, "open", self.world.head))

    def test_pull_request_body_comes_from_the_template(self):
        bodies = []
        real = self.gh.__call__

        def capture(*args, input=None):
            if args[:2] == ("pr", "create"):
                bodies.append(Path(args[args.index("--body-file") + 1]).read_text())
            return real(*args, input=input)
        with mock.patch.object(contribute, "gh", capture):
            contribute.publish(FORK, 3, True)
        body = bodies[0]
        self.assertIn("## Summary\n\nEmpty lines reach the caller.", body)
        self.assertIn("## Related issue\n\nCloses #5", body)
        self.assertIn("- ran pytest: 1 passed", body)
        self.assertIn("- [ ] I understand this change", body, "attestations stay for the owner to tick")

    def test_publish_on_a_review_round_points_to_push(self):
        contribute.publish(FORK, 3, True)
        self.round()
        with self.assertRaises(contribute.Refused) as cm:
            contribute.publish(FORK, 4, True)
        self.assertIn("deftfolk contribute push Deftfolk/proj#4", str(cm.exception))

    def round(self):
        sh("git", "checkout", "-q", "-b", "agent/round-1", "agent/fix-parser", cwd=self.world.work)
        (self.world.work / "src/parser.py").write_text("def parse(text):\n    return [l for l in text.splitlines() if l.strip()]\n")
        sh("git", "commit", "-qam", "Treat whitespace-only lines as empty", cwd=self.world.work)
        sh("git", "push", "-q", "origin", "agent/round-1", cwd=self.world.work)
        head = sh("git", "rev-parse", "HEAD", cwd=self.world.work)
        self.route_pr(4, "agent/round-1", head, title="[agent] Treat whitespace-only lines as empty",
                      body="Closes #6\n\n## Testing\n- ran pytest")
        self.gh.routes[f"repos/{FORK}/issues/6"] = {"number": 6, "title": f"Review round {UP}#42: whitespace", "body": "x"}
        self.gh.routes[f"repos/{UP}/pulls/42"] = {"state": "open", "merged_at": None}
        return head

    def test_push_adds_owner_signed_commits_without_force(self):
        contribute.publish(FORK, 3, True)
        head = self.round()
        record = contribute.push(FORK, 4, True)
        commits = self.world.log("contrib/5-parser-keeps-empty-lines")
        self.assertEqual(len(commits), 3)
        author, header, *rest = commits[0].splitlines()
        self.assertEqual(author, "Olive Owner <101+owner@users.noreply.github.com>")
        self.assertEqual(header, "fix: treat whitespace-only lines as empty")
        self.assertEqual(rest[-1], "Signed-off-by: Olive Owner <101+owner@users.noreply.github.com>")
        self.assertEqual(record["published_head"], head)
        pushes = [c for c in self.git_calls if c and c[0] == "push"]
        self.assertTrue(pushes)
        for c in pushes:
            self.assertFalse({"-f", "--force", "--force-with-lease", "--mirror"} & set(c), c)
            self.assertFalse([a for a in c if a.startswith("+")], c)

    def test_push_never_overwrites_a_diverged_branch(self):
        contribute.publish(FORK, 3, True)
        self.round()
        other = Path(self.tmpdir.name) / "other"
        sh("git", "clone", "-q", "-b", "contrib/5-parser-keeps-empty-lines", str(self.world.fork), str(other))
        (other / "NOTE").write_text("a maintainer's suggestion, committed upstream-side\n")
        sh("git", "add", "-A", cwd=other)
        sh("git", "commit", "-qm", "maintainer edit", cwd=other)
        sh("git", "push", "-q", "origin", "HEAD", cwd=other)
        tip = sh("git", "rev-parse", "contrib/5-parser-keeps-empty-lines", cwd=str(self.world.fork))
        contribute.push(FORK, 4, True)  # fetched fresh, so it builds on the maintainer's commit: a fast-forward
        self.assertEqual(sh("git", "rev-parse", "contrib/5-parser-keeps-empty-lines~1", cwd=str(self.world.fork)), tip)

    def test_push_refuses_merge_commits_and_unrelated_pull_requests(self):
        contribute.publish(FORK, 3, True)
        with self.assertRaises(contribute.Refused) as cm:
            contribute.push(FORK, 3, True)  # nothing new since the publish
        self.assertIn("does not build on an open published contribution", str(cm.exception))

    # --- replies ---

    def test_reply_shows_and_posts_each_confirmed_reply_as_the_owner(self):
        contribute.publish(FORK, 3, True)
        self.gh.routes[f"repos/{FORK}/issues"] = [{"number": 9, "title": f"Replies: {UP}#42 (round 1)", "body":
            f"Drafted for the owner.\n\n### Reply to https://github.com/{UP}/pull/42#discussion_r77\nGood catch, fixed in the "
            f"next commit.\n\n### Reply to https://github.com/{UP}/pull/42#issuecomment-5\nThanks for the review.\n"}]
        answers = iter(["yes", "no"])
        self.gh.calls.clear()
        posted = contribute.reply(UP, 42, False, ask=lambda _: next(answers))
        self.assertEqual(posted, 1)
        self.assertIn(("api", "-X", "POST", f"repos/{UP}/pulls/42/comments/77/replies", "-f",
                       "body=Good catch, fixed in the next commit."), self.gh.calls)
        self.assertFalse([c for c in self.gh.calls if c[:2] == ("pr", "comment")], "the declined reply is not posted")

    # --- static: no crew identity ever writes upstream ---

    def test_contribute_uses_only_the_owners_gh(self):
        text = (ROOT / "deploy/bin/deftfolk_contribute.py").read_text()
        for needle in ("APP_PRIVATE_KEY", "installation", "access_tokens", ".pem", "GH_TOKEN", "--force", "push -f"):
            self.assertNotIn(needle, text, f"the owner's command must not use {needle}")


class ForkModeConnect(unittest.TestCase):
    """`deftfolk connect Org/fork --upstream owner/repo` (D-132): plan, preflight and the base branch."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "config").mkdir()
        (self.dir / "secrets/apps").mkdir(parents=True)
        pack = {k: v for k, v in json.loads((ROOT / "crew/apps.json").read_text()).items() if not k.startswith("_")}
        for app in pack:
            (self.dir / "secrets/apps" / f"{app}.json").write_text(json.dumps({"client_id": f"id-{app}"}))
        (self.dir / "secrets/endpoint.env").write_text("DEFTFOLK_MODEL_API_KEY=x\n")
        self.pack = pack
        for patch in (mock.patch.object(connect, "DIR", self.dir), mock.patch.object(connect, "SECRETS", self.dir / "secrets"),
                      mock.patch.object(connect, "UPSTREAMS", self.dir / "config/upstreams.json")):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def fork_repo(self, default="main", parent=UP):
        return {"private": False, "archived": False, "default_branch": default, "permissions": {"admin": True}, "fork": True,
                "has_issues": True, "parent": {"full_name": parent}, "owner": {"login": "Deftfolk", "type": "Organization"}}

    def preflight(self, repo, installs=None):
        calls = []

        def gh_api(path, method="GET", body=None, check=True):
            calls.append(path)
            if path == f"repos/{FORK}":
                return repo
            if path == "orgs/Deftfolk":
                return {"plan": {"name": "free"}}
            if path.endswith("/actions/permissions"):
                return {"enabled": True}
            raise AssertionError(f"fork mode reads nothing else: {path}")
        installs = installs or {a: ({"repository_selection": "all", "permissions": dict(p)}, [FORK, "Deftfolk/x"])
                                for a, p in self.pack.items()}
        rep = connect.Report()
        with mock.patch.object(connect, "gh_api", gh_api), mock.patch.object(connect, "installation_view", lambda a: installs[a]):
            connect.preflight(FORK, rep, [], UP)
        return rep, calls

    def test_fork_preflight_needs_no_agents_md_or_test_check_and_accepts_all_repositories(self):
        rep, calls = self.preflight(self.fork_repo())
        self.assertEqual([i for i in rep.items if i[0] is False], [])
        self.assertFalse([c for c in calls if "AGENTS.md" in c or "check-runs" in c], "main is the mirror: not inspected")
        self.assertTrue(any("all repositories" in w and ok is None for ok, w, _ in rep.items), "a one-line warning")

    def test_release_app_is_not_required_in_a_fork(self):
        self.assertNotIn("release-growth", connect.required_apps(fork=True))
        self.assertIn("release-growth", connect.required_apps())
        installs = {a: ({"repository_selection": "all", "permissions": dict(p)}, [FORK]) for a, p in self.pack.items()}
        installs["release-growth"] = ({"repository_selection": "selected", "permissions": dict(self.pack["release-growth"])}, [])
        rep, _ = self.preflight(self.fork_repo(), installs)
        self.assertEqual([i for i in rep.items if i[0] is False], [])

    def test_over_permission_still_fails_with_all_repositories(self):
        installs = {a: ({"repository_selection": "all", "permissions": dict(p)}, [FORK]) for a, p in self.pack.items()}
        installs["pm"] = ({"repository_selection": "all", "permissions": {**self.pack["pm"], "contents": "write"}}, [FORK])
        rep, _ = self.preflight(self.fork_repo(), installs)
        self.assertTrue(any(w == "App pm" and "contents:write" in d for ok, w, d in rep.items if ok is False))

    def test_only_a_fork_of_that_upstream(self):
        for repo in ({**self.fork_repo(), "fork": False}, self.fork_repo(parent="someone/else"), {**self.fork_repo(), "has_issues": False}):
            rep, _ = self.preflight(repo)
            self.assertTrue([i for i in rep.items if i[0] is False])

    def plan(self, branches=()):
        reads = []

        def gh_api(path, method="GET", body=None, check=True):
            assert method == "GET", path
            reads.append(path)
            if path.startswith(f"repos/{FORK}/labels"):
                return []
            if path.startswith(f"repos/{FORK}/branches/") and not path.endswith("/protection"):
                return {"name": "deftfolk/base"} if "deftfolk%2Fbase" in path and "deftfolk/base" in branches else None
            return None
        fake = {".github/workflows/engineer.lock.yml": "e", ".github/workflows/reviewer.lock.yml": "r",
                ".github/workflows/release-growth.lock.yml": "g", ".github/workflows/release-growth.md": "g",
                ".github/workflows/engineer.md": "e", ".github/workflows/shared/x.md": "s", ".github/aw/actions-lock.json": "{}"}
        with mock.patch.object(connect, "gh_api", gh_api), mock.patch.object(connect, "compiled_workflows", lambda: dict(fake)), \
                mock.patch.object(connect, "remote_file", lambda *a: None), mock.patch.object(connect, "endpoint_leaks", lambda f: []), \
                mock.patch.object(connect, "run", lambda args, **kw: mock.Mock(stdout="[]")):
            return connect.diff_state(FORK, self.fork_repo(), OWNER, UP), reads

    def test_fork_plan_puts_the_crew_on_deftfolk_base_and_keeps_main_the_mirror(self):
        changes, reads = self.plan()
        kinds = [(k, n) for k, n, _ in changes]
        self.assertIn(("branch", "deftfolk/base"), kinds)
        self.assertIn(("default-branch", "deftfolk/base"), kinds)
        files = {n for k, n, _ in changes if k == "file"}
        self.assertEqual(files, {".github/CODEOWNERS", ".github/workflows/engineer.lock.yml", ".github/workflows/reviewer.lock.yml",
                                 ".github/workflows/engineer.md", ".github/workflows/shared/x.md", ".github/aw/actions-lock.json"})
        self.assertNotIn(("file", ".github/workflows/propose-draft.yml"), kinds, "no outbox in a fork")
        self.assertNotIn(("hq-issue", connect.HQ_TITLE), kinds)
        self.assertIn(("variable", "DEFTFOLK_UPSTREAM"), kinds)
        self.assertEqual({n for k, n, _ in changes if k == "secret"},
                         {"MODEL_API_KEY", "ENGINEER_APP_PRIVATE_KEY", "REVIEWER_APP_PRIVATE_KEY"})
        protection = next(s for k, n, s in changes if k == "protection")
        self.assertEqual(next(n for k, n, _ in changes if k == "protection"), "deftfolk/base")
        self.assertIsNone(protection["required_status_checks"], "upstream projects have no `test` job")
        self.assertEqual(protection["restrictions"], {"users": [OWNER], "teams": [], "apps": []})
        self.assertFalse(protection["allow_force_pushes"])
        self.assertFalse([r for r in reads if r.endswith("/branches/main/protection")], "main is never protected or written")

    def test_existing_base_branch_is_not_recreated(self):
        changes, _ = self.plan(branches=("deftfolk/base",))
        self.assertNotIn("branch", [k for k, _, _ in changes])

    def test_apply_writes_files_to_deftfolk_base_then_switches_the_default(self):
        order = []
        with mock.patch.object(connect, "gh_api", lambda path, method="GET", body=None, check=True:
                               order.append((method, path, body)) or {"sha": "abc"}), \
                mock.patch.object(connect, "run", lambda args, **kw: order.append(tuple(args)) or mock.Mock(stdout="")), \
                mock.patch.object(connect, "env_file", lambda p: {"DEFTFOLK_MODEL_API_KEY": "x"}), \
                mock.patch.object(connect, "remember", lambda s: None):
            connect.apply(FORK, self.fork_repo(), OWNER, [("branch", "deftfolk/base", ""), ("file", "a.txt", "x"),
                                                         ("default-branch", "deftfolk/base", "")], UP)
        clone = next(i for i, c in enumerate(order) if c[:3] == ("gh", "repo", "clone"))
        self.assertIn("deftfolk/base", order[clone])
        push = next(c for c in order if c[:2] == ("git", "push"))
        self.assertEqual(push[-1], "HEAD:deftfolk/base")
        ref = next(i for i, c in enumerate(order) if c[:2] == ("POST", f"repos/{FORK}/git/refs"))
        default = next(i for i, c in enumerate(order) if c[:2] == ("PATCH", f"repos/{FORK}"))
        self.assertLess(ref, clone)
        self.assertLess(clone, default, "the default branch moves only after the crew files are there")
        self.assertEqual(json.loads((self.dir / "config/upstreams.json").read_text())[FORK]["upstream"], UP)

    def test_flag_is_remembered_and_cannot_be_swapped(self):
        connect.record_upstream(FORK, UP)
        self.assertEqual(connect.parse(["plan", FORK]), ("plan", FORK, UP), "refresh keeps fork mode without the flag")
        with self.assertRaises(SystemExit):
            connect.parse(["connect", FORK, "--upstream", "other/proj"])
        data = json.loads((self.dir / "config/upstreams.json").read_text())
        data[FORK]["forbidden_paths"] = [".github/", "docs/governance/"]
        (self.dir / "config/upstreams.json").write_text(json.dumps(data))
        connect.record_upstream(FORK, UP)
        self.assertEqual(connect.fork_profile(FORK)["forbidden_paths"], [".github/", "docs/governance/"], "owner edits kept")

    def test_stop_resume_and_spend_skip_the_release_workflow_in_forks(self):
        cli = (ROOT / "deploy/bin/deftfolk").read_text()
        self.assertEqual(cli.count('for w in $(workflows_of "$r")'), 2, "stop and resume")
        spend = load("deftfolk_spend")
        with mock.patch.object(spend, "CONFIG", self.dir / "config"):
            (self.dir / "config/upstreams.json").write_text(json.dumps({FORK: {"upstream": UP}}))
            self.assertEqual(spend.repos_with("release-growth.lock.yml", ["Org/app", FORK]), ["Org/app"])
            self.assertEqual(spend.repos_with("engineer.lock.yml", ["Org/app", FORK]), ["Org/app", FORK])


class NoCrewWriteUpstream(unittest.TestCase):
    """D-132: no crew App code path writes upstream. The process layer reads upstream pull requests only; App tokens are
    narrowed to one connected repository; the skills write only in the fork."""

    def test_process_reads_upstream_only(self):
        acts = (ROOT / "crew/process/activities.py").read_text()
        body = acts.split("    def upstream_pr(self, upstream, number, owner):", 1)[1].split("\n    def ", 1)[0]
        self.assertNotRegex(body, r"self\.api\(|self\.token\(|POST|PATCH|PUT|DELETE|dispatch")
        self.assertIn("ds.gh(", body)
        flow = (ROOT / "crew/process/delivery.py").read_text().split("class ContributionWorkflow", 1)[1].split("\n@workflow.defn", 1)[0]
        used = set(re.findall(r'execute_activity\("([a-z_]+)"', flow)) | set(re.findall(r'self\.say\("([a-z_]+)"', flow))
        self.assertEqual(used, {"upstream_pr", "open_card", "tell_owner", "tell_crew"})

    def test_app_tokens_reach_only_connected_repositories(self):
        acts = (ROOT / "crew/process/activities.py").read_text()
        self.assertIn('{"repositories": [repo.split("/", 1)[1]]', acts, "installation tokens are narrowed to one repository")
        for name in ("engineer", "reviewer"):
            front = (ROOT / f"crew/workflows/{name}.md").read_text().split("\n---\n", 1)[0]
            self.assertNotRegex(front, r"(?m)^\s*(target-repo|allowed-repos|base-branch):")

    def test_skills_write_only_in_the_fork(self):
        for name in ("explain-change", "review-to-fix-spec"):
            text = (ROOT / f"crew/skills/pm/{name}/SKILL.md").read_text()
            self.assertIn("never", text.lower())
            self.assertRegex(text, r"in the fork")
            self.assertNotRegex(text, r"gh (pr|issue) |git push|create_pull_request|merge_pull_request")


if __name__ == "__main__":
    unittest.main()
