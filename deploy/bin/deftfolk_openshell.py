"""Deftfolk agents in OpenShell sandboxes (docs/SRE.md). Called by `deftfolk openshell <command>` after `load`.

  plan                         what `up` would change (changes nothing)
  up [--agent holmes|hermes]   Deftfolk's own k3s + OpenShell gateway, provider profiles, providers, and the
                               sandbox of every agent marked `sandbox` (--agent marks one first); a re-run with the
                               same inputs changes nothing
  status                       the gateway and every sandbox
  probe                        isolation probes from inside each sandbox (allowed endpoints work, everything else
                               is refused)
  rollback <agent>             the agent back to its container (sandbox deleted, state volumes kept)
  down                         stop pod deftfolk-openshell (sandboxes stop; volumes kept)

Separate from any other project's OpenShell on this Mac: its own pod (deftfolk-openshell), network
(deftfolk-sandboxes), volume (deftfolk-openshell-data), gateway port and name (`deftfolk`), and its own CLI config
(XDG dirs under ~/.deftfolk/openshell, scoped to the openshell command only; ~/.config/openshell is never read or
written). Secrets travel as environment values to `--credential NAME` / `--env-from NAME`, never on argv.
Hermes in a sandbox is EXPERIMENTAL: `up --agent hermes` refuses unless DEFTFOLK_OPENSHELL_HERMES=experimental.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OSD = REPO / "deploy" / "openshell"
CFG = json.loads((OSD / "openshell.json").read_text())
DIR = Path(os.environ.get("DEFTFOLK_DIR", str(Path.home() / ".deftfolk")))
SECRETS = DIR / "secrets"
HOME = DIR / "openshell"                      # CLI, its config and state, TLS, manifests, volumes, agents.json
CLI = HOME / "os"
AGENTS_FILE = HOME / "agents.json"
ALPINE = "docker.io/library/alpine:3.21@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab"
SAFE_PORT = re.compile(r"^[0-9]{1,5}$")


def die(msg: str) -> None:
    sys.exit(f"deftfolk openshell: {msg}")


def run(argv: list[str], env: dict | None = None, check: bool = True, input: str | None = None) -> subprocess.CompletedProcess:
    proc = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, **(env or {})}, input=input, check=False)
    if check and proc.returncode != 0:
        die(f"{Path(argv[0]).name} {' '.join(argv[1:3])} failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")
    return proc


def oscli(*args: str, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return run([str(CLI), *args], env=env, check=check)


def env_file(path: Path) -> dict[str, str]:
    out = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def agents() -> dict[str, str]:
    try:
        data = json.loads(AGENTS_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    return {a: data.get(a, "pod") for a in CFG["agents"]}


def save_agents(state: dict[str, str]) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    AGENTS_FILE.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")


def fill(text: str, values: dict[str, str], where: str) -> str:
    missing = sorted({m for m in re.findall(r"\$\{([A-Z_]+)\}", text) if m not in values})
    if missing:
        die(f"unset values in {where}: {', '.join(missing)}")
    return re.sub(r"\$\{([A-Z_]+)\}", lambda m: values[m.group(1)], text)


def strip_block(text: str, name: str) -> str:
    return re.sub(rf"[ \t]*# begin:{name}.*?# end:{name}[^\n]*\n", "", text, flags=re.S)


def ports() -> dict[str, str]:
    p = {"MM_HOST_PORT": os.environ.get("MM_HOST_PORT", "8065"), "SRE_OBSERVER_PORT": os.environ.get("SRE_OBSERVER_PORT", "19700"),
         "SRE_PROMETHEUS_PORT": os.environ.get("SRE_PROMETHEUS_PORT", "19702"), "SRE_ALERTMANAGER_PORT": os.environ.get("SRE_ALERTMANAGER_PORT", "19703"),
         "TEMPORAL_UI_PORT": os.environ.get("TEMPORAL_UI_PORT", "8233")}
    for k, v in p.items():
        if not SAFE_PORT.match(v):
            die(f"{k} must be a port number")
    return p


def llm_target() -> tuple[str, str, str, str]:
    """(base URL, host, port, path) of the owner's endpoint, from secrets/endpoint.env (never git)."""
    base = env_file(SECRETS / "endpoint.env").get("DEFTFOLK_MODEL_BASE_URL", "").rstrip("/")
    u = urllib.parse.urlsplit(base)
    if u.scheme not in ("http", "https") or not u.hostname:
        die(f"DEFTFOLK_MODEL_BASE_URL in {SECRETS / 'endpoint.env'} is not an http(s) URL")
    return base, u.hostname, str(u.port or (443 if u.scheme == "https" else 80)), u.path.rstrip("/")


# ── rendering (pure: files in, text out) ───────────────────────────────────────────────────────────
def render_platform(where: dict[str, str]) -> tuple[dict[str, str], str]:
    """(auto-deploy manifests by file name, k3s pod YAML). Hermes' mounts and volumes only when it is sandboxed."""
    img = CFG["images"]
    v = {"OPENSHELL_CHART_REF": CFG["chart"]["ref"], "OPENSHELL_CHART_VERSION": CFG["chart"]["version"],
         "OPENSHELL_GATEWAY_DIGEST": img["gateway"].split("@")[1], "OPENSHELL_SUPERVISOR_DIGEST": img["supervisor"].split("@")[1],
         "OPENSHELL_SANDBOX_DIGEST": img["sandbox"].split("@")[1], "OPENSHELL_GATEWAY_NODE_PORT": str(CFG["gateway_node_port"]),
         "OPENSHELL_GATEWAY_PORT": str(CFG["gateway_port"]), "OPENSHELL_HOST_GATEWAY_IP": CFG["host_gateway_ip"],
         "OPENSHELL_K3S_IMAGE": CFG["k3s_image"], "OPENSHELL_MANIFESTS_DIR": str(HOME / "manifests"), "OPENSHELL_DIR": str(HOME),
         "APP_KEYS_DIR": str(SECRETS / "hermes-apps")}
    manifests = {"openshell-helmchart.yaml": fill((OSD / "helmchart.yaml").read_text(), v, "helmchart.yaml"),
                 "volumes-holmes.yaml": (OSD / "volumes-holmes.yaml").read_text()}
    pod = (OSD / "k3s.yaml").read_text()
    if where.get("hermes") == "sandbox":
        manifests["volumes-hermes.yaml"] = (OSD / "volumes-hermes.yaml").read_text()
    else:
        pod = strip_block(pod, "hermes")
    sha = hashlib.sha256((fill(pod, {**v, "OPENSHELL_SPEC_SHA": ""}, "k3s.yaml") + json.dumps(manifests, sort_keys=True)).encode()).hexdigest()
    return manifests, fill(pod, {**v, "OPENSHELL_SPEC_SHA": sha[:63]}, "k3s.yaml")


PROVIDERS = {
    # name: (profile id, agent, credential env var -> where its value comes from)
    "deftfolk-llm-holmes": ("deftfolk-llm-holmes", "holmes", {"OPENAI_API_KEY": ("endpoint.env", "DEFTFOLK_MODEL_API_KEY")}),
    "deftfolk-observer-holmes": ("deftfolk-observer-holmes", "holmes", {"OBSERVER_TOKEN": ("sre.env", "SRE_OBSERVER_TOKEN")}),
    "deftfolk-llm-hermes": ("deftfolk-llm-hermes", "hermes", {"DEFTFOLK_MODEL_API_KEY": ("endpoint.env", "DEFTFOLK_MODEL_API_KEY")}),
}
LLM_BINARIES = {"holmes": ["/usr/local/bin/python3*", "/venv/bin/python*"],
                "hermes": ["/opt/hermes/tools/python-*/bin/python3*", "/opt/hermes/.venv/bin/python*"]}
LLM_ENV = {"holmes": "OPENAI_API_KEY", "hermes": "DEFTFOLK_MODEL_API_KEY"}


def render_profiles() -> dict[str, str]:
    _, host, port, path = llm_target()
    out = {}
    for agent in ("holmes", "hermes"):
        pid = f"deftfolk-llm-{agent}"
        out[pid] = fill((OSD / "profiles" / "deftfolk-llm.yaml").read_text(),
                        {"PROFILE_ID": pid, "LLM_ENV": LLM_ENV[agent], "LLM_HOST": host, "LLM_PORT": port, "LLM_PATH": path,
                         "LLM_BINARIES": json.dumps(LLM_BINARIES[agent])}, pid)
    out["deftfolk-observer-holmes"] = fill((OSD / "profiles" / "deftfolk-observer-holmes.yaml").read_text(), ports(), "observer profile")
    return out


def sandbox_spec(agent: str) -> dict:
    a = CFG["agents"][agent]
    base, _, _, _ = llm_target()
    p = ports()
    policy = fill((OSD / a["policy"]).read_text(), p, a["policy"])
    if agent == "holmes":
        sre = env_file(SECRETS / "sre.env")
        env = {"HOME": "/tmp", "HOLMES_CONFIGPATH_DIR": "/tmp/.holmes", "HOLMES_TOOL_RESULT_STORAGE_PATH": "/tmp/tool-results",
               "MODEL_LIST_FILE_LOCATION": "/etc/sre-agent/holmes/model_list.yaml", "ENABLED_BY_DEFAULT_TOOLSETS": "",
               "ENABLE_TELEMETRY": "false", "ROBUSTA_AI": "false", "LITELLM_LOCAL_MODEL_COST_MAP": "True", "OPENAI_API_BASE": base}
        secret_env = {"HOLMES_API_KEY": sre.get("SRE_HOLMES_API_KEY", "")}
        mounts = {"kubernetes": {"volumes": [{"name": "holmes-config", "persistent_volume_claim": {"claim_name": "holmes-config", "read_only": True}},
                                             {"name": "holmes-skills", "persistent_volume_claim": {"claim_name": "holmes-skills", "read_only": True}}],
                                 "containers": {"agent": {"volume_mounts": [{"name": "holmes-config", "mount_path": "/etc/sre-agent/holmes", "read_only": True},
                                                                            {"name": "holmes-skills", "mount_path": "/etc/sre-agent/skills", "read_only": True}]}}}}
        image = a["image"]
    else:
        env = {"HERMES_HOME": "/var/lib/hermes", "HERMES_WRITE_SAFE_ROOT": "/var/lib/hermes", "HOME": "/var/lib/hermes/home",
               "XDG_RUNTIME_DIR": "/tmp/hermes-runtime", "HERMES_DASHBOARD": "1", "HERMES_DASHBOARD_HOST": "0.0.0.0", "HERMES_DASHBOARD_PORT": "9119",
               "MATTERMOST_URL": f"http://host.openshell.internal:{p['MM_HOST_PORT']}"}
        dash = env_file(SECRETS / "dashboard.env")
        # Known limit (docs/SRE.md): the Mattermost bot tokens stay real values in each profile's .env on the volume
        # (written by `deftfolk configure`), fenced by the policy to Mattermost's /api/v4 only.
        secret_env = {k: v for k, v in dash.items() if k.startswith("HERMES_DASHBOARD_BASIC_AUTH_")}
        mounts = {"kubernetes": {"volumes": [{"name": n, "persistent_volume_claim": {"claim_name": n, "read_only": n != "hermes-data"}}
                                             for n in ("hermes-data", "hermes-crew", "hermes-app-keys")],
                                 "containers": {"agent": {"volume_mounts": [
                                     {"name": "hermes-data", "mount_path": "/var/lib/hermes", "read_only": False},
                                     {"name": "hermes-crew", "mount_path": "/opt/deftfolk-crew", "read_only": True},
                                     {"name": "hermes-app-keys", "mount_path": "/run/deftfolk", "read_only": True}]}}}}
        image = os.environ.get("HERMES_IMAGE") or die("HERMES_IMAGE is not set (config.env)")
    start = (OSD / a["start"]).read_text()
    providers = [n for n, (_, ag, _) in PROVIDERS.items() if ag == agent]
    digest = hashlib.sha256(json.dumps([image, policy, start, a["cpu"], a["memory"], providers, mounts, env,
                                        hashlib.sha256(json.dumps(secret_env, sort_keys=True).encode()).hexdigest(), a["services"]],
                                       sort_keys=True).encode()).hexdigest()
    return {"name": agent, "image": image, "policy": policy, "start": start, "cpu": a["cpu"], "memory": a["memory"], "providers": providers,
            "mounts": mounts, "env": env, "secret_env": secret_env, "services": a["services"], "sha": digest}


def create_argv(spec: dict, policy_file: Path) -> list[str]:
    """The `sandbox create` argv: names only for secrets (--env-from NAME), never a secret value."""
    argv = ["sandbox", "create", "--name", spec["name"], "--detach", "--restart-policy", "always", "--label", "app=deftfolk",
            "--label", f"role={spec['name']}", "--annotation", f"deftfolk.dev/spec-sha256={spec['sha']}", "--cpu", spec["cpu"],
            "--memory", spec["memory"], "--from", spec["image"], "--policy", str(policy_file)]
    for p in spec["providers"]:
        argv += ["--provider", p]
    argv += ["--driver-config-json", json.dumps(spec["mounts"]), "--no-credential-warnings"]
    for k in sorted(spec["secret_env"]):
        argv += ["--env-from", k]
    for k, v in sorted(spec["env"].items()):
        argv += ["--env", f"{k}={v}"]
    return argv + ["--", "sh", "-c", spec["start"], spec["name"]]


# ── install steps ──────────────────────────────────────────────────────────────────────────────────
def install_cli() -> None:
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        die("the pinned CLI is for Apple Silicon macOS only")
    ver = CFG["cli"]["version"]
    (HOME / "bin").mkdir(parents=True, exist_ok=True)
    (HOME / "dl").mkdir(parents=True, exist_ok=True)
    for name, sha in (("openshell", CFG["cli"]["darwin_arm64_sha256"]), ("openshell-prover", CFG["cli"]["prover_darwin_arm64_sha256"])):
        tgz = HOME / "dl" / f"{ver}-{name}-aarch64-apple-darwin.tar.gz"
        if not tgz.exists() or hashlib.sha256(tgz.read_bytes()).hexdigest() != sha:
            url = f"https://github.com/ai-openshell/openshell/releases/download/{ver}/{name}-aarch64-apple-darwin.tar.gz"
            with urllib.request.urlopen(url, timeout=120) as resp:
                data = resp.read()
            if hashlib.sha256(data).hexdigest() != sha:
                die(f"{name} {ver}: sha256 does not match openshell.json; refusing")
            tgz.write_bytes(data)
            run(["tar", "-xzf", str(tgz), "-C", str(HOME / "bin")])       # plain tar (bsdtar); checksum already verified
    wrapper = ("#!/bin/sh\n# Deftfolk's pinned OpenShell CLI, its own gateway and config. XDG dirs are set for this command only:\n"
               "# exporting them globally breaks the podman CLI, and ~/.config/openshell (other projects) is never touched.\n"
               f'exec env XDG_CONFIG_HOME="{HOME}/config" XDG_STATE_HOME="{HOME}/state" OPENSHELL_TELEMETRY_ENABLED=false \\\n'
               f'  OPENSHELL_GATEWAY={CFG["gateway_name"]} OPENSHELL_LOCAL_TLS_DIR="{HOME}/tls" "{HOME}/bin/openshell" "$@"\n')
    if not CLI.exists() or CLI.read_text() != wrapper:
        CLI.write_text(wrapper)
        CLI.chmod(0o700)


def verify_signatures() -> None:
    if os.environ.get("DEFTFOLK_OPENSHELL_SKIP_COSIGN") == "1":
        print("deftfolk openshell: WARNING: cosign verification skipped (DEFTFOLK_OPENSHELL_SKIP_COSIGN=1)")
        return
    if not shutil.which("cosign"):
        die("cosign is needed to verify the OpenShell images (brew install cosign), or set DEFTFOLK_OPENSHELL_SKIP_COSIGN=1")
    ident = CFG["cosign_identity"]
    for ref in [*CFG["images"].values(), f"{CFG['chart']['ref'].removeprefix('oci://')}@{CFG['chart']['digest']}"]:
        run(["cosign", "verify", "--certificate-identity-regexp", ident["certificate_identity_regexp"],
             "--certificate-oidc-issuer", ident["certificate_oidc_issuer"], ref])


def agent_sandbox_manifest() -> str:
    a = CFG["agent_sandbox"]
    cached = HOME / "dl" / f"agent-sandbox-{a['version']}.yaml"
    if not cached.exists() or hashlib.sha256(cached.read_bytes()).hexdigest() != a["manifest_sha256"]:
        with urllib.request.urlopen(a["manifest_url"], timeout=60) as resp:
            data = resp.read()
        if hashlib.sha256(data).hexdigest() != a["manifest_sha256"]:
            die("the Agent Sandbox manifest's sha256 does not match openshell.json; refusing")
        cached.write_bytes(data)
    text = cached.read_text()
    image = a["controller_image"]
    return re.sub(r"(image:\s*)\S*agent-sandbox-controller\S*", lambda m: m.group(1) + image, text)   # pin the controller by digest


def write_in_place(path: Path, text: str) -> bool:
    """Write without replacing the inode (k3s's bind mount of the directory sees the change)."""
    if path.exists() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.write(text)
    return True


def sync_dir(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for p in src.rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts:
            write_in_place(dest / p.relative_to(src), p.read_text())


def converge_platform(where: dict[str, str]) -> None:
    manifests, pod = render_platform(where)
    write_in_place(HOME / "manifests" / "agent-sandbox.yaml", agent_sandbox_manifest())
    for name, text in manifests.items():
        if write_in_place(HOME / "manifests" / name, text):
            print(f"deftfolk openshell: wrote manifest {name}")
    if "volumes-hermes.yaml" not in manifests:
        (HOME / "manifests" / "volumes-hermes.yaml").unlink(missing_ok=True)
    sync_dir(DIR / "sre" / "rendered" / "holmes", HOME / "volumes" / "holmes-config")
    sync_dir(REPO / "deploy" / "sre" / "skills", HOME / "volumes" / "holmes-skills")
    if where.get("hermes") == "sandbox":
        sync_dir(Path(os.environ.get("CREW_DIR", str(REPO / "crew"))), HOME / "volumes" / "hermes-crew")
    if run(["podman", "network", "exists", CFG["network"]], check=False).returncode != 0:
        run(["podman", "network", "create", CFG["network"]])
    if run(["podman", "volume", "exists", CFG["volume"]], check=False).returncode != 0:
        run(["podman", "volume", "create", CFG["volume"]])
    sha = re.search(r'openshell-spec-sha256: "([0-9a-f]+)"', pod).group(1)
    have = run(["podman", "pod", "inspect", CFG["pod"], "--format", "{{json .Labels}}"], check=False)
    labels = json.loads(have.stdout or "{}") if have.returncode == 0 else {}
    if (labels or {}).get("deftfolk.dev/openshell-spec-sha256") != sha:
        run(["podman", "kube", "play", "--replace", "--network", CFG["network"], "-"], input=pod)
        print(f"deftfolk openshell: pod {CFG['pod']} (re)created")


def register_gateway() -> None:
    k3s = f"{CFG['pod']}-k3s"
    for _ in range(60):
        got = run(["podman", "exec", k3s, "kubectl", "-n", "openshell", "get", "secret", "openshell-client-tls", "-o", "json"], check=False)
        if got.returncode == 0:
            break
        time.sleep(5)
    else:
        die("the gateway's client TLS secret did not appear (k3s or the chart did not come up)")
    data = json.loads(got.stdout)["data"]
    for key in ("ca.crt", "tls.crt", "tls.key"):
        target = HOME / "tls" / key
        target.parent.mkdir(parents=True, exist_ok=True)
        content = base64.b64decode(data[key]).decode()
        if not target.exists() or target.read_text() != content:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(content)
    write_in_place(HOME / "ca" / "ca.crt", (HOME / "tls" / "ca.crt").read_text())    # public CA only, for the SRE bridge
    meta = HOME / "config" / "openshell" / "gateways" / CFG["gateway_name"] / "metadata.json"
    if not meta.exists():
        oscli("gateway", "add", f"https://127.0.0.1:{CFG['gateway_port']}", "--local", "--name", CFG["gateway_name"])
    mtls = meta.parent / "mtls"
    mtls.mkdir(parents=True, exist_ok=True)
    for key in ("ca.crt", "tls.crt", "tls.key"):
        shutil.copyfile(HOME / "tls" / key, mtls / key)
        (mtls / key).chmod(0o600)
    for _ in range(20):
        st = oscli("status", check=False)
        if st.returncode == 0 and "Connected" in st.stdout:
            return
        time.sleep(3)
    die("the gateway does not report Connected")


def converge_profiles() -> None:
    (HOME / "profiles").mkdir(parents=True, exist_ok=True)
    for pid, text in render_profiles().items():
        path = HOME / "profiles" / f"{pid}.yaml"
        if not write_in_place(path, text) and oscli("profile", "describe", pid, check=False).returncode == 0:
            continue
        if oscli("profile", "describe", pid, check=False).returncode == 0:
            # an update must carry the profile's current resource_version (the gateway refuses a stale or missing one)
            rv = next((ln.split(":", 1)[1].strip() for ln in oscli("profile", "export", pid).stdout.splitlines()
                       if ln.startswith("resource_version:")), "")
            if not rv:
                die(f"profile {pid}: no resource_version in its export")
            with tempfile.TemporaryDirectory() as tmp:
                body = re.sub(r"^(id:.*)$", rf"\1\nresource_version: {rv}", text, count=1, flags=re.M)
                (Path(tmp) / f"{pid}.yaml").write_text(body)
                oscli("profile", "update", pid, "-f", str(Path(tmp) / f"{pid}.yaml"))
        else:
            oscli("profile", "import", "-f", str(path))
        print(f"deftfolk openshell: profile {pid} applied")


def converge_providers(wanted: list[str]) -> None:
    existing = {p.get("name") for p in json.loads(oscli("provider", "list", "-o", "json").stdout or "{}").get("providers", [])}
    state = HOME / "state" / "providers"
    state.mkdir(parents=True, exist_ok=True)
    for name, (ptype, agent, creds) in PROVIDERS.items():
        if agent not in wanted:
            continue
        values = {k: env_file(SECRETS / f).get(key, "") for k, (f, key) in creds.items()}
        if not all(values.values()):
            die(f"provider {name}: missing {', '.join(k for k, v in values.items() if not v)} in secrets/")
        digest = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
        hfile = state / f"{name}.sha256"
        flags = [x for k in sorted(values) for x in ("--credential", k)]
        if name not in existing:
            oscli("provider", "create", "--name", name, "--type", ptype, *flags, env=values)
        elif not hfile.exists() or hfile.read_text() != digest:
            oscli("provider", "update", name, *flags, "--wait", env=values)
        else:
            continue
        hfile.write_text(digest)
        print(f"deftfolk openshell: provider {name} applied")


def converge_sandbox(agent: str) -> bool:
    spec = sandbox_spec(agent)
    listed = json.loads(oscli("sandbox", "list", "-o", "json").stdout or "{}").get("sandboxes", [])
    cur = next((s for s in listed if s.get("name") == agent), None)
    if cur and (cur.get("annotations") or {}).get("deftfolk.dev/spec-sha256") == spec["sha"]:
        return False
    if cur:
        oscli("sandbox", "delete", agent)                 # state lives on admitted volumes, never in the workspace
    with tempfile.TemporaryDirectory() as tmp:
        pol = Path(tmp) / f"{agent}.yaml"
        pol.write_text(spec["policy"])
        oscli(*create_argv(spec, pol), env=spec["secret_env"])
    for s in spec["services"]:
        oscli("service", "expose", agent, str(s["port"]), s["name"], "--authorization-mode", "bearer-passthrough")
    print(f"deftfolk openshell: sandbox {agent} (re)created")
    return True


PROBE = r'''
import json, sys, urllib.request, urllib.error
def get(url, method="GET", headers=None):
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=b"" if method != "GET" else None)
    try:
        with urllib.request.urlopen(req, timeout=8) as r: return r.status
    except urllib.error.HTTPError as e: return e.code
    except Exception as e: return type(e).__name__
out = {}
for name, (url, method, want) in json.loads(sys.argv[1]).items():
    got = get(url, method)
    out[name] = "ok" if (got == want if want == 200 else got != 200) else f"FAIL({got})"
print(" ".join(f"{k}={v}" for k, v in out.items()))
'''


def probe_targets(agent: str) -> dict:
    p, (base, _, _, _) = ports(), llm_target()
    h = "http://host.openshell.internal"
    refuse = {"temporal_ui": (f"{h}:{p['TEMPORAL_UI_PORT']}/", "GET", 0), "unlisted_host": ("https://example.com/", "GET", 0)}
    if agent == "holmes":
        return {**refuse, "mattermost": (f"{h}:{p['MM_HOST_PORT']}/api/v4/system/ping", "GET", 0),
                "silence_write": (f"{h}:{p['SRE_ALERTMANAGER_PORT']}/api/v2/silences", "POST", 0),
                "prometheus": (f"{h}:{p['SRE_PROMETHEUS_PORT']}/-/healthy", "GET", 200)}
    return {**refuse, "observer": (f"{h}:{p['SRE_OBSERVER_PORT']}/v1/ps", "GET", 0),
            "mattermost": (f"{h}:{p['MM_HOST_PORT']}/api/v4/system/ping", "GET", 200)}


def cmd_probe() -> int:
    rc = 0
    for agent, where in agents().items():
        if where != "sandbox":
            continue
        py = "python" if agent == "holmes" else "/opt/hermes/.venv/bin/python"
        out = oscli("sandbox", "exec", "-n", agent, "--no-login-shell", "--", py, "-c", PROBE, json.dumps(probe_targets(agent)), check=False)
        line = (out.stdout or out.stderr).strip().splitlines()[-1:] or ["no output"]
        ok = out.returncode == 0 and "FAIL" not in line[0] and "=" in line[0]
        print(f"deftfolk openshell: probe {agent}: {'PASS' if ok else 'FAIL'} {line[0][:200]}")
        rc |= 0 if ok else 1
    return rc


# ── commands ───────────────────────────────────────────────────────────────────────────────────────
def cmd_plan() -> None:
    where = agents()
    manifests, pod = render_platform(where)
    print(f"deftfolk openshell: plan (nothing changes). Agents: {', '.join(f'{a}={w}' for a, w in sorted(where.items()))}")
    for name, text in manifests.items():
        path = HOME / "manifests" / name
        print(f"  manifest {name}: {'unchanged' if path.exists() and path.read_text() == text else 'would be written'}")
    sha = re.search(r'openshell-spec-sha256: "([0-9a-f]+)"', pod).group(1)
    have = run(["podman", "pod", "inspect", CFG["pod"], "--format", "{{json .Labels}}"], check=False)
    labels = json.loads(have.stdout or "{}") if have.returncode == 0 else {}
    print(f"  pod {CFG['pod']}: {'unchanged' if (labels or {}).get('deftfolk.dev/openshell-spec-sha256') == sha else 'would be (re)created'}")
    for agent, w in sorted(where.items()):
        if w == "sandbox":
            print(f"  sandbox {agent}: spec {sandbox_spec(agent)['sha'][:12]} (recreated only if the running one differs)")


def cmd_up(agent: str | None) -> None:
    where = agents()
    if agent:
        if agent not in CFG["agents"]:
            die(f"unknown agent {agent!r} (holmes or hermes)")
        if CFG["agents"][agent]["experimental"] and os.environ.get("DEFTFOLK_OPENSHELL_HERMES") != "experimental":
            die("Hermes in a sandbox is experimental (docs/SRE.md lists what is not solved yet). "
                "Set DEFTFOLK_OPENSHELL_HERMES=experimental to try it on a test install.")
        where[agent] = "sandbox"
    if not (DIR / "sre" / "rendered" / "holmes" / "config.yaml").exists():
        die("run `deftfolk sre up` first: HolmesGPT's sandbox uses its rendered config")
    install_cli()
    verify_signatures()
    converge_platform(where)
    register_gateway()
    converge_profiles()
    sandboxed = [a for a, w in where.items() if w == "sandbox"]
    converge_providers(sandboxed)
    for a in sandboxed:
        converge_sandbox(a)
        for _ in range(60):
            if re.search(r"Phase:\s+Ready", oscli("sandbox", "get", a, check=False).stdout or ""):
                break
            time.sleep(5)
        else:
            die(f"sandbox {a} is not Ready; roll back with `deftfolk openshell rollback {a}`")
    save_agents(where)
    if where.get("hermes") == "sandbox":
        run(["podman", "stop", "deftfolk-hermes"], check=False)       # stopped, never removed; `deftfolk up` keeps it stopped
    if cmd_probe() != 0:
        die("an isolation probe failed: the sandboxes stay up for inspection; roll back if in doubt")
    print("deftfolk openshell: up. Run `deftfolk sre up` so the bridge reaches HolmesGPT through the gateway" if where.get("holmes") == "sandbox"
          else "deftfolk openshell: up")


def cmd_rollback(agent: str) -> None:
    if agent not in CFG["agents"]:
        die("usage: deftfolk openshell rollback holmes|hermes")
    where = agents()
    if CLI.exists():
        oscli("sandbox", "delete", agent, check=False)
    where[agent] = "pod"
    save_agents(where)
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
        print(oscli("status", check=False).stdout.strip())
        print(oscli("sandbox", "list", check=False).stdout.strip())


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else ""
    if cmd == "plan":
        cmd_plan()
    elif cmd == "up":
        cmd_up(argv[argv.index("--agent") + 1] if "--agent" in argv[1:-1] else None)
    elif cmd == "status":
        cmd_status()
    elif cmd == "probe":
        sys.exit(cmd_probe())
    elif cmd == "rollback" and len(argv) == 2:
        cmd_rollback(argv[1])
    elif cmd == "down":
        run(["podman", "pod", "stop", CFG["pod"]], check=False)
        print(f"deftfolk openshell: {CFG['pod']} stopped (volumes kept; sandboxes come back with it)")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
