import json
import re
import unittest
from pathlib import Path
from office.product import compile_plan, read_plan

ROOT = Path(__file__).resolve().parents[1]


class Documentation(unittest.TestCase):
    def test_documented_growth(self):
        examples = re.findall(r"```json\n(.*?)\n```", (ROOT / "docs/products.md").read_text(), re.S)
        core, extra = map(json.loads, examples)
        initial, extended = compile_plan(core), compile_plan(core | extra)
        self.assertEqual(initial["agents"].keys(), extended["agents"].keys())
        self.assertIn("reporting-assessment", extended["workflows"])

    def test_conversation_matrix(self):
        guide = (ROOT / "docs/mattermost.md").read_text()
        rows = re.findall(r"^\| ([a-z][a-z-]*) \| [^|]+ \| ([^|]+) \|$", guide, re.M)
        plan = read_plan(ROOT / "examples/altoguarda/product.json")
        actual = {name: set() for name in plan["service_only"]}
        for bot, agent in plan["agents"].items():
            for channel in agent["channels"]:
                actual.setdefault(channel, set()).add(bot.split("--")[1])
        expected = {"altoguarda--"+channel: set() if channel == "alerts" else set(bots.split(", "))
                    for channel, bots in rows}
        self.assertEqual(actual, expected)

    def test_links(self):
        for doc in ROOT.rglob("*.md"):
            if ".local" in doc.parts:
                continue
            for link in re.findall(r"\]\(([^)]+)\)", doc.read_text()):
                if not link.startswith(("https://", "#")):
                    self.assertTrue((doc.parent / link).is_file(), link)
