"""deploy/sre-pack: Deftfolk's pack for the pinned sre-core release (journey: Deftfolk/skills journeys/incident.md)."""

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "deploy" / "sre-pack"


def test_the_pin_is_a_digest_a_commit_and_a_checksum():
    pin = json.loads((PACK / "sre-core.json").read_text())
    assert re.fullmatch(r"ghcr\.io/deftfolk/sre-core@sha256:[0-9a-f]{64}", pin["image"])
    assert re.fullmatch(r"[0-9a-f]{40}", pin["commit"]) and re.fullmatch(r"[0-9a-f]{64}", pin["collection_sha256"])


def test_the_catalog_only_approves_and_maps_every_target_to_a_real_container():
    cat = json.loads((PACK / "catalog.json").read_text())["actions"]
    for action, a in cat.items():
        for target, spec in a["targets"].items():
            assert spec["level"] == "APPROVE", (action, target)
            assert spec["container"].startswith("deftfolk"), (action, target)


def test_no_secret_and_no_model_name_in_the_pack():
    for f in PACK.rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
            text = f.read_text()
            assert not re.search(r"sk-[A-Za-z0-9]{16,}|BEGIN [A-Z ]*PRIVATE KEY", text), f
    assert "{{ env.SRE_MODEL }}" in (PACK / "model_list.yaml").read_text()


@pytest.mark.skipif(not os.environ.get("SRE_CORE_DIR"), reason="set SRE_CORE_DIR to an sre-core checkout at the pinned commit")
def test_the_pack_conforms_to_the_pinned_sre_core():
    sys.path.insert(0, os.environ["SRE_CORE_DIR"])
    from sre_core import conformance
    assert conformance.check(PACK / "pack.json") == []
