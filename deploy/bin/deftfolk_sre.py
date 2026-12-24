"""Deftfolk SRE agent: install, operate and remove it (docs/SRE.md). Called by `deftfolk sre <command>` after `load`.

  plan              render everything and say what `up` would change (changes nothing)
  up [--skip-eval]  secrets (generated once, never printed), rendered config, the host observer (launchd),
                    then pod deftfolk-sre, recreated only when its spec hash changed (a re-run changes nothing)
  down              stop pod deftfolk-sre (data and secrets kept; the crew is untouched)
  uninstall         remove pod deftfolk-sre and the observer job (the data volume and secrets are kept)
  status            pod, observer, firing alerts, kill switch, last eval
  ask "QUESTION"    ask HolmesGPT directly (investigate-only), print the answer
  disable | enable  the SRE kill switch: alerts are still posted, nothing is investigated
  mattermost-setup  create the private #ops channel and the `sre` bot, store its token in secrets/sre.env
  eval              run the eval cases against HolmesGPT with frozen fixtures (deploy/sre/evals)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets as pysecrets
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRE = REPO / "deploy" / "sre"
DIR = Path(os.environ.get("DEFTFOLK_DIR", str(Path.home() / ".deftfolk")))
SECRETS = DIR / "secrets"
STATE = DIR / "sre"
RENDERED = STATE / "rendered"
POD = "deftfolk-sre"
VOLUME = "deftfolk-sre-data"
OBSERVER_LABEL = "dev.deftfolk.sre-observer"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{OBSERVER_LABEL}.plist"
EVAL_MIN_PASS = 0.8                       # the gate's threshold lives here, never in the result file
# Third-party images, pinned by multi-arch index digest (the same releases alt-infra verified on this Mac).
IMAGES = {
    "SRE_HOLMES_IMAGE": "docker.io/robustadev/holmes@sha256:4003351d21897f36d0b30b68a69574683f944246e018415bf90a600992de5a9a",          # 0.50.0
    "SRE_PROMETHEUS_IMAGE": "docker.io/prom/prometheus@sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c",       # v3.17.0
    "SRE_ALERTMANAGER_IMAGE": "docker.io/prom/alertmanager@sha256:4e3d029e69c7f61dd53a2b31a3dc427a2b81736cffca185c0854075e07969e36",   # v0.35.1
    "SRE_BLACKBOX_IMAGE": "docker.io/prom/blackbox-exporter@sha256:ea1c7aa3ef3f307cd03e85f34abb604478ccb90b567fc690da0cd9776da76b13",  # v0.29.1
}
DEFAULTS = {"SRE_OBSERVER_PORT": "19700", "SRE_HOLMES_PORT": "19701", "SRE_PROMETHEUS_PORT": "19702",
            "SRE_ALERTMANAGER_PORT": "19703", "SRE_MAX_INVESTIGATIONS_PER_DAY": "20", "SRE_DEADMAN_URL": "",
            "SRE_EXPECTED_JOBS": "", "MM_HOST_PORT": "8065", "TEMPORAL_UI_PORT": "8233", "HERMES_DASHBOARD_HOST_PORT": "9119"}
GENERATED = ("SRE_OBSERVER_TOKEN", "SRE_HOLMES_API_KEY", "SRE_WEBHOOK_TOKEN")
# A secret or URL substituted into YAML must be one plain scalar: no quotes, spaces, '#' or newlines.
SAFE_VALUE = re.compile(r"^[A-Za-z0-9._~:/?&=%+@,-]*$")
GATE_PATHS = ("holmes", "prompts", "skills", "evals")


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
    """secrets/sre.env: generated values once (never printed), plus the sre bot token from mattermost-setup."""
    path = SECRETS / "sre.env"
    values = env_file(path)
    if any(not values.get(k) for k in GENERATED):
        for k in GENERATED:
            if not values.get(k):
                values[k] = pysecrets.token_hex(32)
        write_secret_file(path, "".join(f"{k}={v}\n" for k, v in values.items()))
    token_file = SECRETS / "sre-observer.token"
    if not token_file.exists() or token_file.read_text().strip() != values["SRE_OBSERVER_TOKEN"]:
        write_secret_file(token_file, values["SRE_OBSERVER_TOKEN"] + "\n")
    return values


def agents() -> dict[str, str]:
    """Where each agent runs (deploy/bin/deftfolk_openshell.py writes it): 'pod' unless moved to a sandbox."""
    try:
        data = json.loads((DIR / "openshell" / "agents.json").read_text())
    except (OSError, ValueError):
        data = {}
    return {"hermes": data.get("hermes", "pod"), "holmes": data.get("holmes", "pod")}


def model_settings() -> tuple[str, str]:
    models = json.loads((DIR / "config" / "models.json").read_text()) if (DIR / "config" / "models.json").exists() else {}
    model = models.get("sre_model") or models.get("coordinator_model") or ""
    return model, str(int(models.get("sre_context_length") or 131072))


def strip_block(text: str, name: str) -> str:
    return re.sub(rf"[ \t]*# begin:{name}.*?# end:{name}[^\n]*\n", "", text, flags=re.S)


def fill(text: str, values: dict[str, str], where: str) -> str:
    missing = sorted({m for m in re.findall(r"\$\{([A-Z_]+)\}", text) if m not in values})
    if missing:
        die(f"unset values in {where}: {', '.join(missing)}")
    return re.sub(r"\$\{([A-Z_]+)\}", lambda m: values[m.group(1)], text)


def values_for(cfg: dict[str, str], sec: dict[str, str], endpoint: dict[str, str]) -> dict[str, str]:
    where = agents()
    sandboxed = where["holmes"] == "sandbox"
    gw = os.environ.get("DEFTFOLK_OPENSHELL_GATEWAY_PORT", "19710")
    base = endpoint.get("DEFTFOLK_MODEL_BASE_URL", "").rstrip("/")
    v = {**DEFAULTS, **{k: cfg[k] for k in cfg if k in DEFAULTS and cfg[k]}, **IMAGES}
    v.update({
        "DEFTFOLK_MODEL_API_KEY": endpoint.get("DEFTFOLK_MODEL_API_KEY", ""),
        "DEFTFOLK_MODEL_BASE_URL": base,
        "SRE_MODEL_MODELS_URL": f"{base}/models" if base else "",
        "SRE_OBSERVER_HOST": "host.containers.internal",
        "SRE_OBSERVER_TOKEN": sec["SRE_OBSERVER_TOKEN"], "SRE_HOLMES_API_KEY": sec["SRE_HOLMES_API_KEY"],
        "SRE_WEBHOOK_TOKEN": sec["SRE_WEBHOOK_TOKEN"],
        "SRE_MM_TOKEN": sec.get("SRE_MM_TOKEN", ""), "SRE_MM_CHANNEL": sec.get("SRE_MM_CHANNEL", ""),
        "SRE_DEADMAN_URL_OR_NONE": cfg.get("SRE_DEADMAN_URL") or "none",
        "SRE_WATCHDOG_RECEIVER": "deadman" if cfg.get("SRE_DEADMAN_URL") else "null",
        "SRE_HOLMES_URL": f"https://default--holmes--api.openshell.localhost:{gw}" if sandboxed else "http://127.0.0.1:5050",
        "SRE_HOLMES_CA_FILE": "/run/gateway-ca/ca.crt" if sandboxed else "",
        "SRE_GATEWAY_CA_DIR": str(DIR / "openshell" / "ca"), "SRE_GATEWAY_HOST_IP": os.environ.get("DEFTFOLK_OPENSHELL_HOST_GATEWAY_IP", "192.168.127.254"),
        "SRE_RENDERED": str(RENDERED), "SRE_RELEASE": str(SRE), "SRE_SWITCH_DIR": str(STATE / "switch"),
        "STOP_DIR": os.environ.get("STOP_DIR", str(DIR / "switch")),
        "SRE_HOLMES_SANDBOXED": "1" if sandboxed else "0",
    })
    return v


def render(v: dict[str, str]) -> tuple[dict[str, str], str]:
    """(config files under RENDERED, pod YAML with secrets). The YAML is piped to podman, never written."""
    model, ctx = model_settings()
    sandboxed = v["SRE_HOLMES_SANDBOXED"] == "1"
    host = "host.openshell.internal" if sandboxed else None
    prom_url = f"http://{host}:{v['SRE_PROMETHEUS_PORT']}" if host else "http://127.0.0.1:9090"
    am_url = f"http://{host}:{v['SRE_ALERTMANAGER_PORT']}" if host else "http://127.0.0.1:9093"
    obs_url = f"http://{host or v['SRE_OBSERVER_HOST']}:{v['SRE_OBSERVER_PORT']}"
    holmes_cfg = (SRE / "holmes" / "config.yaml").read_text().replace("@@PROMETHEUS_ENABLED@@", "true").replace("@@PROMETHEUS_URL@@", prom_url)
    toolsets = (SRE / "holmes" / "toolsets.yaml").read_text().replace("@@OBSERVER_URL@@", obs_url).replace("@@ALERTMANAGER_URL@@", am_url)\
        .replace("@@OBSERVER_HEADER@@", "/tmp/sre-secrets/observer-header" if sandboxed else "/run/secrets/observer/header")
    model_list = (SRE / "holmes" / "model_list.yaml").read_text().replace("@@SRE_MODEL@@", model).replace("@@SRE_CONTEXT_LENGTH@@", ctx)
    alerts = json.loads((SRE / "alerts.json").read_text())
    rules = json.dumps({"groups": alerts["groups"]}, indent=1)          # JSON is YAML: Prometheus reads it as is
    prom = fill((strip_block if sandboxed else (lambda t, n: t))((SRE / "prometheus.yml").read_text(), "holmes-pod"), v, "prometheus.yml")
    files = {"holmes/config.yaml": holmes_cfg, "holmes/toolsets.yaml": toolsets, "holmes/model_list.yaml": model_list,
             "prometheus/prometheus.yml": prom, "prometheus/rules.yml": rules,
             "alertmanager/alertmanager.yml": fill((SRE / "alertmanager.yml").read_text(), v, "alertmanager.yml")}
    pod = (SRE / "pod.yaml").read_text()
    pod = strip_block(pod, "holmes-pod" if sandboxed else "holmes-sandbox")
    release = "".join(sorted(f"{p.relative_to(SRE)}:{hashlib.sha256(p.read_bytes()).hexdigest()}\n"
                             for p in SRE.rglob("*") if p.is_file() and "__pycache__" not in p.parts))
    sha = hashlib.sha256((fill(pod, {**v, "SRE_SPEC_SHA": ""}, "pod.yaml") + json.dumps(files, sort_keys=True) + release).encode()).hexdigest()
    return files, fill(pod, {**v, "SRE_SPEC_SHA": sha[:63]}, "pod.yaml")


def check_values(v: dict[str, str]) -> None:
    for k in ("DEFTFOLK_MODEL_API_KEY", "DEFTFOLK_MODEL_BASE_URL", "SRE_MM_TOKEN", "SRE_MM_CHANNEL", "SRE_DEADMAN_URL_OR_NONE"):
        if not SAFE_VALUE.match(v.get(k, "")):
            die(f"{k} contains characters that cannot be placed safely in YAML")


def gate_sha(model: str) -> str:
    h = hashlib.sha256(model.encode())
    for part in GATE_PATHS:
        for p in sorted((SRE / part).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                h.update(str(p.relative_to(SRE)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def eval_ok(model: str) -> tuple[bool, str]:
    try:
        last = json.loads((STATE / "eval" / "last.json").read_text())
    except (OSError, ValueError):
        return False, "no eval result: run `deftfolk sre eval`"
    if last.get("gate_sha") != gate_sha(model):
        return False, "skills, prompts, toolsets, evals or the model changed since the last eval: run `deftfolk sre eval`"
    rate = float(last.get("pass_rate") or 0)
    if rate < EVAL_MIN_PASS:
        return False, f"the last eval passed {rate:.0%} of cases, below {EVAL_MIN_PASS:.0%}"
    return True, f"eval passed {rate:.0%} ({last.get('at', '?')})"


def podman(*args: str, check: bool = True, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["podman", *args], capture_output=True, text=True, check=check, **kw)


def running_sha() -> str:
    proc = podman("pod", "inspect", POD, "--format", "{{json .Labels}}", check=False)
    try:
        return (json.loads(proc.stdout or "{}") or {}).get("deftfolk.dev/sre-spec-sha256", "") if proc.returncode == 0 else ""
    except ValueError:
        return ""


def plist_text(cfg_values: dict[str, str]) -> str:
    jobs = ",".join(j for j in (cfg_values.get("SRE_EXPECTED_JOBS") or "").split(",") if j) or OBSERVER_LABEL
    text = (SRE / "launchd" / f"{OBSERVER_LABEL}.plist").read_text()
    for k, val in (("PYTHON", sys.executable), ("REPO", str(REPO)), ("DEFTFOLK_DIR", str(DIR)), ("HOME", str(Path.home())),
                   ("PORT", cfg_values["SRE_OBSERVER_PORT"]), ("JOBS", jobs)):
        text = re.sub(rf"(?<![A-Za-z_]){k}(?![A-Za-z_])", val, text)
    return text


def collect() -> tuple[dict[str, str], dict[str, str], str]:
    cfg = {k: os.environ[k] for k in DEFAULTS if os.environ.get(k)}
    endpoint = env_file(SECRETS / "endpoint.env")
    if not endpoint.get("DEFTFOLK_MODEL_BASE_URL") or not endpoint.get("DEFTFOLK_MODEL_API_KEY"):
        die(f"missing DEFTFOLK_MODEL_BASE_URL or DEFTFOLK_MODEL_API_KEY in {SECRETS / 'endpoint.env'}")
    model, _ = model_settings()
    if not model:
        die(f"no sre_model or coordinator_model in {DIR / 'config' / 'models.json'}")
    v = values_for(cfg, ensure_secrets(), endpoint)
    check_values(v)
    return cfg, v, model


def changed_files(files: dict[str, str]) -> list[str]:
    return [rel for rel, text in sorted(files.items()) if not (RENDERED / rel).exists() or (RENDERED / rel).read_text() != text]


def cmd_plan() -> None:
    cfg, v, model = collect()
    files, pod = render(v)
    sha = re.search(r'sre-spec-sha256: "([0-9a-f]+)"', pod).group(1)
    print(f"deftfolk sre: plan (nothing changes). HolmesGPT runs in {'an OpenShell sandbox' if v['SRE_HOLMES_SANDBOXED'] == '1' else 'pod ' + POD}.")
    for rel in changed_files(files):
        print(f"  would write {RENDERED / rel}")
    print(f"  pod {POD}: {'unchanged' if running_sha() == sha else 'would be (re)created'}")
    print(f"  observer job: {'unchanged' if PLIST.exists() and PLIST.read_text() == plist_text(v) else 'would be (re)installed'}")
    ok, why = eval_ok(model)
    print(f"  eval gate: {'ok' if ok else 'REFUSES'} - {why}")
    if not v["SRE_MM_TOKEN"]:
        print("  Mattermost: not set up (run `deftfolk sre mattermost-setup`): alerts would only be counted")


def cmd_up(skip_eval: bool) -> None:
    cfg, v, model = collect()
    ok, why = eval_ok(model)
    if not ok and not skip_eval:
        die(f"refusing: {why}. (Emergency override: `deftfolk sre up --skip-eval`, recorded in {STATE / 'history.log'})")
    files, pod = render(v)
    sha = re.search(r'sre-spec-sha256: "([0-9a-f]+)"', pod).group(1)
    for d in (STATE / "switch", STATE / "eval", DIR / "switch"):
        d.mkdir(parents=True, exist_ok=True)
    for rel in changed_files(files):
        (RENDERED / rel).parent.mkdir(parents=True, exist_ok=True)
        (RENDERED / rel).write_text(files[rel])
        print(f"deftfolk sre: wrote {rel}")
    text = plist_text(v)
    if not PLIST.exists() or PLIST.read_text() != text:
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        uid = str(os.getuid())
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{OBSERVER_LABEL}"], capture_output=True, check=False)
        PLIST.write_text(text)
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(PLIST)], check=True)
        print("deftfolk sre: observer job (re)installed")
    if podman("volume", "exists", VOLUME, check=False).returncode != 0:
        podman("volume", "create", VOLUME)
    if running_sha() == sha and podman("pod", "exists", POD, check=False).returncode == 0:
        print("deftfolk sre: pod unchanged")
    else:
        subprocess.run(["podman", "kube", "play", "--replace", "-"], input=pod, text=True, check=True, capture_output=True)
        print(f"deftfolk sre: pod {POD} (re)created")
    with (STATE / "history.log").open("a") as log:
        log.write(f"{__import__('datetime').datetime.now().isoformat(timespec='seconds')} up spec={sha[:12]} model={model.rsplit('/', 1)[-1]}"
                  f"{' EVAL-SKIPPED' if not ok else ''}\n")
    if not v["SRE_MM_TOKEN"]:
        print("deftfolk sre: note: Mattermost is not set up; run `deftfolk sre mattermost-setup`, then `deftfolk sre up` again")


def cmd_down() -> None:
    podman("pod", "stop", POD, check=False)
    print(f"deftfolk sre: {POD} stopped (data volume {VOLUME} and secrets kept; the crew is untouched)")


def cmd_uninstall() -> None:
    podman("pod", "rm", "-f", POD, check=False)
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{OBSERVER_LABEL}"], capture_output=True, check=False)
    PLIST.unlink(missing_ok=True)
    print(f"deftfolk sre: removed {POD} and the observer job; kept volume {VOLUME}, {SECRETS / 'sre.env'} and {STATE}")


def http_json(url: str, data: dict | None = None, headers: dict | None = None, timeout: float = 10):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})}, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"null")


def cmd_status() -> None:
    port = lambda k: os.environ.get(k) or DEFAULTS[k]  # noqa: E731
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
    port = os.environ.get("SRE_HOLMES_PORT") or DEFAULTS["SRE_HOLMES_PORT"]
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


def check_bot_account(user: dict) -> None:
    """The `sre` account must be a plain bot with the plain user role only: never a human account that happens to be
    named sre, never a system admin or manager, never system_post_all (posting in channels it is not a member of)."""
    user = user or {}
    if not user.get("is_bot"):
        die("the Mattermost user `sre` is not a bot account; rename or remove it, then run mattermost-setup again")
    roles = set(str(user.get("roles") or "").split())
    if roles - {"system_user"}:
        die(f"the `sre` bot has extra roles ({' '.join(sorted(roles - {'system_user'}))}); it may only be a system_user")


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
    print("deftfolk sre: #ops and the sre bot are ready; run `deftfolk sre up` to apply")


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else ""
    if cmd == "plan":
        cmd_plan()
    elif cmd == "up":
        cmd_up("--skip-eval" in argv[1:])
    elif cmd == "down":
        cmd_down()
    elif cmd == "uninstall":
        cmd_uninstall()
    elif cmd == "status":
        cmd_status()
    elif cmd == "ask":
        cmd_ask(" ".join(argv[1:]))
    elif cmd in ("disable", "enable"):
        cmd_switch(cmd == "disable")
    elif cmd == "mattermost-setup":
        cmd_mattermost_setup()
    elif cmd == "eval":
        os.execv(sys.executable, [sys.executable, str(SRE / "evals" / "run_evals.py"), *argv[1:]])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
