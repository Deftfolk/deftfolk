import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class WorkflowYaml(unittest.TestCase):
    """Every GitHub workflow and action file must parse: a YAML error makes GitHub skip the whole run, so a
    required check silently stops running (live 2026-12-24: an unquoted `--only-binary=:all: ...`)."""

    def test_workflow_files_parse(self):
        try:
            import yaml
        except ImportError:
            if os.environ.get("DEFTFOLK_REQUIRE_TEMPORAL") == "1":  # CI installs PyYAML with the other test pins
                raise
            self.skipTest("PyYAML not installed (CI installs it)")
        files = sorted([*ROOT.glob(".github/workflows/*.yml"), *ROOT.glob(".github/workflows/*.yaml"),
                        *ROOT.glob("crew/actions/*.yml")])
        self.assertTrue(files)
        for f in files:
            with self.subTest(file=f.name):
                doc = yaml.safe_load(f.read_text(encoding="utf-8"))
                self.assertIsInstance(doc, dict, f"{f.name} must be a mapping")
                self.assertIn("jobs", doc, f"{f.name} has no jobs")
