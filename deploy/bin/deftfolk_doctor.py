"""Preflight for a new install: check the Mac, the tools, the instance directory and the credentials, and print the
exact fix for every failure and the one command to run next (docs/install.md). Run through `deploy/bin/deftfolk doctor`.

Read only: it creates, changes and starts nothing, and it never prints a secret value, only whether it is present.
It runs from the working copy, before anything is pinned, so it never needs a release or a running stack.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HOME = Path.home()
DIR_SET = bool(os.environ.get("DEFTFOLK_DIR"))
DIR = Path(os.environ.get("DEFTFOLK_DIR") or HOME / ".deftfolk")
SECRETS = DIR / "secrets"
CLI = "deploy/bin/deftfolk"
GUIDE = "docs/install.md"
MIN_MAC_MEMORY = 32 * 1024 ** 3
MIN_VM_MEMORY = 8 * 1024 ** 3  # the pod's own limits add up to about 6 GiB; Podman's default machine has 2 GiB
PLACEHOLDERS = ("your-github-login", "your-endpoint.example", "your-provider/", "...")

results = []  # (level, label, fix)


def add(level, label, fix=""):
    results.append((level, label, fix))


def ok(label):
    add("ok", label)


def warn(label, fix=""):
    add("warn", label, fix)


def fail(label, fix=""):
    add("FAIL", label, fix)


def out(*args, timeout=20):
    """stdout of a read-only command, or None when it is missing or fails."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def env_file(path):
    if not path.is_file():
        return None
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.split(" #")[0].strip() for k, v in pairs}


def filled(value):
    return bool(value) and not any(p in value for p in PLACEHOLDERS)


def crew_dir():
    pinned = DIR / "crew-current" / "crew"
    return pinned if (pinned / "hermes/profiles.json").is_file() else REPO / "crew"


def check_machine():
    machine, system = out("uname", "-m"), out("uname", "-s")
    if system == "Darwin" and machine == "arm64":
        ok("Apple Silicon Mac")
    else:
        warn(f"this is {system or '?'} {machine or '?'}; the guide and the stack are tested on Apple Silicon macOS only")
    mem = out("sysctl", "-n", "hw.memsize")
    if mem and mem.isdigit() and int(mem) < MIN_MAC_MEMORY:
        warn(f"{int(mem) // 1024 ** 3} GB of memory; the guide asks for 32 GB", "the stack may not fit beside your other work")


def check_tools():
    need = {
        "git": "xcode-select --install",
        "make": "xcode-select --install",
        "curl": "macOS ships curl; restore it with xcode-select --install",
        "openssl": "macOS ships openssl; restore it with xcode-select --install",
        "gh": "brew install gh",
        "podman": "brew install podman && podman machine init --cpus 4 --memory 8192 && podman machine start",
    }
    for tool, fix in need.items():
        if shutil.which(tool):
            ok(f"{tool} installed")
        else:
            fail(f"{tool} not found", fix)
    if sys.version_info < (3, 9):
        fail(f"python3 is {sys.version.split()[0]}; Deftfolk needs 3.9 or newer", "xcode-select --install (macOS's python3 is 3.9)")
    else:
        ok(f"python3 {sys.version.split()[0]}")
    if not shutil.which("brew"):
        warn("Homebrew not found (it installs gh, podman and tailscale)", f"see step 2 of {GUIDE}")
    if not shutil.which("tailscale"):
        warn("tailscale not found: needed in step 6 to reach Mattermost from your phone and laptop",
             "brew install tailscale && sudo brew services start tailscale && sudo tailscale up")
    if shutil.which("gh"):
        if out("gh", "auth", "status") is None:
            fail("gh is not signed in to GitHub", "gh auth login")
        else:
            ok("gh signed in")
    if shutil.which("podman"):
        mem = out("podman", "info", "--format", "{{.Host.MemTotal}}")
        if mem is None:
            fail("the Podman machine is not running (or not created)",
                 "podman machine init --cpus 4 --memory 8192   # once\n        podman machine start")
        elif mem.isdigit() and int(mem) < MIN_VM_MEMORY:
            fail(f"the Podman machine has {int(mem) / 1024 ** 3:.1f} GiB of memory; the stack needs at least 8 GiB",
                 "podman machine stop && podman machine set --cpus 4 --memory 8192 && podman machine start")
        else:
            ok("Podman machine running")


def check_instance():
    how = "set in DEFTFOLK_DIR" if DIR_SET else "the default; set DEFTFOLK_DIR to use another"
    try:
        DIR.resolve().relative_to(HOME.resolve())
        ok(f"instance directory {DIR} ({how})")
    except ValueError:
        fail(f"instance directory {DIR} is not under your home directory; Podman on macOS cannot see /tmp or other paths",
             f"export DEFTFOLK_DIR=$HOME/.deftfolk   # in every new Terminal, or add it to ~/.zshrc")
    config = env_file(DIR / "config.env")
    if config is None:
        fail(f"{DIR}/config.env missing",
             f"cp {REPO}/deploy/config.example.env {DIR}/config.env   # then set MM_OWNER_USERNAME (step 3)")
    else:
        if not filled(config.get("MM_OWNER_USERNAME", "")):
            fail("config.env: MM_OWNER_USERNAME is not set", f"edit {DIR}/config.env: MM_OWNER_USERNAME=<the Mattermost username you want>")
        if not config.get("HERMES_IMAGE"):
            fail("config.env: HERMES_IMAGE is empty", f"copy the HERMES_IMAGE line from {REPO}/deploy/config.example.env")
        if config.get("MM_OWNER_USERNAME") and config.get("HERMES_IMAGE") and filled(config["MM_OWNER_USERNAME"]):
            ok("config.env")
    models_path = DIR / "config/models.json"
    try:
        models = json.loads(models_path.read_text())
    except FileNotFoundError:
        fail(f"{models_path} missing", f"mkdir -p {DIR}/config && cp {REPO}/crew/models.example.json {models_path}   # then set your endpoint and models")
        models = None
    except ValueError as e:
        fail(f"{models_path} is not valid JSON: {e}", "fix the syntax (a trailing comma is the usual cause)")
        models = None
    if models is not None:
        bad = sorted(k for k, v in models.items() if isinstance(v, str) and not k.startswith("_") and not filled(v))
        if bad:
            fail(f"config/models.json still has example values in: {', '.join(bad)}",
                 "set model_base_url and model_host to your endpoint and each *_model to a model your provider serves")
        elif models.get("builder_model") == models.get("reviewer_model"):
            warn("config/models.json: builder_model and reviewer_model are the same model",
                 "use a different model family for the reviewer, so its review is independent")
        else:
            ok("config/models.json")
        prices = {k for k in models.get("prices_usd_per_mtok", {}) if not k.startswith("_")}
        if prices == {"*"}:
            warn("config/models.json: only the estimated `*` price is set, so spend figures are estimates",
                 "add your provider's price per model under prices_usd_per_mtok")
    return config, models


def mode_of(path):
    return stat.S_IMODE(path.stat().st_mode)


def check_secrets(models):
    if not SECRETS.is_dir():
        fail(f"{SECRETS} missing",
             f"mkdir -p {SECRETS}/apps {SECRETS}/hermes-apps {DIR}/config && chmod 700 {SECRETS}")
        return None
    loose = [p for p in [SECRETS, *SECRETS.rglob("*")] if p.is_dir() and mode_of(p) & 0o077]
    if loose:
        fail(f"secret folders readable by others: {', '.join(str(p.relative_to(DIR)) for p in loose)}",
             f"find {SECRETS} -type d -exec chmod 700 {{}} +")
    loose = [p for p in SECRETS.rglob("*") if p.is_file() and mode_of(p) & 0o077]
    if loose:
        fail(f"secret files readable by others: {', '.join(str(p.relative_to(DIR)) for p in loose[:5])}"
             + (" ..." if len(loose) > 5 else ""), f"find {SECRETS} -type f -exec chmod 600 {{}} +")
    mm = env_file(SECRETS / "mattermost.env") or {}
    if mm.get("MM_DB_PASSWORD") and mm.get("MM_OWNER_PASSWORD"):
        ok("secrets/mattermost.env (generated passwords)")
    else:
        fail("secrets/mattermost.env lacks MM_DB_PASSWORD or MM_OWNER_PASSWORD",
             "printf 'MM_DB_PASSWORD=%s\\nMM_OWNER_PASSWORD=%s\\n' \"$(openssl rand -hex 16)\" \"Df-$(openssl rand -hex 10)!\" "
             f"> {SECRETS}/mattermost.env   # only on a first install: it replaces the file")
    if (SECRETS / "restic.pass").is_file():
        ok("secrets/restic.pass")
    else:
        fail("secrets/restic.pass missing", f"openssl rand -base64 32 > {SECRETS}/restic.pass")
    endpoint = env_file(SECRETS / "endpoint.env")
    if endpoint is None or not filled(endpoint.get("DEFTFOLK_MODEL_API_KEY", "")):
        fail("secrets/endpoint.env lacks DEFTFOLK_MODEL_API_KEY",
             f"write DEFTFOLK_MODEL_API_KEY=<your key> and DEFTFOLK_MODEL_BASE_URL=<your endpoint>/v1 to {SECRETS}/endpoint.env (step 4)")
    else:
        ok("secrets/endpoint.env (model API key present)")
        base = endpoint.get("DEFTFOLK_MODEL_BASE_URL", "")
        if models and base and base.rstrip("/") != str(models.get("model_base_url", "")).rstrip("/"):
            warn("DEFTFOLK_MODEL_BASE_URL in secrets/endpoint.env differs from model_base_url in config/models.json",
                 "point both at the same endpoint")
    crew = crew_dir()
    apps = [k for k in json.loads((crew / "apps.json").read_text()) if not k.startswith("_")]
    hermes_apps = sorted({p.get("github_app") for p in json.loads((crew / "hermes/profiles.json").read_text())["profiles"].values()}
                         - {None})
    good = []
    for app in apps:
        problems = []
        try:
            ids = json.loads((SECRETS / "apps" / f"{app}.json").read_text())
            if not str(ids.get("client_id", "")).strip():
                problems.append("client_id missing")
            if not re.fullmatch(r"\d+", str(ids.get("installation_id", ""))):
                problems.append("installation_id missing or not a number")
        except FileNotFoundError:
            problems.append(f"secrets/apps/{app}.json missing")
        except ValueError:
            problems.append(f"secrets/apps/{app}.json is not valid JSON")
        pem = SECRETS / "apps" / f"{app}.pem"
        if not pem.is_file() or "PRIVATE KEY" not in pem.read_text(errors="replace"):
            problems.append(f"secrets/apps/{app}.pem missing or not a private key")
        if app in hermes_apps and not (SECRETS / "hermes-apps" / f"{app}.pem").is_file():
            problems.append(f"secrets/hermes-apps/{app}.pem missing (cp {SECRETS}/apps/{app}.pem {SECRETS}/hermes-apps/)")
        if problems:
            fail(f"GitHub App {app}: " + "; ".join(problems), f"create or fix it as in step 4 of {GUIDE} (permissions: crew/apps.json)")
        else:
            good.append(app)
    if good:
        ok(f"GitHub Apps: {', '.join(good)}")
    if (SECRETS / "gh-readonly.token").is_file():
        ok("secrets/gh-readonly.token")
    else:
        fail("secrets/gh-readonly.token missing", f"create the read-only fine-grained token from step 4 and save it to {SECRETS}/gh-readonly.token")
    return mm


def next_step(config, mm):
    """The one command to run next, from what exists so far (read only)."""
    if any(level == "FAIL" for level, _, _ in results):
        return "fix every FAIL above, then run doctor again"
    if not (DIR / "crew-current/crew/hermes/profiles.json").is_file():
        return f"{CLI} upgrade --latest   # pins a tested release (step 5, a few minutes)"
    pod = out("podman", "pod", "ps", "--filter", "name=^deftfolk$", "--format", "{{.Status}}")
    if not pod or pod in ("Exited", "Created", "Stopped"):
        return f"{CLI} up   # first start pulls images: allow 10 to 20 minutes"
    port = (config or {}).get("MM_HOST_PORT") or "8065"
    if out("curl", "-sf", "-m", "5", "-o", "/dev/null", f"http://127.0.0.1:{port}/api/v4/system/ping") is None:
        return f"wait for Mattermost: run {CLI} status until it prints 'mattermost ping: HTTP 200'"
    if not mm.get("MM_BOT_ID_CHIEF_OF_STAFF"):
        return f"{CLI} mattermost-setup && {CLI} configure"
    if not (config or {}).get("CONNECTED_REPOS"):
        return f"connect a practice repository: see 'First useful outcome' in {GUIDE}"
    return f"ask @chief-of-staff for a small change in Mattermost: see 'First useful outcome' in {GUIDE}"


def main():
    check_machine()
    check_tools()
    config, models = check_instance()
    mm = check_secrets(models)
    nxt = next_step(config, mm or {})
    print(f"deftfolk doctor: instance {DIR}, working copy {REPO}")
    for level, label, fix in results:
        print(f"  {level:<5} {label}")
        if fix and level != "ok":
            print(f"        fix: {fix}")
    failures = sum(level == "FAIL" for level, _, _ in results)
    print(f"deftfolk doctor: {failures} to fix, {sum(level == 'warn' for level, _, _ in results)} warnings. Next: {nxt}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
