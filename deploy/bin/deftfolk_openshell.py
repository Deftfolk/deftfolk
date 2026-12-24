"""Deftfolk agents in OpenShell sandboxes (docs/SRE.md). Called by `deftfolk openshell <command>` after `load`.

Deployment state is Ansible's (deploy/ansible, D-138); these commands call it through deploy/bin/deftfolk_ansible.py:
  plan                         deploy/ansible/openshell.yml --check --diff: what `up` would change (changes nothing)
  up [--agent holmes|hermes]   openshell.yml: Deftfolk's own k3s + OpenShell gateway, provider profiles, providers and
                               the sandbox of every agent marked `sandbox` (--agent marks one first), then the isolation
                               probes; a re-run with the same inputs changes nothing. `deftfolk upgrade` runs it too
                               while an agent is sandboxed
  probe                        the isolation probes, inside deploy/ansible/sre-test.yml (`deftfolk sre test`)
  rollback <agent>             openshell-down.yml -e rollback_agent=AGENT: the sandbox deleted (state volumes kept), the
                               agent marked `pod`; then the agent comes back in its container
  down                         openshell-down.yml: stop pod deftfolk-openshell (sandboxes stop; volumes kept)
  status                       the gateway and every sandbox (read-only)

The playbooks never touch pod `deftfolk`. A sandboxed Hermes' container belongs to the crew's pod, so this command
stops it after `up --agent hermes` and brings it back after `rollback hermes` (as `deftfolk up` keeps it stopped).
Hermes in a sandbox is EXPERIMENTAL: `up --agent hermes` refuses unless DEFTFOLK_OPENSHELL_HERMES=experimental.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OSD = REPO / "deploy" / "openshell"
CFG = json.loads((OSD / "openshell.json").read_text())
DIR = Path(os.environ.get("DEFTFOLK_DIR", str(Path.home() / ".deftfolk")))
HOME = DIR / "openshell"
CLI = HOME / "os"
AGENTS_FILE = HOME / "agents.json"
ALPINE = "docker.io/library/alpine:3.21@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab"
sys.path.insert(0, str(REPO / "deploy" / "bin"))
import deftfolk_ansible  # noqa: E402


def die(msg: str) -> None:
    sys.exit(f"deftfolk openshell: {msg}")


def run(argv: list[str], check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(argv, capture_output=True, text=True, check=False)
    if check and proc.returncode != 0:
        die(f"{Path(argv[0]).name} {' '.join(argv[1:3])} failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")
    return proc


def agents() -> dict[str, str]:
    try:
        data = json.loads(AGENTS_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    return {a: data.get(a, "pod") for a in CFG["agents"]}


def playbook(play: str, check: bool = False, **extra) -> None:
    rc = deftfolk_ansible.run(play, check=check, extra=extra)
    if rc:
        sys.exit(rc)


def cmd_up(agent: str | None) -> None:
    if agent:
        if agent not in CFG["agents"]:
            die(f"unknown agent {agent!r} (holmes or hermes)")
        if CFG["agents"][agent]["experimental"] and os.environ.get("DEFTFOLK_OPENSHELL_HERMES") != "experimental":
            die("Hermes in a sandbox is experimental (docs/SRE.md lists what is not solved yet). "
                "Set DEFTFOLK_OPENSHELL_HERMES=experimental to try it on a test install.")
    playbook("openshell.yml", mark_agent=agent or "")
    if agents().get("hermes") == "sandbox":
        run(["podman", "stop", "deftfolk-hermes"], check=False)       # stopped, never removed; `deftfolk up` keeps it stopped


def cmd_rollback(agent: str) -> None:
    if agent not in CFG["agents"]:
        die("usage: deftfolk openshell rollback holmes|hermes")
    playbook("openshell-down.yml", rollback_agent=agent)
    if agent == "hermes":
        # The sandbox linked each profile's SOUL.md, skills, scripts and common into the crew pack; the container
        # bind-mounts files there, so the links go first. Then configure writes the real .env values back.
        run(["podman", "run", "--rm", "--security-opt", "label=level:s0:c117,c441", "-v", "deftfolk-hermes-data:/data:Z", ALPINE,
             "find", "/data/profiles", "-mindepth", "2", "-maxdepth", "2", "-type", "l", "-delete"])
        run(["podman", "start", "deftfolk-hermes"], check=False)
        print("deftfolk openshell: hermes is back in its container; now run `deploy/bin/deftfolk configure`")
    else:
        print("deftfolk openshell: holmes is back in pod deftfolk-sre after `deploy/bin/deftfolk sre up`")


def cmd_status() -> None:
    print(run(["podman", "pod", "ps", "--filter", f"name=^{CFG['pod']}$", "--format", "{{.Name}} {{.Status}}"], check=False).stdout.strip()
          or f"{CFG['pod']}: not installed")
    print(f"  agents: {', '.join(f'{a}={w}' for a, w in sorted(agents().items()))}")
    if CLI.exists():
        print(run([str(CLI), "status"], check=False).stdout.strip())
        print(run([str(CLI), "sandbox", "list"], check=False).stdout.strip())


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else ""
    if cmd == "plan":
        playbook("openshell.yml", check=True)
    elif cmd == "up":
        cmd_up(argv[argv.index("--agent") + 1] if "--agent" in argv[1:-1] else None)
    elif cmd == "status":
        cmd_status()
    elif cmd == "probe":
        playbook("sre-test.yml")
    elif cmd == "rollback" and len(argv) == 2:
        cmd_rollback(argv[1])
    elif cmd == "down":
        playbook("openshell-down.yml")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
