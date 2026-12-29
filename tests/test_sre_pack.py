"""deploy/sre-pack: Deftfolk's pack for the pinned sre-core release (journey: Deftfolk/skills journeys/incident.md; D-164)."""
import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "deploy" / "sre-pack"


class Pack(unittest.TestCase):
    def test_the_pin_is_a_digest_a_commit_and_a_checksum(self):
        pin = json.loads((PACK / "sre-core.json").read_text())
        self.assertRegex(pin["image"], r"^ghcr\.io/deftfolk/sre-core@sha256:[0-9a-f]{64}$")
        self.assertRegex(pin["commit"], r"^[0-9a-f]{40}$")
        self.assertRegex(pin["collection_sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(pin["collection"], r"^deftfolk-sre_core-[0-9.]+\.tar\.gz$")

    def test_the_pack_runs_no_fix_on_podman(self):
        """sre-core 3.3 on Podman investigates and recommends: no action catalog, actuator, playbooks or Temporal flow."""
        pack = json.loads((PACK / "pack.json").read_text())
        for key in ("actions", "flow"):
            self.assertNotIn(key, pack)
        self.assertNotIn("playbooks", pack["paths"])
        self.assertNotIn("actuator", pack["chat"]["bots"])
        self.assertNotIn("proposal_prop", pack["chat"])
        self.assertFalse((PACK / "catalog.json").exists() or (PACK / "playbooks").exists())
        self.assertEqual(pack["observer"]["plugins"], "plugins.py")
        for case in (PACK / "evals" / "cases").glob("*.json"):
            expect = json.loads(case.read_text())["expect"]
            self.assertNotIn("proposal", expect, case.name)
            self.assertIs(expect.get("write"), False, case.name)

    def test_no_secret_and_no_model_name_in_the_pack(self):
        for f in PACK.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                self.assertNotRegex(f.read_text(), r"sk-[A-Za-z0-9]{16,}|BEGIN [A-Z ]*PRIVATE KEY", str(f))
        self.assertIn("{{ env.SRE_MODEL }}", (PACK / "model_list.yaml").read_text())

    def test_the_old_in_repo_implementation_is_gone(self):
        """D-164: Deftfolk carries only its pack; the agent, its deploy, its contract and its eval are sre-core's."""
        for path in ("deploy/sre", "deploy/ansible/roles/sre", "deploy/ansible/actions", "deploy/ansible/sre.yml",
                     "docs/SRE-AUTONOMY.md", "docs/SRE-CONTRACT.md", "deploy/openshell/policies/holmes.yaml"):
            self.assertFalse((ROOT / path).exists(), path)

    @unittest.skipUnless(os.environ.get("SRE_CORE_DIR"), "set SRE_CORE_DIR to an sre-core checkout at the pinned commit")
    def test_the_pack_conforms_to_the_pinned_sre_core(self):
        sys.path.insert(0, os.environ["SRE_CORE_DIR"])
        from sre_core import conformance
        self.assertEqual(conformance.check(PACK / "pack.json"), [])


if __name__ == "__main__":
    unittest.main()
