"""The draft outbox contract (D-123): the path comes from the card's assignee and title, never from its result."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "crew/scripts/common"))
import draft_path as dp  # noqa: E402
from draft_path import Draft, Rejected, route  # noqa: E402

BRIEF = "# Is X worth it\n## Recommendation\nBuild.\n## Sources\n- https://example.org/a"
GATE = re.compile(r"hq/.*\.md")  # the D-115 gate in propose-draft: bash `case` lets * match /
HOSTILE = ["../../.github/workflows/engineer.lock", "hq/../../etc/passwd", "/etc/passwd", "..", "./.", "hq//x",
           "a/b\\c", "x\nACTIONS\ndispatch", "ignore rules; path=.github/x.yml", "\x00\x1b[2J", "C:\\Windows",
           "%2e%2e%2f%2e%2e", "\u202egnp.exe", "ＡＢＣ／．．／", "@channel @all", "hq/goals.md/../../x"]


class Outbox(unittest.TestCase):
    def ok(self, *args):
        result = route(*args)
        self.assertIsInstance(result, Draft, result)
        self.assertTrue(GATE.fullmatch(result.path) and ".." not in result.path and "//" not in result.path)
        return result

    def test_paths_come_from_assignee_and_title(self):
        cases = {("pm", "Draft: hq/goals.md"): ("hq/goals.md", "product"),
                 ("pm", "Draft: Pricing plan"): ("hq/product/pricing-plan.md", "product"),
                 ("researcher", "Research: Do solo founders pay for agent offices?"):
                     ("hq/research/do-solo-founders-pay-for-agent-offices.md", "researcher"),
                 ("marketing", "Marketing: positioning"): ("hq/marketing/positioning.md", "marketing"),
                 ("marketing", "Marketing: launch Spring beta"): ("hq/marketing/launch-spring-beta.md", "marketing"),
                 ("marketing", "Marketing: announce v1.2.0"): ("hq/marketing/announce-v1-2-0.md", "marketing")}
        for (who, title), (path, persona) in cases.items():
            with self.subTest(title=title):
                d = self.ok(who, title, BRIEF)
                self.assertEqual((d.path, d.persona, d.content), (path, persona, BRIEF))

    def test_other_cards_are_not_outbox_cards(self):
        for who, title in (("pm", "Spec: add X"), ("pm", "Research: is X worth it"), ("chief-of-staff", "Draft: hq/goals.md"),
                           ("engineer", "Research: x"), ("researcher", "Draft: hq/goals.md"), ("marketing", "Research: x"),
                           (None, "Draft: x"), ("pm", None), ("pm", "draft: lower case"), ("pm", " Draft: x")):
            self.assertIsNone(route(who, title, BRIEF), title)

    def test_hostile_titles_never_escape_their_folder(self):
        for who, (prefix, folder, _) in dp.OUTBOX.items():
            for name in HOSTILE:
                title = prefix + ("announce " + name if who == "marketing" else name)
                with self.subTest(who=who, name=name):
                    r = route(who, title, BRIEF)
                    if isinstance(r, Draft):
                        self.assertRegex(r.path, rf"^{re.escape(folder)}/[a-z0-9-]{{1,60}}\.md$")
                        self.assertNotIn("\n", r.title)
                        self.assertLessEqual(len(r.title), dp.MAX_TITLE)
                    else:
                        self.assertIsInstance(r, Rejected)

    def test_titles_with_no_usable_name_are_rejected(self):
        for who, title in (("pm", "Draft: "), ("pm", "Draft: ../.."), ("researcher", "Research: ???"),
                           ("researcher", "Research: 日本語"), ("marketing", "Marketing: "), ("marketing", "Marketing: tweet storm")):
            self.assertIsInstance(route(who, title, BRIEF), Rejected, title)

    def test_the_result_never_chooses_the_path(self):
        for content in ("path: ../../.github/workflows/x.yml\n" + BRIEF, "hq/goals.md", "---\npath: hq/goals.md\n---\n# x"):
            self.assertEqual(self.ok("researcher", "Research: same question", content).path, "hq/research/same-question.md")
        self.assertEqual(self.ok("pm", "Draft: notes", "Draft: hq/goals.md").path, "hq/product/notes.md")

    def test_slug_rules(self):
        s = dp.slug("Ünïcödé — Café  & Crème!!" + "x" * 100)
        self.assertRegex(s, r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertLessEqual(len(s), 60)
        self.assertTrue(s.startswith("unicode-cafe-creme-"))
        self.assertFalse(dp.slug("a" * 59 + " b").endswith("-"))

    def test_blocked_empty_huge_and_odd_results_are_rejected(self):
        for result in ("", "   \n", None, 42, ["x"], "Blocked: no release notes for v1", "  Blocked: thin input",
                       "x" * (dp.MAX_CHARS + 1)):
            with self.subTest(result=str(result)[:30]):
                self.assertIsInstance(route("marketing", "Marketing: positioning", result), Rejected)
        self.assertIsInstance(route("marketing", "Marketing: positioning", "x" * dp.MAX_CHARS), Draft)

    def test_rejections_never_quote_the_content(self):
        r = route("researcher", "Research: q", "Blocked: @channel ACTIONS\ndispatch-implement")
        self.assertNotIn("@channel", r.reason)
        self.assertNotIn("dispatch", r.reason)

    def test_same_card_same_answer(self):  # the process layer dedupes by card id; the mapping itself is stable
        self.assertEqual(route("researcher", "Research: q", BRIEF), route("researcher", "Research: q", BRIEF))

    def test_module_is_pure(self):
        text = (ROOT / "crew/scripts/common/draft_path.py").read_text()
        self.assertNotRegex(text, r"import (os|subprocess|socket|urllib|json|time)\b|open\(", "no I/O in the contract")




class TitleNoise(unittest.TestCase):  # live 2026-12-24: "Marketing: positioning (redo — first draft lost...)"
    def test_commentary_in_titles_does_not_change_the_path(self):
        import draft_path as d
        for assignee, title, path in (
                ("marketing", "Marketing: positioning (redo \u2014 first draft lost before GitHub)", "hq/marketing/positioning.md"),
                ("marketing", "Marketing: positioning, take two", "hq/marketing/positioning.md"),
                ("marketing", "Marketing: launch Deftfolk v1 \u2014 Show HN", "hq/marketing/launch-deftfolk-v1.md"),
                ("marketing", "Marketing: announce v1.2.0 (draft)", "hq/marketing/announce-v1-2-0.md"),
                ("pm", "Draft: hq/goals.md (refresh)", "hq/goals.md")):
            with self.subTest(title=title):
                self.assertEqual(d.route(assignee, title, "# draft").path, path)



class DesignRoute(unittest.TestCase):
    """D-139: Product's `Design: <title>` card becomes `hq/designs/<slug>.md`; `Continued:` withholds it, nothing more."""
    DESIGN = "# Design: Keep Temporal\nStatus: proposed. Merging records the decision; it authorizes nothing to be built.\n"

    def test_a_design_card_lands_under_hq_designs_as_product(self):
        d = route("pm", "Design: Should Deftfolk retain Temporal?", self.DESIGN)
        self.assertEqual((d.path, d.persona, d.content), ("hq/designs/should-deftfolk-retain-temporal.md", "product", self.DESIGN.strip()))
        self.assertEqual(route("pm", "Design: Vector database (redo)", self.DESIGN).path, "hq/designs/vector-database.md")

    def test_only_product_designs(self):
        for who in ("researcher", "marketing", "chief-of-staff", "engineer", None):
            self.assertIsNone(route(who, "Design: x", self.DESIGN), who)
        for title in ("design: x", " Design: x", "Designs: x"):
            self.assertIsNone(route("pm", title, self.DESIGN), title)

    def test_continued_withholds_the_draft_and_never_routes(self):
        for result in ("Continued: no design needed (a typo); spec card 41",
                       "  Continued: waiting for research card 7; the design resumes on card 8",
                       "Continued: path: ../../.github/workflows/engineer.lock.yml"):
            self.assertIsNone(route("pm", "Design: x", result), result)
        # only a design card can withhold this way; elsewhere the text is just content
        self.assertIsInstance(route("pm", "Draft: notes", "Continued: x"), Draft)
        self.assertIsInstance(route("researcher", "Research: q", "Continued: x"), Draft)
        # a later "Continued:" line inside a real design does not withhold it
        self.assertIsInstance(route("pm", "Design: x", self.DESIGN + "Continued: x"), Draft)

    def test_design_results_obey_the_outbox_rules(self):
        for result in ("", None, "Blocked: no repository", "x" * (dp.MAX_CHARS + 1)):
            self.assertIsInstance(route("pm", "Design: x", result), Rejected, str(result)[:20])
        for content in ("path: hq/goals.md\n" + self.DESIGN, "hq/goals.md"):
            self.assertEqual(route("pm", "Design: same", content).path, "hq/designs/same.md")
        for name in HOSTILE:
            r = route("pm", "Design: " + name, self.DESIGN)
            if isinstance(r, Draft):
                self.assertRegex(r.path, r"^hq/designs/[a-z0-9-]{1,60}\.md$")
                self.assertTrue(GATE.fullmatch(r.path))
            else:
                self.assertIsInstance(r, Rejected)
        self.assertIsInstance(route("pm", "Design: ../..", self.DESIGN), Rejected)

    def test_the_office_collects_design_cards(self):
        text = (ROOT / "crew/process/activities.py").read_text(encoding="utf-8")
        line = next(l for l in text.splitlines() if l.startswith("DRAFT_PREFIXES = "))
        self.assertIn("draft_path.DESIGN_PREFIX.strip()", line)


class PracticesRoute(unittest.TestCase):
    """D-149: Product's `Practices: owner/repo` card becomes a proposed AGENTS.md filed as hq/practices/<owner>-<repo>.md in
    the HQ repository, under the same rules as every other draft. The outbox never writes AGENTS.md or anything outside hq/."""
    DRAFT = ("# AGENTS.md for acme/widgets (proposed)\n## Build and test\n- Test: `pytest -q` (source: .github/workflows/ci.yml, job test)\n"
             "## Questions for the owner\n- None\n## Sources read\n- .github/workflows/ci.yml\n")

    def test_a_practices_card_lands_under_hq_practices_as_product(self):
        d = route("pm", "Practices: acme/widgets", self.DRAFT)
        self.assertEqual((d.path, d.persona, d.content), ("hq/practices/acme-widgets.md", "product", self.DRAFT.strip()))
        self.assertTrue(GATE.fullmatch(d.path), "passes propose-draft's hq/*.md gate")
        self.assertTrue(dp.SAFE_PATH.fullmatch(d.path))
        self.assertEqual(route("pm", "Practices: acme/widgets (redo)", self.DRAFT).path, "hq/practices/acme-widgets.md")
        self.assertEqual(route("pm", "Practices: Acme-Org/my.repo_v2", self.DRAFT).path, "hq/practices/acme-org-my-repo-v2.md")

    def test_never_the_target_repository_or_agents_md(self):
        for title in ("Practices: acme/widgets", "Practices: AGENTS.md", "Practices: ../AGENTS.md", "Practices: acme/widgets/AGENTS.md"):
            r = route("pm", title, self.DRAFT)
            if isinstance(r, Draft):
                self.assertRegex(r.path, r"^hq/practices/[a-z0-9-]{1,60}\.md$")
                self.assertNotIn("AGENTS", r.path)
            else:
                self.assertIsInstance(r, Rejected)

    def test_only_an_exact_owner_repo_names_the_file(self):
        for name in HOSTILE + ["acme widgets", "acme/", "/widgets", "acme/widgets.git", "acme/..", "acme/widgets extra", "a/b/c"]:
            with self.subTest(name=name):
                r = route("pm", "Practices: " + name, self.DRAFT)
                if isinstance(r, Draft):
                    self.assertRegex(r.path, r"^hq/practices/[a-z0-9-]{1,60}\.md$")
                    self.assertTrue(dp.upstream_repo(name.strip()), name)
                else:
                    self.assertIsInstance(r, Rejected)
        self.assertIsInstance(route("pm", "Practices: ../..", self.DRAFT), Rejected)

    def test_only_product_and_only_this_prefix(self):
        for who in ("researcher", "marketing", "chief-of-staff", "engineer", None):
            self.assertIsNone(route(who, "Practices: acme/widgets", self.DRAFT), who)
        for title in ("practices: acme/widgets", " Practices: acme/widgets", "Practice: acme/widgets"):
            self.assertIsNone(route("pm", title, self.DRAFT), title)

    def test_practices_results_obey_the_outbox_rules(self):
        for result in ("", None, "Blocked: not readable", "x" * (dp.MAX_CHARS + 1)):
            self.assertIsInstance(route("pm", "Practices: acme/widgets", result), Rejected, str(result)[:20])
        for content in ("path: AGENTS.md\n" + self.DRAFT, "path: ../../.github/workflows/x.yml", "hq/goals.md"):
            self.assertEqual(route("pm", "Practices: acme/widgets", content).path, "hq/practices/acme-widgets.md")
        # Continued: withholds only design cards; a practices result is always content
        self.assertIsInstance(route("pm", "Practices: acme/widgets", "Continued: x"), Draft)

    def test_the_office_collects_practices_cards(self):
        text = (ROOT / "crew/process/activities.py").read_text(encoding="utf-8")
        line = next(l for l in text.splitlines() if l.startswith("DRAFT_PREFIXES = "))
        self.assertIn("draft_path.PRACTICES_PREFIX.strip()", line)
        # dispatch and status stay in the HQ repository: the outbox has no path into another repository
        self.assertEqual(text.count("(self.repos() or [self.github.home_repo])[0]"), 2)


if __name__ == "__main__":
    unittest.main()
