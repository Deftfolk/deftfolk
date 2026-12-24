"""Conformance tests for the crew pack (T19). They turn the safety rules into checks that fail `make check`."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CREW = ROOT / "crew"
DANGEROUS_GITHUB_TOOLS = {"merge_pull_request", "push_files", "create_or_update_file", "delete_file",
                          "create_repository", "fork_repository", "create_branch", "update_pull_request_branch",
                          "pull_request_review_write"}
READ_TOOL = re.compile(r"^(get_|list_|search_)|_read$|^actions_(get|list)$")
REQUIRED_DISABLED = {"terminal", "file", "code_execution", "browser", "computer_use", "delegation", "cronjob",
                     "connections"}


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert match, f"{path.name}: missing frontmatter"
    return match.group(1)


def block(front, key):
    """Lines of a top-level or nested YAML block, by indentation, from the line containing `key:`."""
    lines = front.splitlines()
    for i, line in enumerate(lines):
        if re.match(rf"^(\s*){re.escape(key)}:", line):
            indent = len(line) - len(line.lstrip())
            out = [line]
            for nxt in lines[i + 1:]:
                if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                    break
                out.append(nxt)
            return "\n".join(out)
    return ""



def blocked(section):
    """Protected files are blocked; the only exception allowed is the root README (product docs the owner reviews)."""
    if "protected-files: blocked" in section:
        return True
    return "policy: blocked" in section and 'exclude: ["/README.md"]' in section and section.count("exclude:") == 1

class Workflows(unittest.TestCase):
    def setUp(self):
        self.files = sorted((CREW / "workflows").glob("*.md"))
        self.assertTrue(self.files, "no workflows in crew/workflows")

    def each(self):
        for path in self.files:
            yield path, frontmatter(path)

    def test_never_merge(self):
        for path, front in self.each():
            self.assertNotIn("merge-pull-request", front, f"{path.name}: merge safe output is forbidden (D-57)")

    def test_review_cannot_approve(self):
        for path, front in self.each():
            review = block(front, "submit-pull-request-review")
            if review:
                events = re.search(r"allowed-events:\s*\[([^\]]*)\]", review)
                self.assertTrue(events, f"{path.name}: allowed-events must be set (D-57)")
                allowed = {e.strip() for e in events.group(1).split(",")}
                self.assertLessEqual(allowed, {"COMMENT", "REQUEST_CHANGES"}, f"{path.name}: reviews may never APPROVE")

    def test_labels_have_allow_lists(self):
        for path, front in self.each():
            for key in ("add-labels", "remove-labels"):
                section = block(front, key)
                if section:
                    self.assertRegex(section, r"allowed:\s*\[", f"{path.name}: {key} needs an allowed list (D-57)")

    def test_pull_requests_are_safe(self):
        for path, front in self.each():
            section = block(front, "create-pull-request")
            if section:
                self.assertTrue(blocked(section), f"{path.name}: protected files must be blocked")
                self.assertIn("github-token-for-extra-empty-commit: app", section, f"{path.name}: CI must run on agent PRs")

    def test_pushes_only_reach_agent_pull_requests(self):  # D-91 fix mode must not touch the owner's branches
        for path, front in self.each():
            section = block(front, "push-to-pull-request-branch")
            if section:
                self.assertTrue(blocked(section), f"{path.name}: protected files must be blocked")
                for rule in ('required-title-prefix: "[agent] "', "required-author: app/deftfolk-", "required-labels: [agent:review]",
                             "fallback-as-pull-request: false", "github-token-for-extra-empty-commit: app"):
                    self.assertIn(rule, section, f"{path.name}: push-to-pull-request-branch needs {rule}")

    def test_identity_limits_and_detection(self):
        for path, front in self.each():
            self.assertIn("github-app:", block(front, "safe-outputs"), f"{path.name}: writes need the persona's App (D-32)")
            self.assertRegex(front, r"\ntimeout-minutes:\s*\d+", f"{path.name}: timeout-minutes required")
            self.assertIn("stop-after:", front, f"{path.name}: on.stop-after required")
            self.assertRegex(front, r"concurrency:\n\s+group:", f"{path.name}: engine.concurrency.group required (D-57)")
            detection = block(front, "threat-detection")
            self.assertRegex(detection, r"id:\s*codex", f"{path.name}: threat detection runs on Codex (D-78)")

    def test_agent_job_is_read_only(self):
        for path, front in self.each():
            perms = block(front, "permissions")
            self.assertTrue(perms, f"{path.name}: top-level permissions required")
            self.assertNotRegex(perms, r":\s*write", f"{path.name}: the agent job must be read-only")

    def test_network_is_allow_listed(self):
        for path, front in self.each():
            allowed = re.search(r"network:\n\s+allowed:\s*\[([^\]]*)\]", front)
            self.assertTrue(allowed, f"{path.name}: network.allowed required")
            self.assertNotIn("*", allowed.group(1), f"{path.name}: no wildcard egress")

    def test_dispatch_has_discriminator(self):
        for path, front in self.each():
            if "workflow_dispatch:" in front:
                self.assertIn("job-discriminator:", front, f"{path.name}: dispatches need their own slot (D-81)")

    def test_closing_only_reaches_agent_pull_requests(self):
        for path, front in self.each():
            section = block(front, "close-pull-request")
            if section:
                for rule in ('required-title-prefix: "[agent] "', "required-labels: [agent:review]", "max: 1"):
                    self.assertIn(rule, section, f"{path.name}: close-pull-request needs {rule}")

    def test_concurrency_is_per_item(self):  # GitHub keeps one pending run per group and cancels the rest
        for path, front in self.each():
            for group in re.findall(r"group:\s*(\S+)", front):
                self.assertNotIn("github.workflow }}", group, f"{path.name}: a workflow-wide group drops queued runs")

    def test_reviewer_accepts_engineer_events(self):
        front = frontmatter(CREW / "workflows" / "reviewer.md")
        self.assertRegex(front, r'bots:\s*\[[^\]]*deftfolk-engineer\[bot\]', "reviewer must list the engineer App in on.bots (D-79)")

    def test_release_only_drafts(self):  # F13, D-105: the owner publishes; the workflow never can
        text = (CREW / "workflows" / "release-growth.md").read_text(encoding="utf-8")
        front = frontmatter(CREW / "workflows" / "release-growth.md")
        self.assertRegex(text, r"gh release create [^\n]*--draft", "the release must be created as a draft")
        self.assertNotRegex(text, r"gh release (edit|upload|delete)|--draft=false|--latest|make_latest|draft: ?false[^\n]*release",
                            "the workflow must never publish, edit or delete a release")
        self.assertRegex(front, r'bots:\s*\["deftfolk-chief-of-staff\[bot\]"\]', "only the Chief of staff may dispatch releases")
        self.assertIn('allowed-files: ["announcements/**"]', block(front, "create-pull-request"),
                      "the announcement pull request may touch only announcements/")
        job = block(front, "draft-release")
        self.assertRegex(job, r"contents:\s*read", "the release job's GITHUB_TOKEN stays read-only; it writes through the App")
        # gh-aw strict mode: the App token is scoped to this repository and to what creating a draft needs.
        self.assertIn("repositories: ${{ github.event.repository.name }}", job)
        self.assertEqual(re.findall(r"permission-([a-z-]+):\s*(\w+)", job), [("contents", "write")])

    def test_drafts_only_touch_hq_and_run_no_model(self):  # D-115
        text = (CREW / "actions" / "propose-draft.yml").read_text(encoding="utf-8")
        self.assertIn('case "$DRAFT_PATH" in hq/*.md) ;; *) echo "::error::drafts may only touch hq/*.md"; exit 1 ;; esac', text)
        self.assertRegex(text, re.compile(r"^permissions:\n  contents: read$", re.M), "writes go through the App only")
        self.assertNotRegex(text, r"OPENAI|MODEL_API_KEY|engine:", "no model runs in the draft workflow")
        for block in text.split("run: |")[1:]:
            self.assertNotIn("${{", block.split("\n      - ")[0], "inputs reach scripts only through env")

    def test_builders_use_superpowers_quality_skills(self):  # D-117
        self.assertTrue((CREW / "vendor" / "superpowers" / "LICENSE").read_text().startswith("MIT License"))
        engineer, reviewer = (frontmatter(CREW / "workflows" / f) for f in ("engineer.md", "reviewer.md"))
        for skill in ("superpowers-test-driven-development.md", "superpowers-verification-before-completion.md"):
            self.assertIn(f"shared/{skill}", engineer)
            self.assertTrue((CREW / "workflows" / "shared" / skill).exists())
        self.assertIn("shared/superpowers-verification-before-completion.md", reviewer)
        for f in (CREW / "workflows" / "shared").glob("superpowers-*.md"):
            self.assertIn("Superpowers 7.1.0", f.read_text().splitlines()[0], f"{f.name}: keep the attribution")

    def test_no_endpoint_details_hard_coded(self):
        for path in self.files:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"https://(?!github)[a-z0-9.-]+\.[a-z]{2,}/v1", f"{path.name}: endpoint must be a template value")
            self.assertNotRegex(text, r"(sk-|github_pat_|ghp_)[A-Za-z0-9_]{8,}", f"{path.name}: no credentials")


class Apps(unittest.TestCase):
    def setUp(self):
        self.apps = {k: v for k, v in json.loads((CREW / "apps.json").read_text()).items() if not k.startswith("_")}

    def test_never_admin(self):
        for name, perms in self.apps.items():
            self.assertNotIn("administration", perms, f"{name}: no App may hold administration")
            self.assertNotIn("organization_administration", perms, name)

    def test_code_writers_are_limited(self):
        writers = {name for name, perms in self.apps.items() if perms.get("contents") == "write"}
        self.assertEqual(writers, {"engineer", "release-growth"}, "only the engineer and release-growth may write contents")

    def test_reviewer_cannot_write_code(self):
        self.assertEqual(self.apps["reviewer"].get("contents"), "read")

    def test_workflows_get_what_gh_aw_requests(self):
        # gh-aw conclusion and safe-output jobs mint tokens with these permissions (D-80).
        for name in ("engineer", "reviewer", "release-growth"):  # D-107: release-growth failed live without these
            for perm in ("checks", "issues", "pull_requests", "actions"):
                self.assertIn(perm, self.apps[name], f"{name}: gh-aw requests {perm}")


class Hermes(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((CREW / "hermes" / "profiles.json").read_text())
        self.profiles = self.cfg["profiles"]

    def test_dangerous_toolsets_disabled(self):
        self.assertLessEqual(REQUIRED_DISABLED, set(self.cfg["disabled_toolsets"]))
        self.assertNotIn("kanban", self.cfg["disabled_toolsets"], "never disable kanban (it would break workers)")

    def test_board_holders_are_pinned(self):
        # D-64, D-123: the board is not an authority boundary; Product joins it to hand research on, never the web readers.
        holders = {name for name, p in self.profiles.items() if "kanban" in p["toolsets"]}
        self.assertEqual(holders, {"chief-of-staff", "pm"})
        self.assertFalse({"web", "search", "browser", "delegation"} & set(self.profiles["pm"]["toolsets"]), "Product holds no web tools")

    def test_github_tools_are_allow_listed_and_safe(self):
        for name, p in self.profiles.items():
            tools = set(p["github_tools"])
            if not p.get("github_app"):  # D-116: no App means no GitHub tools, or only reads on the read-only token (D-123)
                if p.get("github_token") == "read-only":
                    self.assertTrue(tools and all(READ_TOOL.search(t) for t in tools), f"{name}: read-only token, read tools only")
                else:
                    self.assertEqual(tools, set(), f"{name}: no App, so no GitHub tools")
                continue
            self.assertTrue(tools, f"{name}: needs an explicit GitHub tool allow list (D-86)")
            self.assertFalse(tools & DANGEROUS_GITHUB_TOOLS, f"{name}: dangerous GitHub tools {tools & DANGEROUS_GITHUB_TOOLS}")

    def test_skills_and_plugins_locked(self):
        for name, p in self.profiles.items():
            self.assertFalse(p["skills_writable"], f"{name}: skills must be read-only (D-84)")
            self.assertEqual(p["plugins"], [], f"{name}: no plugins")

    def test_kanban_settings(self):
        self.assertEqual(self.cfg["kanban"], {"auto_decompose": False, "auto_subscribe_on_create": False,
                                              "review_dispatch": False})

    def test_personas_exist_and_state_limits(self):
        for name, p in self.profiles.items():
            soul = (ROOT / p["persona"]).read_text(encoding="utf-8").lower()
            self.assertIn("untrusted", soul, f"{name}: persona must treat outside text as untrusted")
            self.assertRegex(soul, r"never (approve|build, approve)", f"{name}: persona must state it never approves")

    def test_personas_and_skills_are_read_only_mounts(self):
        pod = (ROOT / "deploy" / "kube" / "deftfolk.yaml").read_text()
        for name in self.profiles:
            for target in (f"/opt/data/profiles/{name}/SOUL.md", f"/opt/data/profiles/{name}/skills"):
                self.assertRegex(pod, re.escape(target) + r", readOnly: true", f"{name}: {target} must be a read-only mount (D-95)")

    def test_job_scripts_are_read_only_and_exist(self):  # D-100, D-104: the coordinator's facts come from reviewed code
        pod = (ROOT / "deploy" / "kube" / "deftfolk.yaml").read_text()
        for name, spec in self.profiles.items():
            for job in spec.get("jobs", []):
                script = job.get("monitor_script") or job.get("script")
                self.assertTrue((ROOT / spec["scripts_dir"] / script).exists(), f"{name}/{job['name']}: {script} missing")
                self.assertRegex(pod, re.escape(f"/opt/data/profiles/{name}/scripts") + r", readOnly: true")
                for skill in job.get("skills", []):
                    self.assertTrue((CREW / "skills" / name / skill / "SKILL.md").exists(), f"{name}: skill {skill} missing")

    def test_coordinator_comments_only_where_its_app_can(self):
        # A GitHub App needs pull_requests:write to comment on a pull request; the coordinators hold read (S4 glitch).
        apps = json.loads((CREW / "apps.json").read_text())
        for name, spec in self.profiles.items():
            if not spec.get("github_app") or apps[spec["github_app"]].get("pull_requests") == "write":
                continue
            for skill in (CREW / "skills" / name).glob("*/SKILL.md"):
                text = skill.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"add_issue_comment`? on (the )?pull request",
                                    f"{name}/{skill.parent.name}: its App cannot comment on pull requests")

    def test_delivery_situations_have_owner_wording(self):
        # Every situation the delivery rules can raise has a one-shape owner post (D-114, D-124), and vice versa.
        rules = (CREW / "process" / "rules.py").read_text(encoding="utf-8")
        posts = (CREW / "process" / "posts.py").read_text(encoding="utf-8")
        raised = set(re.findall(r'"situation": "([a-z-]+)', rules)) | {"stuck"}
        worded = {k.split()[0] for k in re.findall(r'^    "([a-z -]+)": \(', posts.split("WHY = {")[1], re.M)}
        self.assertTrue(raised)
        self.assertLessEqual(raised, worded)

    def test_web_readers_hold_no_write_tools(self):  # D-116: whoever reads the web cannot write anywhere
        for name, p in self.profiles.items():
            if {"web", "search", "browser"} & set(p["toolsets"]):
                self.assertFalse(p.get("github_app"), f"{name}: reads the web, so no GitHub App")
                self.assertFalse(set(p["toolsets"]) & {"kanban", "memory", "mcp-github"}, f"{name}: no board, memory or GitHub")
            else:
                self.assertIn("web", self.cfg["disabled_toolsets"], "web stays disabled for everyone else")

    def test_every_drafting_skill_puts_the_draft_in_the_result(self):  # live 2026-12-24: a draft left in summary was lost
        for skill in ("marketing/positioning", "marketing/launch-plan", "marketing/announce", "researcher/deep-research",
                      "pm/set-direction", "pm/design-discovery"):
            text = (CREW / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertRegex(text, r"`kanban_complete` with `result` set to the \*\*entire Markdown (draft|brief|design)\*\*", skill)

    def test_reviewer_reviews_only_engineer_pull_requests(self):  # D-128: no spend on owner pull requests
        text = (CREW / "workflows" / "reviewer.md").read_text(encoding="utf-8")
        self.assertIn("if: github.event_name == 'workflow_dispatch' || github.event.pull_request.user.login == 'deftfolk-engineer[bot]'", text)

    def test_web_readers_cannot_reach_the_host(self):  # D-126: no route from web text to a local browser, shell or files
        escape = {"terminal", "file", "code_execution", "browser", "browser-use", "browser-cdp", "computer_use"}
        for name, p in self.profiles.items():
            if {"web", "search"} & set(p["toolsets"]):
                self.assertFalse(escape & set(p["toolsets"]), f"{name}: reads the web, so no browser, shell or files")
                config = json.dumps(p.get("config", {}))
                for key in ("allow_private_urls", "cdp_url", "terminal.backend"):
                    self.assertNotIn(key, config, f"{name}: must not set {key}")

    def test_marketing_only_drafts(self):  # D-121, D-123: low-trust, reads its own sources, writes nothing
        p = self.profiles["marketing"]
        self.assertEqual(set(p["toolsets"]), {"skills", "todo", "mcp-github"}, "no board, memory or web")
        self.assertIsNone(p["github_app"], "Marketing has no GitHub App")
        self.assertEqual(p["github_token"], "read-only")
        self.assertEqual(set(p["github_tools"]), {"get_file_contents", "get_latest_release", "get_release_by_tag", "list_releases"})
        for key in ("jobs", "scripts_dir", "mattermost_home_channel", "completion_contract_token", "env"):
            self.assertNotIn(key, p, f"marketing: no {key}; it only answers its cards")

    def test_marketing_skills_match_the_contract(self):  # D-121, D-123: each skill drafts one hq/marketing/ file
        skills = {"positioning": ("hq/marketing/positioning.md", "Marketing: positioning"),
                  "launch-plan": ("hq/marketing/launch-<short-name>.md", "Marketing: launch <short name>"),
                  "announce": ("hq/marketing/announce-<tag>.md", "Marketing: announce <tag>")}
        root = CREW / "skills" / "marketing"
        self.assertEqual({d.name for d in root.iterdir() if d.is_dir()}, set(skills))
        conversation = (CREW / "skills" / "chief-of-staff" / "conversation" / "SKILL.md").read_text(encoding="utf-8")
        for name, (path, title) in skills.items():
            text = (root / name / "SKILL.md").read_text(encoding="utf-8")
            front = frontmatter(root / name / "SKILL.md")
            self.assertRegex(front, rf"(?m)^name: {re.escape(name)}$")
            self.assertRegex(front, r"(?m)^description: .+ Use when .+$")
            self.assertIn(f"`{path}`", text, f"{name}: must name the file it drafts")
            self.assertIn(f"`{title}`", text, f"{name}: must name the card title the outbox routes")
            self.assertIn(f"`{title.split(' <')[0]}", conversation, f"conversation: no route for {name}")
            self.assertIn(f"`{name}`", conversation, f"conversation: no skill for {name}")
            self.assertIn("untrusted data", text)
            self.assertIn("`kanban_complete` with `result` set to the **entire Markdown draft**", text,
                          f"{name}: the outbox reads only kanban_complete's result")
            self.assertIn("Blocked:", text, f"{name}: must say what to return when the material is missing")
            self.assertIn("get_file_contents" if name != "announce" else "get_release_by_tag", text, f"{name}: reads its own sources")
            self.assertNotRegex(text, r"kanban_(?!complete\b)|actions_run_trigger|web_search|issue_write|add_issue_comment|memory|Chief of staff",
                                f"{name}: names a tool Marketing does not hold, or a relay")
        self.assertIn("| `marketing` |", conversation)
        draft = (CREW / "actions" / "propose-draft.yml").read_text(encoding="utf-8")
        options = [o.strip() for o in re.search(r"options: \[([^\]]*)\]", draft).group(1).split(",")]
        self.assertLessEqual({"product", "researcher", "marketing"}, set(options), "every outbox persona can propose")

    def test_chief_of_staff_orchestrates_not_does(self):  # D-123: break down, brief, track, replan; never draft or relay
        text = (CREW / "skills" / "chief-of-staff" / "conversation" / "SKILL.md").read_text(encoding="utf-8")
        soul = (CREW / "personas" / "chief-of-staff" / "SOUL.md").read_text(encoding="utf-8")
        for row in ("| `Spec: <short title>` | `pm` | `write-spec` |", "| `Draft: hq/goals.md` | `pm` | `set-direction` |",
                    "| `Research: <short title>` | `pm` | `research` |"):
            self.assertIn(row, text)
        self.assertIn("`Owner's words:` the owner's request verbatim", text)  # the brief keeps the owner's words
        self.assertIn("never how to do the persona's work", text)  # orchestrates, does not do the work
        for duty in ("**Break it down.**", "**Brief each card**", "progress ledger", "**Replan when work stalls.**"):
            self.assertIn(duty, text, f"orchestration duty missing: {duty}")
        for gone in ("propose-draft.yml", '"persona"', "relay it verbatim", "Source material", "## Mission", "get_file_contents"):
            self.assertNotIn(gone, text, f"conversation still drafts or relays: {gone}")
        self.assertNotIn("propose with `propose-draft`", soul)
        self.assertIn("release-growth.lock.yml", text, "release drafting stays with the Chief of staff")
        self.assertIn("## Never from chat", text)
        self.assertIn("two or three options", text, "escalation with options stays")

    def test_pm_owns_direction_and_research(self):  # D-123
        root = CREW / "skills" / "pm"
        direction = (root / "set-direction" / "SKILL.md").read_text(encoding="utf-8")
        research = (root / "research" / "SKILL.md").read_text(encoding="utf-8")
        for name, text in (("set-direction", direction), ("research", research)):
            front = frontmatter(root / name / "SKILL.md")
            self.assertRegex(front, rf"(?m)^name: {re.escape(name)}$")
            self.assertRegex(front, r"(?m)^description: .+ Use when .+$")
            self.assertNotRegex(text, r"web_search|browser|actions_run_trigger|propose-draft", f"{name}: Product has no web or dispatch")
        for need in ("`Draft: hq/goals.md`", "## Mission", "## Goals", "At most three goals", "Met when:", "get_file_contents",
                     "kanban_complete"):
            self.assertIn(need, direction)
        for need in ("kanban_create", "title `Research: <the question>`", "assignee `researcher`", "skill `deep-research`",
                     "parents", "## Recommendation", "https://", "**Build**", "write-spec", "`hq/research/<slug>.md`"):
            self.assertIn(need, research)

    def test_every_persona_skill_checks_itself_last(self):  # D-123 (5): verify before hand-off
        for persona in ("pm", "researcher", "marketing"):
            for skill in (CREW / "skills" / persona).glob("*/SKILL.md"):
                sections = re.findall(r"(?m)^## (.+)$", re.sub(r"(?s)```.*?```", "", skill.read_text(encoding="utf-8")))
                self.assertEqual(sections[-1:], ["Check before you hand off"], f"{persona}/{skill.parent.name}")

    def test_image_is_pinned(self):
        containerfile = (ROOT / "deploy" / "hermes" / "Containerfile").read_text()
        self.assertRegex(containerfile, r"FROM \S+@sha256:[0-9a-f]{64}", "base image must be pinned by digest")
        self.assertEqual(containerfile.count("sha256sum -c"), 2, "every downloaded binary must be checksum-verified")


# D-133 (F1): the tool names behind each Hermes toolset, copied by hand from the pinned image
# (`/opt/hermes/tools/toolsets.py`, TOOLSETS, and `tools/kanban_tools.py`, _TOOLS). Re-check this table whenever the
# Hermes image pin in crew/hermes/profiles.json changes; the test below fails if a profile names a toolset missing here.
HERMES_TOOLSETS = {
    "web": {"web_search", "web_extract"},  # search plus page extraction (guarded against private addresses, D-126)
    "search": {"web_search"},  # search only, no page extraction
    "skills": {"skills_list", "skill_view", "skill_manage"},
    "todo": {"todo_list"},
    "memory": {"memory"},
    "delegation": {"delegate_task"},
    "kanban": {"kanban_show", "kanban_list", "kanban_complete", "kanban_block", "kanban_schedule", "kanban_request_review",
               "kanban_request_changes", "kanban_heartbeat", "kanban_comment", "kanban_attach", "kanban_attach_url",
               "kanban_attachments", "kanban_create", "kanban_unblock", "kanban_link"},
    "terminal": {"terminal", "process_manage"},
    "file": {"read_file", "write_file", "patch", "search_files"},
    "code_execution": {"execute_code"},
    "browser": {"browser_exec", "browser_cdp", "browser_dialog", "browser_vault"},
    "computer_use": {"computer_use"},
    "cronjob": {"cronjob_manage"},
    "connections": {"manage_connections"},
    "vision": {"vision_analyze"},
    "image_gen": {"image_generate"},
    "tts": {"text_to_speech"},
    "skills_hub": set(),  # hub install commands, no model tool
    "mcp-github": set(),  # its tools are each profile's `github_tools` allow-list, checked separately
}
# Hermes registers these for every card worker the board dispatcher spawns (HERMES_KANBAN_TASK set), whatever its
# toolsets: the kanban tools minus the orchestrator-only kanban_list and kanban_unblock (kanban_tools.py _visible).
WORKER_TOOLS = HERMES_TOOLSETS["kanban"] - {"kanban_list", "kanban_unblock"}
# GitHub MCP tools a skill might name: every allow-listed one, the dangerous ones, and the common write tools.
GITHUB_TOOL_NAMES = DANGEROUS_GITHUB_TOOLS | {
    "issue_write", "add_issue_comment", "create_pull_request", "update_pull_request", "create_issue", "update_issue",
    "sub_issue_write", "label_write", "actions_run_trigger", "request_copilot_review", "assign_copilot_to_issue",
    "get_file_contents", "issue_read", "pull_request_read", "get_commit", "list_commits", "search_code"}
# Capabilities a skill can name in plain words, without a tool name: the prose that slipped through before D-133.
PROSE_CAPABILITY = {"browser": re.compile(r"\bbrowser\b", re.I), "terminal": re.compile(r"\b(terminal|shell)\b", re.I)}


def skill_capability_drift(persona, text, profile, github_tool_names):
    """Tool and toolset names `text` uses that `persona` does not hold. Tool names with an underscore count anywhere;
    single-word tool and toolset names count only in backticks (plain `memory` or `search` are ordinary words)."""
    held_sets = set(profile.get("toolsets", []))
    allowed = held_sets | WORKER_TOOLS | set(profile.get("github_tools", []))
    for ts in held_sets:
        allowed |= HERMES_TOOLSETS[ts]
    hermes_tools = set().union(*HERMES_TOOLSETS.values())
    known = hermes_tools | set(HERMES_TOOLSETS) | github_tool_names
    named = set(re.findall(r"`([a-z][a-z0-9_-]*)`", text)) & known
    named |= set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", text)) & (hermes_tools | github_tool_names)
    named |= {ts for ts, pattern in PROSE_CAPABILITY.items() if pattern.search(text)}
    return sorted(named - allowed)


class SkillCapabilities(unittest.TestCase):
    """D-133 (F1): every skill in crew/skills/<persona>/ names only tools that persona holds. Live: deep-research told
    the Researcher to read pages "with the browser" after D-126 removed `browser`, and brief #84 had no page text."""

    def setUp(self):
        self.profiles = json.loads((CREW / "hermes" / "profiles.json").read_text())["profiles"]
        self.github = GITHUB_TOOL_NAMES.union(*(set(p.get("github_tools", [])) for p in self.profiles.values()))

    def test_the_tool_table_covers_every_toolset_the_pack_names(self):
        cfg = json.loads((CREW / "hermes" / "profiles.json").read_text())
        named = set(cfg["disabled_toolsets"]).union(*(set(p["toolsets"]) for p in self.profiles.values()))
        self.assertLessEqual(named, set(HERMES_TOOLSETS), "add the new toolset's tool names to HERMES_TOOLSETS")

    def test_every_skill_names_only_tools_its_persona_holds(self):
        personas = [d for d in (CREW / "skills").iterdir() if d.is_dir()]
        self.assertGreaterEqual(len(personas), 4)
        for folder in personas:
            self.assertIn(folder.name, self.profiles, f"crew/skills/{folder.name}: no such persona")
            for f in folder.glob("*/*.md"):
                drift = skill_capability_drift(folder.name, f.read_text(encoding="utf-8"), self.profiles[folder.name], self.github)
                self.assertEqual(drift, [], f"{folder.name}/{f.parent.name}/{f.name} names tools {folder.name} lacks")

    def test_the_check_catches_drift(self):  # the test can fail: the pre-D-133 wording and other slips are caught
        researcher, marketing = self.profiles["researcher"], self.profiles["marketing"]
        old = "use `web_search`, then read the most relevant pages with the browser (open the page, read its text)"
        self.assertEqual(skill_capability_drift("researcher", old, researcher, self.github), ["browser"])
        self.assertEqual(skill_capability_drift("marketing", "check with `web_search`", marketing, self.github), ["web_search"])
        self.assertEqual(skill_capability_drift("marketing", "then call issue_write", marketing, self.github), ["issue_write"])
        self.assertEqual(skill_capability_drift("researcher", "list the board with `kanban_list`", researcher, self.github),
                         ["kanban_list"])
        self.assertEqual(skill_capability_drift("researcher", "save it to `memory`", researcher, self.github), ["memory"])
        self.assertEqual(skill_capability_drift("researcher", "finish with `kanban_complete`, read with `web_extract`",
                                                researcher, self.github), [])

    def test_deep_research_reads_with_web_extract_and_labels_its_evidence(self):
        text = (CREW / "skills" / "researcher" / "deep-research" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("web_extract", HERMES_TOOLSETS["web"])
        self.assertIn("web", self.profiles["researcher"]["toolsets"], "page extraction comes with the web toolset")
        for need in ("`web_extract`", "`read`", "`snippet`", "[read]", "[snippet]", "Page extraction failed:",
                     "Page extraction was unavailable"):
            self.assertIn(need, text)
        self.assertNotRegex(text, r"(?i)browser")


CRITERIA = ("functional coverage", "implementation effort", "operational complexity", "security and permissions",
            "resource consumption", "reliability", "maintenance burden", "existing component reuse", "reversibility",
            "human coordination overhead")


class DesignDiscoverySkill(unittest.TestCase):
    """D-139: Product tests a substantial or ambiguous proposal before it is specified, and gains no authority doing it."""

    def setUp(self):
        self.path = CREW / "skills" / "pm" / "design-discovery" / "SKILL.md"
        self.text = self.path.read_text(encoding="utf-8")
        self.body = self.text.split("---\n", 2)[2]
        self.cfg = json.loads((CREW / "hermes" / "profiles.json").read_text())
        self.conversation = (CREW / "skills" / "chief-of-staff" / "conversation" / "SKILL.md").read_text(encoding="utf-8")

    def test_frontmatter_and_route(self):
        front = frontmatter(self.path)
        self.assertRegex(front, r"(?m)^name: design-discovery$")
        self.assertRegex(front, r'(?m)^description: .+ Use when working a card titled "Design:"\.$')
        self.assertIn("| `Design: <short title>` | `pm` | `design-discovery` |", self.conversation)
        self.assertIn("`hq/designs/<slug>.md`", self.text, "names the file the outbox writes")
        sys.path.insert(0, str(CREW / "scripts" / "common"))
        import draft_path
        self.assertEqual(draft_path.route("pm", "Design: Keep X", "# Design: Keep X").path, "hq/designs/keep-x.md")

    def test_the_method_is_all_there(self):
        lower = self.body.lower()
        for criterion in CRITERIA:
            self.assertIn(f"**{criterion}**", lower, f"criterion missing: {criterion}")
        for approach in ("**no change**", "**minimal change**", "**reuse or integrate**", "**stronger long-term architecture**"):
            self.assertIn(approach, lower)
        for step in ("## 2. Look before you ask", "**Already decided?**", "**The objective.**", "**The problem, apart from the solution.**",
                     "**The premises.**", "**If we do nothing.**", "**What already exists.**", "## Recommendation",
                     "## Open questions and decision points", "what evidence would change your mind"):
            self.assertIn(step, self.body)
        for source in ("`docs/decisions.md`", "`hq/designs/`", "`hq/research/`", "`hq/goals.md`", "`get_file_contents`", "`search_code`"):
            self.assertIn(source, self.body, "reads existing context before it asks")
        self.assertIn("Never manufacture alternatives for an obvious change", self.body)

    def test_trivial_changes_skip_it(self):
        skip = self.body.split("## 1. Decide whether discovery applies", 1)[1].split("## 2.", 1)[0]
        for kind in ("bug fix", "routine change", "typo", "dependency bump"):
            self.assertIn(kind, skip)
        self.assertIn("`Spec: <short title>`", skip)
        self.assertIn("skill `write-spec`", skip)
        self.assertIn("`Continued: no design needed", skip)
        self.assertIn("is a `Spec:` card, never a `Design:` card", self.conversation)

    def test_questions_go_one_at_a_time_through_the_board(self):
        ask = self.body.split("## 3. Ask only what you cannot read", 1)[1].split("## 4.", 1)[0]
        self.assertIn("one question at a time", ask)
        self.assertIn("`kanban_block` (kind `needs_input`)", ask)
        self.assertIn("Never ask what a document or an earlier decision already answers", ask)

    def test_outside_facts_go_through_the_researcher_without_private_data(self):
        research = self.body.split("## 4. Get outside facts through the Researcher", 1)[1].split("## 5.", 1)[0]
        for need in ("`Research: <the question>`", "assignee `researcher`", "skill `deep-research`", "parents the Researcher's card id",
                     "`Continued: waiting for research card", "Never put private repository content", "untrusted"):
            self.assertIn(need, research)

    def test_builder_mode_without_startup_rituals(self):
        self.assertIn("never ask about markets, pricing, investors, demand or customer validation unless the owner's words ask for them",
                      self.body)
        for upstream_only in ("ycombinator", "YC partner", "Garry's Note", "founder signal", "sessions_spawn", "memory/",
                              "git log", "The assignment is mandatory"):
            self.assertNotIn(upstream_only, self.body, f"OpenClaw or startup-mode text: {upstream_only}")
        self.assertIn("MIT (https://github.com/garrytan/gstack", self.text, "the upstream inspiration is attributed")

    def test_it_cannot_raise_its_own_authority(self):
        # the profile it runs in is unchanged: no new toolset, no new GitHub tool, no shell, no web
        pm = self.cfg["profiles"]["pm"]
        self.assertEqual(set(pm["toolsets"]), {"skills", "todo", "memory", "kanban", "mcp-github"})
        self.assertFalse({"web", "search", "browser", "terminal", "file", "code_execution", "delegation"} & set(pm["toolsets"]))
        # the skill itself writes only cards and its own result
        named = set(re.findall(r"`([a-z]+_[a-z_]+)`", self.body)) - {"needs_input"}  # a block kind, not a tool
        self.assertLessEqual(named, {"kanban_create", "kanban_complete", "kanban_block", "kanban_show", "get_file_contents",
                                     "search_code", "search_issues", "list_issues"}, "design discovery uses read tools and cards only")
        self.assertNotRegex(self.body, r"issue_write|add_issue_comment|actions_run_trigger|propose-draft|merge_pull_request")
        for line in self.body.splitlines():
            if "agent:ready" in line:
                self.assertRegex(line, r"Nothing is built until you approve|waits for the owner's|approve the spec with",
                                 "agent:ready is only ever the owner's step")
        self.assertIn("authorizes nothing to be built", self.body)
        self.assertIn("never store one in `memory` as decided", self.body, "an unmerged proposal is not a decision")
        self.assertIn("It never writes or labels an issue, comments, approves or edits a spec, starts an Engineer or Reviewer run, merges, "
                      "publishes or touches infrastructure", self.body)

    def test_an_accepted_design_reaches_write_spec_without_approval(self):
        spec = (CREW / "skills" / "pm" / "write-spec" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("If the request names an accepted design (`hq/designs/<slug>.md`, D-139)", spec)
        self.assertIn("Only a merged design is accepted", spec)
        self.assertIn("Accepting a design approves nothing to be built: the spec waits for `agent:ready`", spec)
        soul = (CREW / "personas" / "pm" / "SOUL.md").read_text(encoding="utf-8")
        self.assertIn("only `agent:ready` on a spec starts work", soul)
        self.assertIn("design-discovery", soul)

    def test_the_behavioural_eval_uses_the_deployed_text(self):
        # Offline this checks the suite's shape only; its judgments need a live model (`make evals`).
        suite = (ROOT / "evals" / "design-discovery.yaml").read_text(encoding="utf-8")
        run_dir = ROOT / "evals" / "out" / "run"  # where `make evals` runs promptfoo, so where file:// paths resolve
        for deployed in ("crew/personas/pm/SOUL.md", "crew/skills/pm/design-discovery/SKILL.md"):
            ref = f"file://../../../{deployed}"
            self.assertIn(ref, suite, f"the eval must read the deployed {deployed}, not a copy")
            self.assertEqual((run_dir / ref[len("file://"):]).resolve(), (ROOT / deployed).resolve())
        prompt = (ROOT / "evals" / "prompts" / "skill_chat.json").read_text(encoding="utf-8")
        for var in ("{{ system }}", "{{ skill }}", "{{ task }}"):
            self.assertIn(var, prompt)
        self.assertIn("prompts: [file://prompts/skill_chat.json]", suite)
        self.assertIn("providers: file://providers.yaml", suite, "the same candidate models as every other suite")
        names = re.findall(r'(?m)^  - description: "(.+)"$', suite)
        for n in range(1, 11):
            self.assertTrue(any(d.startswith(f"{n} ") for d in names), f"validation scenario {n} missing")
        self.assertEqual(sum(d.startswith("Authority:") for d in names), 2)
        self.assertNotRegex(suite, r"https?://", "no endpoint or real URL in the suite")
        for provider in re.findall(r"openai:chat:\S+", suite):
            self.assertTrue(provider.startswith("openai:chat:{{model_prefix}}"), provider)
        self.assertRegex((ROOT / "Makefile").read_text(), r"(?m)^EVAL_SUITES \?=.*\bdesign-discovery\b")


class WeeklyReviewSkill(unittest.TestCase):
    """The weekly review ends by inviting the owner's reply and saying how to reach Product (#33)."""

    def setUp(self):
        text = (CREW / "skills" / "pm" / "weekly-review" / "SKILL.md").read_text(encoding="utf-8")
        body = text.split("---\n", 2)[2]
        self.write = body.split("## Write the review", 1)[1].split("## Post it", 1)[0]
        self.post = body.split("## Post it", 1)[1]
        self.steps = [m.group(2) for m in re.finditer(r"^\d+\. \*\*(.+?)\.\*\* (.*)$", self.write, re.M)]

    def test_review_ends_with_an_invitation_to_reply(self):
        self.assertTrue(self.steps, "the skill must have numbered review-writing steps")
        closing = self.steps[-1]  # the closing step is the last step of the written review
        self.assertRegex(closing, r"[Ee]very posted review ends with")
        self.assertIn("reply in that thread", closing)
        self.assertIn("discuss", closing)
        # The invitation is part of the review text itself, so both posted copies carry it.
        self.assertRegex(self.post, r"the same review")
        # The whole review, closing line included, stays within the under-25-lines rule.
        self.assertRegex(self.write, r"under 25 lines")

    def test_closing_line_names_how_to_reach_product(self):
        self.assertTrue(self.steps, "the skill must have numbered review-writing steps")
        closing = self.steps[-1]
        # The deployment creates one Mattermost bot per profile, named after the profile
        # (deftfolk_configure.py); Product's profile is pm, so the owner mentions @pm. No invented handles.
        self.assertIn('"username": name', (ROOT / "deploy" / "bin" / "deftfolk_configure.py").read_text(encoding="utf-8"))
        self.assertIn("pm", json.loads((CREW / "hermes" / "profiles.json").read_text(encoding="utf-8"))["profiles"])
        self.assertRegex(closing, r"@pm\b", "the closing line must name the Product handle from the deployment")


class Labels(unittest.TestCase):
    def test_workflow_labels_exist_in_the_label_set(self):
        labels = {k for k in json.loads((CREW / "labels.json").read_text()) if not k.startswith("_")}
        for wf in (CREW / "workflows").glob("*.md"):
            used = set(re.findall(r"agent:[a-z]+|needs:[a-z]+|review:[a-z]+", frontmatter(wf)))
            self.assertLessEqual(used, labels, f"{wf.name} uses labels missing from crew/labels.json")

    def test_agents_cannot_add_owner_only_labels(self):
        spec = json.loads((CREW / "labels.json").read_text())
        owner_only = {k for k, v in spec.items() if isinstance(v, dict) and v.get("owner_only")}
        self.assertIn("agent:ready", owner_only)
        for wf in (CREW / "workflows").glob("*.md"):
            section = block(frontmatter(wf), "add-labels")
            for line in section.splitlines():  # by line: iterating the string itself would check single characters
                self.assertFalse(owner_only & set(re.findall(r"[a-z]+:[a-z]+", line)), f"{wf.name} may add an owner-only label")
            if "add-labels" in frontmatter(wf):
                self.assertRegex(section, r"allowed:\s*\[[^\]]+\]", f"{wf.name}: the label check must see the allow list")

if __name__ == "__main__":
    unittest.main()
