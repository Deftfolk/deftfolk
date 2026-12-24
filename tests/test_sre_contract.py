"""docs/SRE-CONTRACT.md: one vocabulary, critical decisions stay human (Deftfolk's half of the shared, stack-agnostic SRE
agent contract; the other stack carries the same file and its own mapping). Mirrors that stack's conformance test, plus
the catalog checks that make the mapping enforceable here (D-144). Standard library only."""
import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRE = ROOT / "deploy" / "sre"
sys.path[:0] = [str(SRE / "bridge")]
import sre_actions as sa  # noqa: E402

LEVELS = {"OBSERVE", "AUTO-READ", "AUTO-NOTIFY", "APPROVE", "NEVER-AUTO"}
# The contract is carried verbatim: this is the sha256 of the shared file as copied. A change to the contract is made in
# both stacks at once, and this pin moves with it in a reviewed change.
CONTRACT_SHA256 = "c95a54411a78534cbde566d02cf67e700a6b50a02c059e82128998a6d51df5a3"
CATALOG = json.loads((SRE / "actions.json").read_text())


def _table_rows(text: str) -> list[list[str]]:
    return [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in text.splitlines()
            if ln.startswith("|") and not set(ln) <= set("|- ")]


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    nxt = text.find("\n## ", start + len(heading))
    return text[start:nxt if nxt > 0 else len(text)]


class Contract(unittest.TestCase):
    def test_contract_is_carried_verbatim(self):
        data = (ROOT / "docs" / "SRE-CONTRACT.md").read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), CONTRACT_SHA256, "docs/SRE-CONTRACT.md must stay identical to the shared contract")

    def test_contract_defines_the_shared_levels_and_roles(self):
        c = (ROOT / "docs" / "SRE-CONTRACT.md").read_text()
        # stack-agnostic: carried verbatim by every stack, so no product, repo or host names
        self.assertNotRegex(c, r"(?i)altoguarda|deftfolk|alt-infra|alt-agi|orb|trading|hermes|temporal")
        self.assertEqual({r[0].strip("*") for r in _table_rows(c)[1:]}, LEVELS)
        for must in ("never authorizes", "at most once", "signed, single-use", "Free\n   model text never triggers",
                     "Critical = APPROVE or NEVER-AUTO, always", "eval ≥ 80%"):
            self.assertIn(must, c, must)
        self.assertEqual(set(sa.LEVELS), LEVELS, "the code uses the contract's vocabulary")


class Mapping(unittest.TestCase):
    text = (ROOT / "docs" / "SRE-AUTONOMY.md").read_text()

    def rows(self) -> dict[str, str]:
        return {r[0]: r[1] for r in _table_rows(_section(self.text, "## Actions and their levels"))[1:]}

    def test_autonomy_uses_only_contract_levels_and_keeps_critical_actions_human(self):
        rows = self.rows()
        for action, level in rows.items():
            self.assertLessEqual(set(re.findall(r"[A-Z][A-Z-]+[A-Z]", level)), LEVELS, (action, level))
            self.assertNotIn("AUTO-NOTIFY", level, f"{action}: nothing is AUTO-NOTIFY until the owner graduates it")
        critical = ["`restart_container` hermes", "`restart_container` worker", "`restart_container` temporal",
                    "`restart_container` mattermost", "`restart_pod` deftfolk", "`configure` crew", "`pause_cron` PROFILE/JOB",
                    "`resume_cron` PROFILE/JOB", "`cancel_workflow` WORKFLOW-ID", "`rerun_ghaw` OWNER/REPO#RUN",
                    "`converge_sre` sre", *CATALOG["never_auto"]]
        for k in critical:
            self.assertIn(k, rows, k)
            self.assertIn(rows[k].split()[0], {"APPROVE", "NEVER-AUTO"}, (k, rows[k]))

    def test_every_catalog_action_and_target_is_mapped_with_its_level(self):
        rows = self.rows()
        placeholder = {"crew-job": "PROFILE/JOB", "workflow-id": "WORKFLOW-ID", "ghaw-run": "OWNER/REPO#RUN"}
        for name, a in CATALOG["actions"].items():
            for target, spec in a["targets"].items():
                key = f"`{name}` {placeholder.get(a.get('target_kind'), target)}"
                self.assertIn(key, rows, key)
                self.assertEqual(rows[key], spec["level"], key)
                if spec.get("candidate"):
                    self.assertIn("candidate for AUTO-NOTIFY", self.text[self.text.index(key):].split("\n", 1)[0], key)

    def test_never_auto_items_have_no_card_path(self):
        rows = self.rows()
        for item in CATALOG["never_auto"]:
            self.assertEqual(rows[item], "NEVER-AUTO", item)
        names = set(CATALOG["actions"])
        for forbidden in ("restore", "stop", "upgrade", "delete", "volume", "terminate", "reset", "merge", "secret",
                          "spend", "policy", "level", "approve"):
            self.assertFalse([n for n in names if forbidden in n.split("_")], f"no action named after {forbidden}")

    def test_mapping_names_the_evidence_and_the_graduation_rule(self):
        for must in ("audit.jsonl", "deftfolk_sre_action_outcomes_total{action,level,outcome}", "≥ 10 approved executions",
                     "No code path changes a level", "SRE-CONTRACT.md"):
            self.assertIn(must, self.text, must)

    def test_decision_is_recorded_as_proposed(self):
        d = (ROOT / "docs" / "decisions.md").read_text()
        row = next(ln for ln in d.splitlines() if "SRE-AUTONOMY.md" in ln and ln.startswith("| D-"))
        self.assertIn("(proposed", row)


class NoActionIsAutomatic(unittest.TestCase):
    """Every action is APPROVE, in the catalog and in the code ceiling. Graduation is the owner's own change in a reviewed
    release: no code path flips a level, and nothing writes the catalog."""

    def test_every_action_is_approve(self):
        levels = {spec["level"] for a in CATALOG["actions"].values() for spec in a["targets"].values()}
        self.assertEqual(levels, {"APPROVE"})
        self.assertEqual(sa.ACTION_LEVELS, frozenset({"APPROVE"}))
        text = json.dumps(CATALOG["actions"])
        self.assertNotIn('"level": "AUTO-NOTIFY"', text)
        self.assertNotIn('"level": "NEVER-AUTO"', text, "NEVER-AUTO items are never actions")

    def test_the_catalog_refuses_any_other_level(self):
        import tempfile
        for level in ("AUTO-NOTIFY", "AUTO-READ", "NEVER-AUTO", "approve", None):
            cat = json.loads(json.dumps(CATALOG))
            cat["actions"]["restart_container"]["targets"]["searxng"]["level"] = level
            with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
                f.write(json.dumps(cat))
                f.flush()
                with self.assertRaises(sa.PolicyError, msg=level):
                    sa.load_catalog(Path(f.name))

    def test_no_code_path_writes_the_catalog_or_a_level(self):
        for p in [*(ROOT / "deploy").rglob("*.py"), *(ROOT / "deploy").rglob("*.yml"), ROOT / "deploy" / "bin" / "deftfolk"]:
            text = p.read_text()
            for ln in text.splitlines():
                if "actions.json" in ln:
                    self.assertNotRegex(ln, r"write_text|open\([^)]*['\"][wa]|dest:|copy|replace\(", f"{p.name}: {ln.strip()}")
            self.assertNotRegex(text, r"\[[\"']level[\"']\]\s*=(?!=)", f"{p.name} assigns a level")

    def test_the_eval_gate_covers_what_the_model_sees_of_the_catalog(self):
        sys.path.insert(0, str(SRE))
        import render
        self.assertIn("actions.json", render.GATE_PATHS)
        self.assertIn("bridge/sre_actions.py", render.GATE_PATHS)
        self.assertGreaterEqual(render.EVAL_MIN_PASS, 0.8)


if __name__ == "__main__":
    unittest.main()
