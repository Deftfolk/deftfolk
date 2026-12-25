"""The pinned Ansible (D-138). Runs deploy/ansible for `deftfolk openshell` (docs/OPENSHELL.md); `deftfolk sre` runs sre-core's
collection with the same binary (ensure(), D-159). Nothing else runs Ansible.

ansible-core and its dependencies come from deploy/ansible/requirements.txt (versions and sha256 hashes), installed on
first use into a private venv at $DEFTFOLK_DIR/tools/ansible with pip --require-hashes --only-binary=:all:. A changed
requirements file rebuilds the venv. Never a system Ansible, never Galaxy collections (ansible.builtin only).
Extra vars on argv are switches and paths, never a secret: the playbooks read secrets from $DEFTFOLK_DIR themselves.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PLAYBOOKS = REPO / "deploy" / "ansible"
REQUIREMENTS = PLAYBOOKS / "requirements.txt"
DIR = Path(os.environ.get("DEFTFOLK_DIR", str(Path.home() / ".deftfolk")))
VENV = DIR / "tools" / "ansible"
PLAYS = ("openshell.yml", "openshell-down.yml", "openshell-probe.yml")
EXTRA_VARS = {"deftfolk_python", "mark_agent", "rollback_agent"}       # tests/test_ansible.py


def requirements_sha() -> str:
    return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()


def ensure() -> Path:
    """The venv's ansible-playbook, (re)built when the pinned requirements changed."""
    bin_ = VENV / "bin" / "ansible-playbook"
    stamp = VENV / ".requirements.sha256"
    want = requirements_sha()
    if bin_.exists() and stamp.exists() and stamp.read_text().strip() == want:
        return bin_
    print(f"deftfolk: installing the pinned Ansible into {VENV} (once per requirements change)", file=sys.stderr)
    if VENV.exists():
        shutil.rmtree(VENV)
    VENV.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    subprocess.run([str(VENV / "bin" / "python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                    "--require-hashes", "--only-binary=:all:", "-r", str(REQUIREMENTS)], check=True)
    stamp.write_text(want + "\n")
    return bin_


def argv(binary: Path, play: str, check: bool = False, extra: dict | None = None) -> list[str]:
    if play not in PLAYS:
        raise ValueError(f"unknown playbook {play}")
    extra = {"deftfolk_python": sys.executable, **(extra or {})}
    unknown = set(extra) - EXTRA_VARS
    if unknown:
        raise ValueError(f"extra vars not allowed: {', '.join(sorted(unknown))}")
    return [str(binary), str(PLAYBOOKS / play), *(["--check", "--diff"] if check else []), "-e", json.dumps(extra, sort_keys=True)]


def run(play: str, check: bool = False, extra: dict | None = None) -> int:
    env = {**os.environ, "ANSIBLE_CONFIG": str(PLAYBOOKS / "ansible.cfg"), "DEFTFOLK_DIR": str(DIR),
           "PYTHONWARNINGS": "ignore"}
    return subprocess.run(argv(ensure(), play, check, extra), cwd=PLAYBOOKS, env=env).returncode
