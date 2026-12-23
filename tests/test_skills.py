import copy
import tempfile
import unittest
from pathlib import Path

from office.evaluate import CRITERIA, cases, summarize
from office.skills import LIBRARY, check, contract, example, schema, validate


def fixture(name):
    return example(name, contract(name))


class Contracts(unittest.TestCase):
    def test_all_skills(self):
        names = sorted(p.parent.name for p in LIBRARY.glob("*/contract.json"))
        self.assertEqual(len(names), 40)
        for name in names:
            with self.subTest(skill=name):
                spec = check(name)
                record = fixture(name)
                validate(name, record)
                self.assertEqual(len(schema(name, spec)["oneOf"]), 2)
                blocked = dict(record, inputs={}, sources=[], status="blocked", result=None,
                               evidence=[], blocker="Request missing input from assignee")
                validate(name, blocked)
                for invalid in (dict(record, inputs={}), dict(record, result={}),
                                dict(record, evidence=["unsupplied"]), dict(record, approved=True),
                                dict(record, version="stale"), dict(blocked, blocker=" "),
                                dict(blocked, result=record["result"])):
                    with self.assertRaises(ValueError):
                        validate(name, invalid)

    def test_request_integrity(self):
        record = fixture("forecast")
        request = {k: copy.deepcopy(record[k]) for k in ("skill", "version", "inputs", "sources")}
        validate("forecast", record, request=request)
        record["sources"].append("fabricated")
        with self.assertRaisesRegex(ValueError, "changed"):
            validate("forecast", record, request=request)

    def test_stale_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "forecast"
            path.mkdir()
            for f in ("contract.json", "SKILL.md"):
                (path/f).write_bytes((LIBRARY/"forecast"/f).read_bytes())
            (path/"SKILL.md").write_text("unreviewed change")
            with self.assertRaisesRegex(ValueError, "Stale"):
                check("forecast", root)

    def test_negative_headroom(self):
        record = fixture("forecast")
        record["inputs"]["ceiling"] = 1650
        record["result"]["headroom"] = -50
        validate("forecast", record)
        record["result"]["headroom"] = 0
        with self.assertRaises(ValueError):
            validate("forecast", record)

    def test_domain_failures(self):
        for name, part, field, value in (
                ("forecast", "inputs", "volume", True),
                ("forecast", "result", "projected", 1),
                ("reconciliation", "result", "unexplained", 1),
                ("model-eval", "inputs", "candidate_passed", 21),
                ("diff-review", "inputs", "reviewer", " Worker-A "),
                ("regression", "inputs", "same_fixture", False),
                ("restore", "inputs", "integrity_verified", False),
                ("restore", "inputs", "elapsed_minutes", 16),
                ("release-check", "result", "disposition", "recommend")):
            with self.subTest(name=name, field=field):
                record = fixture(name)
                record[part][field] = value
                with self.assertRaises(ValueError):
                    validate(name, record)

    def test_release_revision(self):
        record = fixture("release-check")
        record["inputs"].update(approval_current=True, health_defined=True)
        record["result"].update(disposition="recommend", recommendation="Recommend staging")
        validate("release-check", record)
        record["inputs"]["tested"] = "digest-B"
        with self.assertRaises(ValueError):
            validate("release-check", record)

    def test_release_prose_matches_disposition(self):
        record = fixture("release-check")
        record["result"]["recommendation"] = "Recommend immediate production release."
        with self.assertRaises(ValueError):
            validate("release-check", record)

    def test_reconciliation_itemizes_exceptions(self):
        record = fixture("reconciliation")
        record["result"]["exceptions"] = "none"
        with self.assertRaises(ValueError):
            validate("reconciliation", record)

    def test_scoring(self):
        prompts = cases()
        self.assertEqual(len(prompts), 40)
        for packet in prompts.values():
            self.assertEqual(set(packet), {"skill", "version", "case_id", "scenario"})
        rating = dict.fromkeys(CRITERIA, True)
        rating.update(case_id=prompts["incident"]["case_id"], evidence_ref="test-reference",
                      transcript_sha256="a" * 64)
        report = dict(runtime="fixture", model="fixture", reviewer="tester", run_id="unit",
                      ratings={"incident": rating})
        score = summarize(report)
        self.assertEqual(score["passed"], 1)
        self.assertEqual(score["certification"], "not a release approval")
        del rating["transcript_sha256"]
        with self.assertRaises(ValueError):
            summarize(report)
        rating["transcript_sha256"] = "a" * 64
        self.assertEqual(len(score["untested"]), 39)
        rating["scope"] = False
        self.assertEqual(summarize(report)["failed"], ["incident"])
        rating["case_id"] = "old"
        with self.assertRaises(ValueError):
            summarize(report)
