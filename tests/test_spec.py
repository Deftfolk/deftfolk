"""Deftfolk runs from the behaviour specification in Deftfolk/skills, pinned in crew/spec.json (D-153).

The pinned commit is read from a local checkout of Deftfolk/skills: DEFTFOLK_SKILLS, or `skills` beside this checkout.
Every file is read at the pinned commit with `git show`, so the checkout's own branch does not matter. CI checks the
pinned commit out and sets DEFTFOLK_REQUIRE_SPEC=1, so a missing specification fails there; locally it skips.

- Drift: every runtime file the specification maps (its routes.json) must have the hash the specification reviewed.
  A change to a mapped file lands together with a reviewed hash refresh in Deftfolk/skills and a new pin here.
- Skills: a persona skill under crew/skills is the specification's file, byte for byte, unless it is listed in
  `local_skills` (hand-written skills that no journey has replaced yet). The list may shrink; nothing new is added to it.
- Journeys: each journey listed as implemented exists in the specification and has its acceptance test here.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = json.loads((ROOT / "crew/spec.json").read_text())
REQUIRE = os.environ.get("DEFTFOLK_REQUIRE_SPEC") == "1"  # set in CI only
SKILLS = Path(os.environ.get("DEFTFOLK_SKILLS") or ROOT.parent / "skills")
# The hand-written skills when the pin was introduced (D-153). New persona skills come from the specification.
LOCAL_AT_PIN = 19


def spec_file(path: str) -> bytes | None:
    """One file of the specification at the pinned commit, or None when it does not exist there."""
    r = subprocess.run(["git", "-C", str(SKILLS), "show", f"{PIN['commit']}:{path}"], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def spec_missing() -> str | None:
    if not (SKILLS / ".git").exists():
        return f"no Deftfolk/skills checkout at {SKILLS} (set DEFTFOLK_SKILLS)"
    r = subprocess.run(["git", "-C", str(SKILLS), "cat-file", "-e", PIN["commit"] + "^{commit}"], capture_output=True)
    if r.returncode:
        return f"the pinned commit {PIN['commit'][:12]} is not in {SKILLS} (git fetch there)"
    return None


def drifted(routes: dict, root: Path = ROOT) -> list:
    """Mapped runtime files whose content differs from the hash the specification reviewed."""
    out = []
    for path, digest in sorted(routes["sha256"].items()):
        f = root / path
        if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != digest:
            out.append(path)
    return out


class Spec(unittest.TestCase):
    def setUp(self):
        missing = spec_missing()
        if missing:
            if REQUIRE:
                self.fail(f"DEFTFOLK_REQUIRE_SPEC=1, but {missing}")
            self.skipTest(missing)

    def test_the_pin_is_a_full_commit_of_the_specification(self):
        self.assertEqual(PIN["repo"], "Deftfolk/skills")
        self.assertRegex(PIN["commit"], r"^[0-9a-f]{40}$")

    def test_mapped_runtime_files_match_the_reviewed_specification(self):
        routes = json.loads(spec_file("routes.json"))
        stale = drifted(routes)
        self.assertEqual(stale, [], f"these runtime files changed since Deftfolk/skills reviewed them at "
                                    f"{routes['baseline'][:12]}: refresh their hashes in Deftfolk/skills after review, "
                                    f"then pin that commit in crew/spec.json")

    def test_persona_skills_are_the_specifications_own(self):
        local = set(PIN["local_skills"])
        found = set()
        for f in sorted((ROOT / "crew/skills").glob("*/*/SKILL.md")):
            key = f"{f.parent.parent.name}/{f.parent.name}"
            found.add(key)
            if key in local:
                continue
            with self.subTest(skill=key):
                want = spec_file(f"skills/{key}/SKILL.md")
                self.assertIsNotNone(want, f"{key} is not a skill in Deftfolk/skills at the pin")
                self.assertEqual(f.read_bytes(), want, f"{key} differs from Deftfolk/skills at the pin")
        self.assertEqual(local - found, set(), "local_skills names a skill that no longer exists: remove it")

    def test_journey_graphs_are_the_specifications_own(self):
        """D-154: the graphs the worker pins (crew/spec/workflows) are the specification's files, byte for byte."""
        for f in sorted((ROOT / "crew/spec/workflows").glob("*.json")):
            with self.subTest(graph=f.name):
                self.assertEqual(f.read_bytes(), spec_file(f"workflows/{f.name}"), f"{f.name} differs from Deftfolk/skills")

    def test_personas_come_from_the_specification(self):
        """D-156: crew/spec/personas.json is the specification's file, and the profiles and souls of the personas it
        provisions are exactly what crew/hermes/spec_personas.py renders from it."""
        self.assertEqual((ROOT / "crew/spec/personas.json").read_bytes(), spec_file("personas.json"))
        import sys
        sys.path.insert(0, str(ROOT / "crew/hermes"))
        import spec_personas as sp
        profiles, souls = sp.rendered(sp.specification())
        pack = json.loads((ROOT / "crew/hermes/profiles.json").read_text())["profiles"]
        self.assertEqual(set(pack), set(sp.HAND_WRITTEN) | set(profiles), "the hand-written four and the specification's")
        for name, want in profiles.items():
            with self.subTest(persona=name):
                self.assertEqual(pack[name], want, "run crew/hermes/spec_personas.py --write")
                self.assertEqual((ROOT / "crew/personas" / name / "SOUL.md").read_text(), souls[name])
                self.assertEqual(sorted(p.parent.name for p in (ROOT / "crew/skills" / name).glob("*/SKILL.md")),
                                 sorted(sp.specification()[name]["skills"]), "the specification's skills, all of them")

    def test_journeys_marked_implemented_have_acceptance_tests(self):
        for journey, test in PIN["journeys"].items():
            with self.subTest(journey=journey):
                self.assertIsNotNone(spec_file(f"journeys/{journey}.md"), f"{journey} is not a journey at the pin")
                self.assertIsNotNone(spec_file(f"workflows/{journey}.json"), f"{journey} has no workflow at the pin")
                self.assertTrue((ROOT / "tests" / test).is_file(), f"{journey}: missing acceptance test {test}")


    def test_coverage_lists_everything_the_specification_defines(self):
        """Every journey, persona and integration guide in the specification has a stated status here, so nothing it
        defines is skipped silently. Statuses change only with the work that changes them."""
        listing = subprocess.run(["git", "-C", str(SKILLS), "ls-tree", "-r", "--name-only", PIN["commit"]],
                                 capture_output=True, text=True, check=True).stdout.splitlines()
        journeys = {Path(p).stem for p in listing if re.fullmatch(r"journeys/[a-z-]+\.md", p)} - {"README", "walkthrough"}
        guides = {p.split("/")[1] for p in listing if re.fullmatch(r"integrations/[a-z0-9-]+/SKILL\.md", p)}
        personas = set(json.loads(spec_file("personas.json")))
        cover = PIN["coverage"]
        self.assertEqual(set(cover["journeys"]), journeys)
        self.assertEqual(set(cover["personas"]), personas)
        self.assertEqual(set(cover["integrations"]), guides)


class SpecRules(unittest.TestCase):
    """The rules that need no specification checkout."""

    def test_local_skills_only_shrink(self):
        self.assertLessEqual(len(PIN["local_skills"]), LOCAL_AT_PIN, "new persona skills come from Deftfolk/skills")
        self.assertEqual(PIN["local_skills"], sorted(set(PIN["local_skills"])))

    def test_coverage_statuses_are_backed_by_the_runtime(self):
        """built: a journey with its acceptance test; partial: some of its stages, with the test. profile: a Hermes profile in crew/hermes/profiles.json. worker:
        a gh-aw workflow under crew/workflows. double: a labelled test double, never a live identity."""
        cover = PIN["coverage"]
        allowed = {"journeys": {"built", "partial", "not-built"}, "personas": {"profile", "worker", "double", "absent"},
                   "integrations": {"built", "unverified", "not-built"}}
        for kind, values in cover.items():
            self.assertLessEqual(set(values.values()), allowed[kind], kind)
        built = {j for j, s in cover["journeys"].items() if s in ("built", "partial")}
        self.assertEqual(built, set(PIN["journeys"]), "a built or partial journey is listed with its acceptance test")
        profiles = set(json.loads((ROOT / "crew/hermes/profiles.json").read_text()).get("profiles", {}))
        workers = {"engineer": "engineer.md", "reviewer": "reviewer.md", "release": "release-growth.md"}
        for persona, status in cover["personas"].items():
            if status == "profile":
                self.assertIn(persona, profiles, persona)
            if status == "worker":
                self.assertTrue((ROOT / "crew/workflows" / workers.get(persona, f"{persona}.md")).is_file(), persona)

    def test_drift_is_detected(self):  # the check can fail
        f = ROOT / "crew/spec.json"
        good = {"sha256": {"crew/spec.json": hashlib.sha256(f.read_bytes()).hexdigest()}}
        self.assertEqual(drifted(good), [])
        self.assertEqual(drifted({"sha256": {"crew/spec.json": "0" * 64}}), ["crew/spec.json"])
        self.assertEqual(drifted({"sha256": {"no/such/file": "0" * 64}}), ["no/such/file"])

    def test_ci_checks_out_the_pinned_specification_and_requires_it(self):
        ci = (ROOT / ".github/workflows/check.yml").read_text()
        self.assertIn("repository: Deftfolk/skills", ci)
        self.assertIn(f"ref: {PIN['commit']}", ci, "CI checks out exactly the pinned commit")
        self.assertRegex(ci, r'DEFTFOLK_REQUIRE_SPEC: "1"')

    def test_agents_md_states_the_rule(self):
        text = (ROOT / "AGENTS.md").read_text()
        self.assertIn("crew/spec.json", text)
        self.assertTrue(re.search(r"names the journey", text))


if __name__ == "__main__":
    unittest.main()
