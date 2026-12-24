"""The pinned Ansible that runs deploy/ansible (docs/SRE.md, D-138). Used by `deftfolk sre`, `deftfolk openshell` and the SRE
actuator (deploy/sre/actuator, D-144: the actions/ playbooks and sre.yml, through run_capture, never installing) only.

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
ACTION_PLAYS = ("actions/restart_container.yml", "actions/restart_pod.yml", "actions/restart_observer.yml", "actions/configure.yml",
                "actions/pause_cron.yml", "actions/resume_cron.yml", "actions/cancel_workflow.yml")   # the SRE actuator only
PLAYS = ("sre.yml", "sre-down.yml", "sre-test.yml", "openshell.yml", "openshell-down.yml", *ACTION_PLAYS)
EXTRA_VARS = {"deftfolk_python", "skip_eval", "sre_uninstall", "mark_agent", "rollback_agent",       # tests/test_ansible.py
              "from_actuator", "action_target", "action_id", "cron_profile", "cron_job", "workflow_id"}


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


def run_capture(play: str, check: bool = False, extra: dict | None = None, timeout: float = 1800,
                env: dict | None = None) -> tuple[int, str]:
    """For the SRE actuator: the pinned venv's ansible-playbook if it is installed (never installs from a launchd job),
    output captured for the card's thread; `env` is config.env as `deftfolk` would export it. Returns (exit code, output)."""
    bin_ = VENV / "bin" / "ansible-playbook"
    stamp = VENV / ".requirements.sha256"
    if not (bin_.exists() and stamp.exists() and stamp.read_text().strip() == requirements_sha()):
        return 127, "the pinned Ansible is not installed for this release; run `deftfolk sre up` first"
    env = {**os.environ, **(env or {}), "ANSIBLE_CONFIG": str(PLAYBOOKS / "ansible.cfg"), "DEFTFOLK_DIR": str(DIR),
           "PYTHONWARNINGS": "ignore", "ANSIBLE_NOCOLOR": "1"}
    try:
        proc = subprocess.run(argv(bin_, play, check, extra), cwd=PLAYBOOKS, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"{play} timed out after {int(timeout)} s"
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def run(play: str, check: bool = False, extra: dict | None = None) -> int:
    env = {**os.environ, "ANSIBLE_CONFIG": str(PLAYBOOKS / "ansible.cfg"), "DEFTFOLK_DIR": str(DIR),
           "PYTHONWARNINGS": "ignore"}
    return subprocess.run(argv(ensure(), play, check, extra), cwd=PLAYBOOKS, env=env).returncode
