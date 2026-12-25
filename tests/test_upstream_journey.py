"""D-167: the upstream journey (Deftfolk/skills journeys/upstream.md, workflows/upstream.json), stage by stage.

The owner selecting a public project is the trigger: any project, with no list, approval or profile first. The
Open-source Maintainer assesses it (`assess`, df-prepare-upstream), the PM specs the chosen issue in the crew's fork
(`spec`), the Engineer builds there and the Reviewer checks it (`review`, the fork-review gate), and only the owner
publishes upstream (`submit`, the owner-publication gate). Acceptance: no public comment, issue or pull request is
created by the crew. The tests check each stage against the runtime part that carries it, not wording.
"""
import importlib.util
import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CREW = ROOT / "crew"
GRAPH = json.loads((CREW / "spec/workflows/upstream.json").read_text())
PROFILES = json.loads((CREW / "hermes/profiles.json").read_text())["profiles"]
ISSUE_READS = {"issue_read", "list_issues", "search_issues", "pull_request_read", "list_pull_requests"}
UPSTREAM_WRITES = re.compile(r"\b(gh (issue|pr) (comment|create|edit)|add_issue_comment|create_pull_request|"
                             r"fork_repository|assign_copilot_to_issue)\b")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def skill(path):
    return (CREW / "skills" / path / "SKILL.md").read_text(encoding="utf-8")


class Graph(unittest.TestCase):
    def test_the_graph_is_the_pinned_specifications(self):
        self.assertEqual((GRAPH["lead"], GRAPH["start"]), ("upstream-maintainer", "assess"))
        self.assertEqual(list(GRAPH["stages"]), ["assess", "spec", "review", "submit"])
        skills = os.environ.get("DEFTFOLK_SKILLS")
        if skills and Path(skills, "workflows/upstream.json").is_file():
            self.assertEqual((CREW / "spec/workflows/upstream.json").read_bytes(),
                             Path(skills, "workflows/upstream.json").read_bytes(), "copied unchanged (D-153)")


class Assess(unittest.TestCase):  # stage `assess`: upstream-maintainer, df-prepare-upstream
    def test_the_owners_selection_goes_to_the_open_source_maintainer_with_no_card(self):
        chief = skill("chief-of-staff/conversation")
        row = next(line for line in chief.splitlines() if line.startswith("| to contribute to a public project they name"))
        self.assertIn("no card: ask the Open-source Maintainer", row)
        step = chief.split("4a. ", 1)[1].split("\n5. ", 1)[0]
        for need in ("any public project, with no list, approval or profile to get first", "`@upstream-maintainer`",
                     "`Team thread: upstream-maintainer |", "route `Spec: <owner>/<repo>#<N>` to `pm`",
                     "only the owner publishes upstream, with `deftfolk contribute publish`"):
            self.assertIn(need, step)

    def test_the_maintainer_holds_the_stages_skill_and_reads_issue_history_read_only(self):
        stage = GRAPH["stages"]["assess"]
        self.assertEqual((stage["persona"], stage["skill"]), ("upstream-maintainer", "df-prepare-upstream"))
        self.assertTrue((CREW / "skills/upstream-maintainer/df-prepare-upstream/SKILL.md").is_file())
        p = PROFILES["upstream-maintainer"]
        self.assertEqual((p["github_app"], p["github_token"]), (None, "read-only"))
        self.assertEqual(set(p["github_tools"]), {"get_file_contents"} | ISSUE_READS)
        self.assertFalse({"kanban", "memory", "terminal", "web"} & set(p["toolsets"]))
        configure = load("deftfolk_configure", "deploy/bin/deftfolk_configure.py")
        server = configure.github_server(p, "token-on-disk")
        self.assertIn("--read-only", server["args"])
        self.assertEqual(server["env"]["GITHUB_TOOLSETS"], "repos,issues,pull_requests")
        configure.check_low_trust({"profiles": PROFILES})  # the pack passes the low-trust check

    def test_issue_reads_stay_with_the_persona_whose_skill_needs_them(self):
        for name, p in PROFILES.items():
            if name != "upstream-maintainer":
                self.assertFalse(ISSUE_READS & set(p["github_tools"]) and not p.get("github_app"), name)


class NoLocalRestriction(unittest.TestCase):  # the owner, 2026-12-25: no local restriction on particular projects
    def test_no_approval_list_profile_or_scout(self):
        self.assertFalse((ROOT / "hq/upstreams.md").exists())
        for gone in ("pm/assess-upstream", "pm/scout-issues"):
            self.assertFalse((CREW / "skills" / gone).exists(), gone)
        for gone in ("upstream_facts.py", "upstream_assess.py"):
            self.assertFalse((CREW / "scripts/pm" / gone).exists(), gone)
        self.assertFalse({"upstream-assess", "upstream-scout"} & {j["name"] for j in PROFILES["pm"]["jobs"]})
        texts = [p.read_text(encoding="utf-8") for p in (CREW / "skills").glob("*/*/SKILL.md")]
        for phrase in ("hq/upstreams", "Why I use it", "approved project", "contribution profile"):
            self.assertFalse([t for t in texts if phrase in t], phrase)

    def test_publishing_applies_no_projects_rule_by_default(self):
        connect = load("deftfolk_connect", "deploy/bin/deftfolk_connect.py")
        self.assertNotIn("accepted_label", connect.FORK_DEFAULTS)
        self.assertNotIn("require_assignee", connect.FORK_DEFAULTS)


class Spec(unittest.TestCase):  # stage `spec`: pm, in the fork
    def test_the_spec_is_written_in_the_fork_found_without_a_list(self):
        self.assertEqual(GRAPH["stages"]["spec"]["persona"], "pm")
        text = skill("pm/write-spec")
        section = text.split("## From an upstream issue", 1)[1].split("\n## ", 1)[0]
        for need in ("Any public project qualifies: there is no list or approval to check",
                     "`<owner of the first connected repository>/<upstream repository name>`",
                     "`.github/workflows/engineer.md` on its `deftfolk/base` branch",
                     "`deftfolk connect <org>/<repo> --upstream <owner>/<repo>`", "**in the fork**",
                     "Never comment, label, assign or claim anything upstream", "`Upstream issue: https://github.com/"):
            self.assertIn(need, section)


class ReviewAndSubmit(unittest.TestCase):  # gates `fork-review` and `owner-publication`
    def test_the_fork_keeps_the_engineer_and_the_independent_reviewer(self):
        self.assertEqual(GRAPH["stages"]["review"]["gate"], "fork-review")
        connect = load("deftfolk_connect", "deploy/bin/deftfolk_connect.py")
        self.assertEqual(set(connect.FORK_WORKFLOWS), {"engineer", "reviewer"})

    def test_only_the_owner_publishes_upstream(self):
        self.assertEqual(GRAPH["stages"]["submit"]["gate"], "owner-publication")
        contribute = (ROOT / "deploy/bin/deftfolk_contribute.py").read_text()
        self.assertIn("No crew App ever writes upstream: every upstream write here runs with the owner's own `gh` credentials",
                      contribute)

    def test_acceptance_no_public_comment_issue_or_pull_request_by_the_crew(self):
        upstream_part = skill("pm/write-spec").split("## From an upstream issue", 1)[1].split("\n## ", 1)[0]
        for path, text in (("upstream-maintainer/df-prepare-upstream", skill("upstream-maintainer/df-prepare-upstream")),
                           ("pm/write-spec, upstream section", upstream_part)):
            hit = UPSTREAM_WRITES.search(text)
            self.assertIsNone(hit, f"{path}: {hit and hit.group(0)}")
        self.assertFalse({"add_issue_comment", "issue_write", "create_pull_request"} & set(PROFILES["upstream-maintainer"]["github_tools"]))


if __name__ == "__main__":
    unittest.main()
