"""Deftfolk SRE agent (docs/SRE.md). Called by `deftfolk sre <command>` after `load`, from the pinned release.

Deployment state is Ansible's (deploy/ansible, D-138); these commands call it through deploy/bin/deftfolk_ansible.py:
  plan              deploy/ansible/sre.yml --check --diff: what `up` would change (changes nothing)
  up [--skip-eval]  deploy/ansible/sre.yml: secrets generated once (never printed), rendered config, the observer's
                    launchd job and pod deftfolk-sre, each changed only when its inputs changed (a re-run: changed=0).
                    `deftfolk upgrade` runs it too while the SRE agent is installed
  down              deploy/ansible/sre-down.yml: stop pod deftfolk-sre (data and secrets kept; the crew is untouched)
  uninstall         sre-down.yml -e sre_uninstall=true: remove the pod and the observer job (volume and secrets kept)
  test              deploy/ansible/sre-test.yml: health and isolation probes (read-only)
Runtime tools (no deployment state):
  status            pod, observer, firing alerts, kill switch, last eval
  ask "QUESTION"    ask HolmesGPT directly (investigate-only), print the answer
  disable | enable  the SRE kill switch: alerts are still posted, nothing is investigated
  mattermost-setup  create the private #ops channel, the `sre` bot (token in secrets/sre.env) and the actuator's own
                    `sre-actuator` bot (token, #ops and the owner's account ID in secrets/sre-actuator.env)
  eval              run the eval cases against HolmesGPT with frozen fixtures (deploy/sre/evals)
Remediation (docs/SRE-AUTONOMY.md, D-144; every action needs the owner's approval on a signed card in #ops):
  propose ACTION TARGET --reason "..."   ask the actuator for a card (the owner as the trigger: no alert needed)
  actions [status]                       mode, switches, open cards, loop breakers, recent outcomes
  actions reset ACTION TARGET            clear a tripped loop breaker once the cause is fixed
  actions disable | enable               the actuator's kill switch: it then refuses everything and only posts
"""
from __future__ import annotations

import json
import os
import secrets as pysecrets
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRE = REPO / "deploy" / "sre"
sys.path[:0] = [str(SRE), str(REPO / "deploy" / "bin")]
import deftfolk_ansible  # noqa: E402
import render  # noqa: E402  (deploy/sre/render.py: the one renderer, shared with the Ansible deploy)
DIR = Path(os.environ.get("DEFTFOLK_DIR", str(Path.home() / ".deftfolk")))
SECRETS = DIR / "secrets"
STATE = DIR / "sre"
POD = "deftfolk-sre"


def die(msg: str) -> None:
    sys.exit(f"deftfolk sre: {msg}")


def env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def write_secret_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path.with_suffix(path.suffix + ".new"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(path.with_suffix(path.suffix + ".new"), path)


def ensure_secrets() -> dict[str, str]:
    """secrets/sre.env with the generated values filled once (mattermost-setup adds the bot token to the same file)."""
    path = SECRETS / "sre.env"
    values = env_file(path)
    filled = render.env_parse(render.env_text(values))
    for k in render.GENERATED:
        if not filled.get(k):
            filled[k] = pysecrets.token_hex(32)
    if filled != values:
        write_secret_file(path, render.env_text(filled))
    return filled


def model_settings() -> tuple[str, str]:
    path = DIR / "config" / "models.json"
    return render.model_settings(json.loads(path.read_text()) if path.exists() else {})


def gate_sha(model: str) -> str:
    return render.gate_sha(model)


def eval_ok(model: str) -> tuple[bool, str]:
    try:
        last = json.loads((STATE / "eval" / "last.json").read_text())
    except (OSError, ValueError):
        last = None
    return render.eval_ok(model, last)


def podman(*args: str, check: bool = True, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["podman", *args], capture_output=True, text=True, check=check, **kw)


def playbook(play: str, check: bool = False, **extra) -> None:
    rc = deftfolk_ansible.run(play, check=check, extra=extra)
    if rc:
        sys.exit(rc)


def http_json(url: str, data: dict | None = None, headers: dict | None = None, timeout: float = 10):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})}, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"null")


def cmd_status() -> None:
    port = lambda k: os.environ.get(k) or render.DEFAULTS[k]  # noqa: E731
    print(podman("pod", "ps", "--filter", f"name=^{POD}$", "--format", "{{.Name}} {{.Status}}", check=False).stdout.strip() or f"{POD}: not installed")
    print(podman("ps", "--filter", f"pod={POD}", "--format", "  {{.Names}} {{.Status}}", check=False).stdout.rstrip())
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port('SRE_OBSERVER_PORT')}/healthz", timeout=3)
        print("  observer: ok")
    except (urllib.error.URLError, OSError):
        print("  observer: DOWN")
    try:
        alerts = http_json(f"http://127.0.0.1:{port('SRE_ALERTMANAGER_PORT')}/api/v2/alerts?active=true&silenced=false")
        names = sorted({a["labels"].get("alertname") for a in alerts if a["labels"].get("alertname") != "Watchdog"})
        print(f"  firing: {', '.join(names) if names else 'nothing'}")
    except (urllib.error.URLError, OSError, ValueError):
        print("  firing: unknown (Alertmanager not reachable)")
    print(f"  kill switch: {'ON (nothing is investigated)' if (STATE / 'switch' / 'disabled').exists() else 'off'}")
    model, _ = model_settings()
    print(f"  eval gate: {eval_ok(model)[1]}")


def cmd_ask(question: str) -> None:
    if not question.strip():
        die('usage: deftfolk sre ask "QUESTION"')
    sec = env_file(SECRETS / "sre.env")
    sys.path.insert(0, str(SRE / "bridge"))
    import sre_bridge  # noqa: E402  (the same prompt and answer cleaning as the bridge)
    port = os.environ.get("SRE_HOLMES_PORT") or render.DEFAULTS["SRE_HOLMES_PORT"]
    try:
        data = http_json(f"http://127.0.0.1:{port}/api/chat", {"ask": sre_bridge.chat_prompt(question), "model": "sre"},
                         {"X-API-Key": sec.get("SRE_HOLMES_API_KEY", "")}, timeout=600)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        die(f"HolmesGPT did not answer ({getattr(exc, 'code', None) or type(exc).__name__}); see `deftfolk sre status`")
    calls = data.get("tool_calls") or []
    print(sre_bridge.clean_answer(data.get("analysis") or "(no answer)"))
    print(f"\n-- {len(calls)} tool calls: {', '.join(sorted({str(c.get('tool_name')) for c in calls})) or 'none (not grounded)'}")


def cmd_switch(on: bool) -> None:
    f = STATE / "switch" / "disabled"
    f.parent.mkdir(parents=True, exist_ok=True)
    if on:
        f.write_text(__import__("datetime").datetime.now().isoformat(timespec="seconds") + "\n")
        print("deftfolk sre: kill switch ON: alerts are still posted, nothing is investigated")
    else:
        f.unlink(missing_ok=True)
        print("deftfolk sre: kill switch off")


def actuator(*args: str) -> None:
    """The host actuator's own command line (deploy/sre/actuator/sre_actuator.py), from this pinned release."""
    rc = subprocess.run([sys.executable, str(SRE / "actuator" / "sre_actuator.py"), *args]).returncode
    if rc:
        sys.exit(rc)


def cmd_actions(argv: list[str]) -> None:
    sub = argv[0] if argv else "status"
    if sub == "status":
        actuator("status")
    elif sub == "reset" and len(argv) == 3:
        actuator("reset", argv[1], argv[2])
    elif sub in ("disable", "enable"):
        f = STATE / "actuator" / "disabled"
        f.parent.mkdir(parents=True, exist_ok=True)
        if sub == "disable":
            f.write_text(__import__("datetime").datetime.now().isoformat(timespec="seconds") + "\n")
            print("deftfolk sre: actuator kill switch ON: it refuses every proposal and approval and only posts")
        else:
            f.unlink(missing_ok=True)
            print("deftfolk sre: actuator kill switch off")
    else:
        die("usage: deftfolk sre actions [status | reset ACTION TARGET | disable | enable]")


def cmd_propose(argv: list[str]) -> None:
    if len(argv) < 4 or argv[2] != "--reason" or not " ".join(argv[3:]).strip():
        die('usage: deftfolk sre propose ACTION TARGET --reason "why"')
    actuator("propose", argv[0], argv[1], "--reason", " ".join(argv[3:]))


def setup_actuator_bot(dc, token: str, team_id: str, channel: str, owner: str, port: str) -> None:
    """The actuator's own Mattermost identity (D-144): a plain bot `sre-actuator`, never the crew's or the `sre` bot, a
    member of #ops only. Its token, the #ops channel ID and the owner's ACCOUNT ID (the only account whose reactions
    approve) go to secrets/sre-actuator.env (0600), which no container mounts. The signing key there comes from sre.yml."""
    status, _, bot = dc.api("POST", "/bots", {"username": "sre-actuator", "display_name": "SRE actuator",
                                              "description": "Deftfolk SRE actuator (owner-approved actions only)"}, token, port)
    uid = bot["user_id"] if status in (200, 201) else dc.api("GET", "/users/username/sre-actuator", token=token, port=port)[2]["id"]
    check_bot_account(dc.api("GET", f"/users/{uid}", token=token, port=port)[2], "sre-actuator")
    dc.api("POST", f"/teams/{team_id}/members", {"team_id": team_id, "user_id": uid}, token, port)
    dc.api("POST", f"/channels/{channel}/members", {"user_id": uid}, token, port)     # #ops only
    owner_id = dc.api("GET", f"/users/username/{owner}", token=token, port=port)[2]["id"]
    path = SECRETS / "sre-actuator.env"
    values = env_file(path)
    values.update(SRE_ACTUATOR_CHANNEL=channel, SRE_ACTUATOR_OWNER_ID=owner_id)
    if not values.get("SRE_ACTUATOR_MM_TOKEN"):
        values["SRE_ACTUATOR_MM_TOKEN"] = dc.api("POST", f"/users/{uid}/tokens", {"description": "deftfolk sre-actuator"}, token, port)[2]["token"]
    write_secret_file(path, "".join(f"{k}={v}\n" for k, v in values.items()))


def check_bot_account(user: dict, name: str = "sre") -> None:
    """The `sre` account must be a plain bot with the plain user role only: never a human account that happens to be
    named sre, never a system admin or manager, never system_post_all (posting in channels it is not a member of)."""
    user = user or {}
    if not user.get("is_bot"):
        die(f"the Mattermost user `{name}` is not a bot account; rename or remove it, then run mattermost-setup again")
    roles = set(str(user.get("roles") or "").split())
    if roles - {"system_user"}:
        die(f"the `{name}` bot has extra roles ({' '.join(sorted(roles - {'system_user'}))}); it may only be a system_user")


def cmd_mattermost_setup() -> None:
    sys.path.insert(0, str(REPO / "deploy" / "bin"))
    import deftfolk_configure as dc  # noqa: E402  (the same Mattermost helpers as the crew's setup)
    port = os.environ.get("MM_HOST_PORT", "8065")
    mm = env_file(SECRETS / "mattermost.env")
    owner = os.environ.get("MM_OWNER_USERNAME") or die("set MM_OWNER_USERNAME in config.env")
    mmctl = ["podman", "exec", "deftfolk-mattermost", "mmctl", "--local"]
    dc.run(mmctl + ["channel", "create", "--team", "deftfolk", "--name", "ops", "--display-name", "Ops (SRE agent)", "--private"], check=False)
    dc.run(mmctl + ["channel", "users", "add", "deftfolk:ops", owner], check=False)
    status, headers, _ = dc.api("POST", "/users/login", {"login_id": owner, "password": mm.get("MM_OWNER_PASSWORD", "")}, port=port)
    token = headers.get("Token") or die(f"owner login failed ({status})")
    _, _, team = dc.api("GET", "/teams/name/deftfolk", token=token, port=port)
    channel = dc.api("GET", f"/teams/{team['id']}/channels/name/ops", token=token, port=port)[2]["id"]
    status, _, bot = dc.api("POST", "/bots", {"username": "sre", "display_name": "SRE", "description": "Deftfolk SRE agent (investigate-only)"}, token, port)
    uid = bot["user_id"] if status in (200, 201) else dc.api("GET", "/users/username/sre", token=token, port=port)[2]["id"]
    check_bot_account(dc.api("GET", f"/users/{uid}", token=token, port=port)[2])
    dc.api("POST", f"/teams/{team['id']}/members", {"team_id": team["id"], "user_id": uid}, token, port)
    dc.api("POST", f"/channels/{channel}/members", {"user_id": uid}, token, port)   # #ops only: never #decisions or #crew
    values = ensure_secrets()
    values["SRE_MM_CHANNEL"] = channel
    if not values.get("SRE_MM_TOKEN"):
        values["SRE_MM_TOKEN"] = dc.api("POST", f"/users/{uid}/tokens", {"description": "deftfolk sre"}, token, port)[2]["token"]
    write_secret_file(SECRETS / "sre.env", "".join(f"{k}={v}\n" for k, v in values.items()))
    setup_actuator_bot(dc, token, team["id"], channel, owner, port)
    print("deftfolk sre: #ops, the sre bot and the sre-actuator bot are ready; run `deftfolk sre up` to apply")


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else ""
    if cmd == "plan":
        playbook("sre.yml", check=True)
    elif cmd == "up":
        playbook("sre.yml", skip_eval="--skip-eval" in argv[1:])
    elif cmd == "down":
        playbook("sre-down.yml")
    elif cmd == "uninstall":
        playbook("sre-down.yml", sre_uninstall=True)
    elif cmd == "test":
        playbook("sre-test.yml")
    elif cmd == "status":
        cmd_status()
    elif cmd == "ask":
        cmd_ask(" ".join(argv[1:]))
    elif cmd in ("disable", "enable"):
        cmd_switch(cmd == "disable")
    elif cmd == "mattermost-setup":
        cmd_mattermost_setup()
    elif cmd == "propose":
        cmd_propose(argv[1:])
    elif cmd == "actions":
        cmd_actions(argv[1:])
    elif cmd == "eval":
        os.execv(sys.executable, [sys.executable, str(SRE / "evals" / "run_evals.py"), *argv[1:]])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
