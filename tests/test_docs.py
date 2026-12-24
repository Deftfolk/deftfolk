import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Documentation(unittest.TestCase):
    def test_links(self):
        for doc in ROOT.rglob("*.md"):
            if ".local" in doc.parts:
                continue
            for link in re.findall(r"\]\(([^)]+)\)", doc.read_text()):
                if not link.startswith(("https://", "#")):
                    self.assertTrue((doc.parent / link).is_file(), link)
