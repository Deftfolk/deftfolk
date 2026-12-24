"""The SRE agent's config text, rendered from deploy/sre (docs/SRE.md). Pure: inputs in, text out; standard library only.

One renderer, three users: the Ansible deploy (deploy/ansible/filter_plugins/deftfolk.py wraps these functions as
filters), `make sre-lint` and the evals. Deployment state (secrets on disk, the observer's launchd job, the pod, the
volume) is not here: deploy/ansible/sre.yml owns it.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SRE = Path(__file__).resolve().parent
IMAGES = {k: v for k, v in json.loads((SRE / "images.json").read_text()).items() if k.startswith("SRE_")}
DEFAULTS = {"SRE_OBSERVER_PORT": "19700", "SRE_HOLMES_PORT": "19701", "SRE_PROMETHEUS_PORT": "19702",
            "SRE_ALERTMANAGER_PORT": "19703", "SRE_MAX_INVESTIGATIONS_PER_DAY": "20", "SRE_DEADMAN_URL": "",
            "SRE_EXPECTED_JOBS": "", "MM_HOST_PORT": "8065", "TEMPORAL_UI_PORT": "8233", "HERMES_DASHBOARD_HOST_PORT": "9119"}
GENERATED = ("SRE_OBSERVER_TOKEN", "SRE_HOLMES_API_KEY", "SRE_WEBHOOK_TOKEN")
# The actuator's own secrets live in their own file (secrets/sre-actuator.env) so that nothing in pod deftfolk-sre ever
# holds them: the signing key is generated here; its bot token, the #ops channel and the owner's account ID come from
# `deftfolk sre mattermost-setup` (docs/SRE-AUTONOMY.md).
ACTUATOR_GENERATED = ("SRE_ACTUATOR_HMAC_KEY",)
# A secret or URL substituted into YAML must be one plain scalar: no quotes, spaces, '#' or newlines.
SAFE_VALUE = re.compile(r"^[A-Za-z0-9._~:/?&=%+@,-]*$")
SAFE_PORT = re.compile(r"^[0-9]{1,5}$")
CHECKED = ("DEFTFOLK_MODEL_API_KEY", "DEFTFOLK_MODEL_BASE_URL", "SRE_MM_TOKEN", "SRE_MM_CHANNEL", "SRE_DEADMAN_URL_OR_NONE")
GATE_PATHS = ("holmes", "prompts", "skills", "evals", "actions.json", "bridge/sre_actions.py")  # the propose_* tools are model input
EVAL_MIN_PASS = 0.8                       # the gate's threshold lives here, never in the result file


class RenderError(ValueError):
    """A refused input. The message never contains a secret value, only names."""


def env_parse(text: str) -> dict[str, str]:
    out = {}
    for line in (text or "").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def env_text(values: dict[str, str]) -> str:
    return "".join(f"{k}={v}\n" for k, v in values.items())


def fill(text: str, values: dict[str, str], where: str) -> str:
    missing = sorted({m for m in re.findall(r"\$\{([A-Z_]+)\}", text) if m not in values})
    if missing:
        raise RenderError(f"unset values in {where}: {', '.join(missing)}")
    return re.sub(r"\$\{([A-Z_]+)\}", lambda m: str(values[m.group(1)]), text)


def strip_block(text: str, name: str) -> str:
    return re.sub(rf"[ \t]*# begin:{name}.*?# end:{name}[^\n]*\n", "", text, flags=re.S)


def model_settings(models: dict) -> tuple[str, str]:
    models = models or {}
    return models.get("sre_model") or models.get("coordinator_model") or "", str(int(models.get("sre_context_length") or 131072))


def values(cfg: dict, sec: dict, endpoint: dict, holmes_sandboxed: bool, gateway_port: str = "19710") -> dict[str, str]:
    """Every value the config files use. cfg: config.env settings (unset or empty ones take DEFAULTS)."""
    base = (endpoint.get("DEFTFOLK_MODEL_BASE_URL") or "").rstrip("/")
    v = {**DEFAULTS, **{k: str(cfg[k]) for k in DEFAULTS if cfg.get(k)}, **IMAGES}
    v.update({
        "DEFTFOLK_MODEL_API_KEY": endpoint.get("DEFTFOLK_MODEL_API_KEY", ""),
        "DEFTFOLK_MODEL_BASE_URL": base,
        "SRE_MODEL_MODELS_URL": f"{base}/models" if base else "",
        "SRE_OBSERVER_HOST": "host.containers.internal",
        "SRE_OBSERVER_TOKEN": sec.get("SRE_OBSERVER_TOKEN", ""), "SRE_HOLMES_API_KEY": sec.get("SRE_HOLMES_API_KEY", ""),
        "SRE_WEBHOOK_TOKEN": sec.get("SRE_WEBHOOK_TOKEN", ""),
        "SRE_MM_TOKEN": sec.get("SRE_MM_TOKEN", ""), "SRE_MM_CHANNEL": sec.get("SRE_MM_CHANNEL", ""),
        "SRE_DEADMAN_URL_OR_NONE": cfg.get("SRE_DEADMAN_URL") or "none",
        "SRE_WATCHDOG_RECEIVER": "deadman" if cfg.get("SRE_DEADMAN_URL") else "null",
        "SRE_HOLMES_URL": f"https://default--holmes--api.openshell.localhost:{gateway_port}" if holmes_sandboxed else "http://127.0.0.1:5050",
        "SRE_HOLMES_CA_FILE": "/run/gateway-ca/ca.crt" if holmes_sandboxed else "",
        "SRE_HOLMES_SANDBOXED": "1" if holmes_sandboxed else "0",
    })
    return v


def check_values(v: dict[str, str]) -> None:
    for k in CHECKED:
        if not SAFE_VALUE.match(v.get(k, "")):
            raise RenderError(f"{k} contains characters that cannot be placed safely in YAML")
    for k in ("SRE_OBSERVER_PORT", "SRE_HOLMES_PORT", "SRE_PROMETHEUS_PORT", "SRE_ALERTMANAGER_PORT", "MM_HOST_PORT",
              "TEMPORAL_UI_PORT", "HERMES_DASHBOARD_HOST_PORT", "SRE_MAX_INVESTIGATIONS_PER_DAY"):
        if not SAFE_PORT.match(v.get(k, "")):
            raise RenderError(f"{k} must be a number")


def config_files(v: dict[str, str], model: str, ctx: str) -> dict[str, str]:
    """The files under ~/.deftfolk/sre/rendered, by relative path. None of them holds a secret."""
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
    prom_src = (SRE / "prometheus.yml").read_text()
    prom = fill(strip_block(prom_src, "holmes-pod") if sandboxed else prom_src, v, "prometheus.yml")
    return {"holmes/config.yaml": holmes_cfg, "holmes/toolsets.yaml": toolsets, "holmes/model_list.yaml": model_list,
            "prometheus/prometheus.yml": prom, "prometheus/rules.yml": rules,
            "alertmanager/alertmanager.yml": fill((SRE / "alertmanager.yml").read_text(), v, "alertmanager.yml")}


def tree_sha() -> str:
    """Every file the pod mounts from the release (bridge code, prompts, skills, blackbox.yml): a change recreates it."""
    return hashlib.sha256("".join(sorted(f"{p.relative_to(SRE)}:{hashlib.sha256(p.read_bytes()).hexdigest()}\n"
                                         for p in SRE.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                                         and p.relative_to(SRE).parts[0] != "actuator")).encode()).hexdigest()   # a host job, never mounted


def gate_sha(model: str) -> str:
    h = hashlib.sha256(model.encode())
    for part in GATE_PATHS:
        for p in [SRE / part] if (SRE / part).is_file() else sorted((SRE / part).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                h.update(str(p.relative_to(SRE)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def eval_ok(model: str, last: dict | None) -> tuple[bool, str]:
    """The eval gate: the last full eval must match this release's skills, prompts, toolsets, cases and model."""
    if not isinstance(last, dict) or not last:
        return False, "no eval result: run `deftfolk sre eval`"
    if last.get("gate_sha") != gate_sha(model):
        return False, "skills, prompts, toolsets, evals or the model changed since the last eval: run `deftfolk sre eval`"
    rate = float(last.get("pass_rate") or 0)
    if rate < EVAL_MIN_PASS:
        return False, f"the last eval passed {rate:.0%} of cases, below {EVAL_MIN_PASS:.0%}"
    return True, f"eval passed {rate:.0%} ({last.get('at', '?')})"
