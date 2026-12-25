"""Apply the crew pack to the running stack (S1). Thin glue over `hermes config set`, `mmctl` and the Mattermost API.

Usage: deftfolk_configure.py hermes|mattermost|check-jobs|render-kube   (run through `deploy/bin/deftfolk`, which sets the environment)
"""
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CREW = Path(os.environ.get("CREW_DIR") or REPO / "crew")  # the pinned release (D-119); set by deploy/bin/deftfolk
DIR = Path(os.environ.get("DEFTFOLK_DIR", Path.home() / ".deftfolk"))
SECRETS = DIR / "secrets"
POD = "deftfolk"
# Audit 3: a profile with no GitHub App reads outsiders' text (web pages, public posts), so it may hold only these
# toolsets. Anything else would hand untrusted input a way to act; configure refuses the whole pack before applying it.
LOW_TRUST_TOOLSETS = {
    "researcher": {"skills", "todo", "web", "search", "delegation"},  # D-126: no browser (its guard is off beside a local terminal)
    "marketing": {"skills", "todo", "mcp-github"},  # only through the read-only token, with READ_ONLY_REPO_TOOLS (D-123)
}
LOW_TRUST_DEFAULT = {"skills", "todo"}
READ_ONLY_REPO_TOOLS = {"get_file_contents", "get_latest_release", "get_release_by_tag", "list_releases"}
READ_ONLY_ISSUE_TOOLS = {"issue_read", "list_issues", "search_issues", "pull_request_read", "list_pull_requests"}  # D-167
# D-145: page extraction for the profile that reads the web. The owner picks the backend in config.env
# (WEB_EXTRACT_BACKEND, and FIRECRAWL_API_URL for a self-hosted Firecrawl); a key, if the backend needs one, stays in
# secrets/web.env and only the selected backend's key reaches that one profile. Empty means none: web_extract fails,
# and the deep-research skill says the brief rests on search snippets.
EXTRACT_KEYS = {"firecrawl": "FIRECRAWL_API_KEY", "tavily": "TAVILY_API_KEY", "exa": "EXA_API_KEY",
                "parallel": "PARALLEL_API_KEY", "keenable": "KEENABLE_API_KEY"}
ANSI = re.compile(r"\x1b\[[0-9;]*m")
JOB_HEADER = re.compile(r"^\s*([0-9a-f]{8,})\s+\[[^\]]*\]\s*$", re.M)


def env_file(path):
    if not path.exists():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.startswith("#"))
    return {k.strip(): v.split(" #")[0].strip() for k, v in pairs}


def run(args, env=None, check=True):
    result = subprocess.run(args, capture_output=True, text=True, env={**os.environ, **(env or {})})
    if check and result.returncode != 0:
        sys.exit(f"deftfolk: failed: {' '.join(args[:6])}…: {result.stderr.strip()[-300:]}")
    return result.stdout


def hermes(*args):
    return run(["podman", "exec", "-u", "10000", "-e", "HERMES_HOME=/opt/data", f"{POD}-hermes", "hermes", *args])


def as_root(script, env):
    flags = [x for k in env for x in ("-e", k)]
    run(["podman", "exec", "-u", "0", *flags, f"{POD}-hermes", "sh", "-c", script], env=env)


# D-145: deep research reasons harder than routing; config/models.json may set it, within these levels. Every token is
# still metered against the Researcher's spend caps (D-128).
RESEARCH_EFFORTS = ("low", "medium", "high")
RESEARCH_EFFORT_DEFAULT = "medium"


def model_settings(models):
    """config/models.json with D-145's research_reasoning_effort defaulted and checked before anything is applied."""
    effort = str(models.get("research_reasoning_effort", RESEARCH_EFFORT_DEFAULT)).strip().lower()
    if effort not in RESEARCH_EFFORTS:
        sys.exit(f"deftfolk: research_reasoning_effort in config/models.json must be one of {', '.join(RESEARCH_EFFORTS)}")
    return {**models, "research_reasoning_effort": effort}


def fill(value, models):
    if isinstance(value, str):
        for key, val in models.items():
            value = value.replace("{{" + key + "}}", str(val))
        return value
    if isinstance(value, dict):
        return {k: fill(v, models) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, models) for v in value]
    return value


def check_low_trust(pack):
    """Refuse a pack whose low-trust profiles (`github_app: null`) hold toolsets or GitHub tools beyond the allowlist."""
    problems = []
    for name, spec in pack["profiles"].items():
        if spec.get("github_app"):
            continue
        toolsets, tools, token = set(spec.get("toolsets", [])), set(spec.get("github_tools", [])), spec.get("github_token")
        # D-156: a profile on the owner's read-only token may also hold the read-only GitHub server (checked below)
        allowed = LOW_TRUST_TOOLSETS.get(name, LOW_TRUST_DEFAULT | ({"mcp-github"} if token == "read-only" else set()))
        extra = toolsets - allowed
        if extra:
            problems.append(f"{name} holds {', '.join(sorted(extra))}")
        if token not in (None, "read-only"):
            problems.append(f"{name} holds GitHub token mode {token!r}")
        if "mcp-github" in toolsets and token != "read-only":
            problems.append(f"{name} holds mcp-github without the read-only token")
        # D-167: issue and pull request reads only for a specification persona whose skill needs them
        readable = READ_ONLY_REPO_TOOLS | (READ_ONLY_ISSUE_TOOLS if spec.get("spec_persona") else set())
        if tools - readable:
            problems.append(f"{name} holds GitHub tools {', '.join(sorted(tools - readable))}")
        if tools and "mcp-github" not in toolsets:
            problems.append(f"{name} lists GitHub tools without the read-only GitHub server")
    if problems:
        sys.exit("deftfolk: refusing the crew pack: low-trust profiles (no GitHub App) may not act: " + "; ".join(problems))


def web_extract(spec, environ, secrets):
    """(web.extract_backend, env lines) for a profile holding the `web` toolset, else None. Refuses an unknown backend,
    a malformed or misplaced FIRECRAWL_API_URL, and any other variable in secrets/web.env (never forwarded)."""
    if "web" not in spec.get("toolsets", []):
        return None
    backend = environ.get("WEB_EXTRACT_BACKEND", "").strip().strip('"').lower()
    if backend and backend not in EXTRACT_KEYS:
        sys.exit(f"deftfolk: WEB_EXTRACT_BACKEND={backend!r} is not one of {', '.join(EXTRACT_KEYS)} (or empty for none)")
    unknown = sorted(set(secrets) - set(EXTRACT_KEYS.values()))
    if unknown:
        sys.exit(f"deftfolk: secrets/web.env may hold only {', '.join(EXTRACT_KEYS.values())}; remove {', '.join(unknown)}")
    env = {}
    url = environ.get("FIRECRAWL_API_URL", "").strip().strip('"')
    if url:
        if backend != "firecrawl":
            sys.exit("deftfolk: FIRECRAWL_API_URL is set, but WEB_EXTRACT_BACKEND is not firecrawl")
        if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+(/[^\s]*)?", url):
            sys.exit("deftfolk: FIRECRAWL_API_URL must be an http(s) URL such as http://host.containers.internal:3002")
        env["FIRECRAWL_API_URL"] = url
    key = EXTRACT_KEYS.get(backend)
    if key and secrets.get(key):
        env[key] = secrets[key]
    return backend, env


def channel_id(mm, name):
    """A channel's id from mattermost.env. D-159 renamed #crew to #team in place, keeping its id, so `crew` names the
    same channel as `team`, and an install that has not run mattermost-setup since still finds it as MM_CHANNEL_CREW."""
    name = "team" if name == "crew" else name
    return mm.get(f"MM_CHANNEL_{name.upper()}") or (mm.get("MM_CHANNEL_CREW", "") if name == "team" else "")


def crew_bots(pack):
    """The usernames of the crew's Mattermost bots (D-157): every profile except those without chat identity."""
    return [n for n, p in pack["profiles"].items() if p.get("bot") is not False]


def home_channel(name, spec, mm):
    """The channel id of a bot's home channel. Every bot needs one, or Hermes answers its first direct message with a
    /sethome prompt (D-150)."""
    home = spec.get("mattermost_home_channel", "")
    if home == "cases" and not mm.get("MM_CHANNEL_CASES"):  # D-157: a case worker lives in #team until cases are on
        home = "team"
    channel = channel_id(mm, home) if home else ""
    if not channel:
        sys.exit(f"deftfolk: {name} has no Mattermost home channel"
                 + (f": #{home} is not in {SECRETS}/mattermost.env; run 'deftfolk mattermost-setup' first" if home
                    else "; set mattermost_home_channel in crew/hermes/profiles.json"))
    return channel


# D-160: configure renders every profile's config.yaml and .env on the host, and the pod mounts them read-only from the
# ConfigMap `deftfolk-profiles` and the Secret `deftfolk-profile-env` that `deftfolk up` appends to the pod YAML.
# Neither the crew nor a stray `hermes config set` can change a setting at run time, and an upgrade applies the whole
# pack with one restart instead of hundreds of `hermes config set` calls.
PROFILE_CONFIGMAP = "deftfolk-profiles"
PROFILE_SECRET = "deftfolk-profile-env"
# The keys Hermes v1.0.8 (the pinned image) stamps into a profile's config.yaml itself. Rendered as Hermes writes them,
# so loading the read-only file never needs a migration that would save it.
HERMES_CONFIG_VERSION = 60
HERMES_DEFAULT_PLUGINS = ["google", "hermes-mobile-app-connector", "qqbot", "weixin"]
ENV_HEADER = ("# Per-profile secrets for this Hermes profile, rendered by `deftfolk configure` (D-160).\n"
              "# Mounted read-only: edit the crew pack or the instance's secrets/ and run `deftfolk configure`.\n")
YAML_BOOL = {"y": True, "yes": True, "true": True, "on": True, "n": False, "no": False, "false": False, "off": False}


def cli_value(text):
    """What `hermes config set KEY TEXT` stores for TEXT: Hermes reads it as YAML 1.1, so JSON stays JSON, `off` is
    false and `0` is a number; an empty value stays an empty string (observed with Hermes v1.0.8). Covers the values
    configure sets; anything else stays the string."""
    text = str(text)
    try:
        return json.loads(text)
    except ValueError:
        pass
    low = text.strip().lower()
    if low in YAML_BOOL and text.strip() in (low, low.capitalize(), low.upper()):
        return YAML_BOOL[low]
    if re.fullmatch(r"[-+]?(0|[1-9][0-9_]*)", text.strip()):
        return int(text.strip().replace("_", ""))
    if re.fullmatch(r"[-+]?([0-9][0-9_]*)?\.[0-9_]+([eE][-+][0-9]+)?", text.strip()):
        return float(text.strip().replace("_", ""))
    return text


def set_path(doc, dotted, value):
    *parents, leaf = dotted.split(".")
    for key in parents:
        doc = doc.setdefault(key, {})
    doc[leaf] = value


def profile_settings(name, spec, ctx):
    """(config key, value as configure passed it to `hermes config set`) in the order configure applied them before
    D-160, and the profile's .env lines. Pure: reads only ctx."""
    pack, models, mm, readonly = ctx["pack"], ctx["models"], ctx["mm"], ctx["readonly"]
    spec = fill(spec, models)
    out = []
    # Profiles do not inherit the root config, so D-64's board settings go to each one too;
    # otherwise the Chief of staff subscribes to its cards and posts their completions to #decisions.
    out += [(f"kanban.{key}", json.dumps(val)) for key, val in pack["kanban"].items()]
    model = spec["model"]
    out += [(f"model.{key}", str(model[key])) for key in ("provider", "base_url", "key_env", "default", "context_length")]
    if model.get("extra_body"):
        out.append(("model.extra_body", json.dumps(model["extra_body"])))
    out.append(("plugins.enabled", json.dumps(spec["plugins"])))
    # D-116: the shared disabled list applies to every profile, minus what a profile explicitly holds
    # (only the low-trust researcher holds web and delegation).
    out.append(("agent.disabled_toolsets", json.dumps([t for t in pack["disabled_toolsets"] if t not in spec["toolsets"]])))
    out.append(("platform_toolsets.cli", json.dumps(spec["toolsets"])))
    out.append(("platform_toolsets.mattermost", json.dumps(chat_toolsets(spec))))
    # Audit A4: scheduled jobs never read memory, so a note planted in a chat cannot steer an unattended run.
    out.append(("platform_toolsets.cron", json.dumps(cron_toolsets(spec["toolsets"]))))
    out.append(("skills.creation_nudge_interval", "0"))
    extract = web_extract(spec, ctx["environ"], ctx["web"])
    if extract is not None:
        out.append(("web.extract_backend", extract[0]))  # always set, so choosing none again takes effect
    for key, val in spec.get("config", {}).items():
        out.append((key, val if isinstance(val, str) else json.dumps(val)))  # strings as is, not JSON-quoted
    server = github_server(spec, readonly)
    # D-116: the Researcher gets no GitHub server at all
    servers = {"github": server} if server else {}
    if server and spec.get("chat_github") == "read-only":
        servers["github-read"] = chat_github_server(server)
    out.append(("mcp_servers", json.dumps(servers)))
    var = name.upper().replace("-", "_")
    lines = {"DEFTFOLK_MODEL_API_KEY": ctx["endpoint"]["DEFTFOLK_MODEL_API_KEY"]}
    if mm.get(f"MM_TOKEN_{var}"):
        # Explicit, so stale config cannot silence a bot and scheduled jobs can deliver (D-100).
        out.append(("platforms.mattermost.enabled", "true"))
        # V2: #decisions holds only decisions, so no "gateway online / shutting down" pings there (D-114).
        out.append(("platforms.mattermost.gateway_restart_notification", "false"))
        # Answers only: tool-by-tool progress and mid-turn narration stay out of the channels (D-114).
        out.append(("display.platforms.mattermost.tool_progress", "off"))
        out.append(("display.platforms.mattermost.interim_assistant_messages", "false"))
        channel = home_channel(name, spec, mm)
        peer = peer_chat()
        lines.update(mattermost_env(mm[f"MM_TOKEN_{var}"], mm["MM_OWNER_ID"], channel, peer))
        # D-155: the loop guard always on; with teammate conversation, one challenge-response round
        out.append(("gateway.bot_loop_guard", json.dumps(LOOP_GUARD)))
    # D-155: Hermes Bot Mode's private agent-to-agent channel (message_agent in Desktop/Webapp "Bot Chat") off, so
    # teammates talk only where the owner sees them, in Mattermost, and each turn has one path
    out.append(("agent.bot_mode_protocol", json.dumps(False)))
    lines.update(spec.get("env", {}))  # non-secret settings such as SEARXNG_URL
    if extract is not None:
        lines.update(extract[1])  # D-145: the extraction URL and the selected backend's key, this profile only
    if (spec.get("completion_contract_token") or spec.get("github_token") == "read-only") and readonly:
        lines["GH_TOKEN"] = readonly
    if spec.get("jobs"):
        lines["DEFTFOLK_REPOS"] = ctx["environ"].get("CONNECTED_REPOS", "").strip('"')
        lines["DEFTFOLK_OWNER"] = ctx["owner"]()
        # D-159: the Temporal worker's automatic feed lines (D-124) go to #activity, never to #team; an install
        # that has not run mattermost-setup since has no #activity yet, and then the feed posts nothing
        lines["DEFTFOLK_CREW_CHANNEL"] = mm.get("MM_CHANNEL_ACTIVITY", "")
        lines["DEFTFOLK_TEAM_CHANNEL"] = channel_id(mm, "team")  # D-158 request threads, and D-159 hand-offs
        lines["DEFTFOLK_CREW_BOTS"] = " ".join(crew_bots(pack))  # D-159: who may open a hand-off thread
        lines.update(case_env(mm))  # D-154: the worker's case switch and channel
        lines["DEFTFOLK_TIMEZONE"] = owner_timezone()  # D-128: spend windows are the owner's day and month
    return out, lines


def profile_config(settings):
    """The whole config.yaml of a profile: Hermes's own stamp first, as Hermes orders it, then every setting."""
    doc = {"_config_version": HERMES_CONFIG_VERSION, "plugins": {"enabled": [], "disabled": []},
           "_default_plugins_installed": list(HERMES_DEFAULT_PLUGINS)}
    for key, text in settings:
        set_path(doc, key, cli_value(text))
    return doc


def load_inputs():
    """Read and check everything configure renders from, refusing before anything is written or applied."""
    pack = json.loads((CREW / "hermes/profiles.json").read_text())
    check_low_trust(pack)
    web = env_file(SECRETS / "web.env")
    for spec in pack["profiles"].values():  # D-145: a bad extraction setting refuses before anything is applied
        web_extract(spec, os.environ, web)
    if not (DIR / "config/models.json").is_file():
        sys.exit(f"deftfolk: missing {DIR}/config/models.json (copy crew/models.example.json, step 3 of docs/install.md); "
                 "'deftfolk doctor' lists everything still missing")
    models = model_settings(json.loads((DIR / "config/models.json").read_text()))
    endpoint = env_file(SECRETS / "endpoint.env")
    if not endpoint.get("DEFTFOLK_MODEL_API_KEY"):
        sys.exit(f"deftfolk: {SECRETS}/endpoint.env lacks DEFTFOLK_MODEL_API_KEY (step 4 of docs/install.md); "
                 "'deftfolk doctor' lists everything still missing")
    mm = env_file(SECRETS / "mattermost.env")
    for name, spec in pack["profiles"].items():  # D-150: before anything is applied
        if mm.get(f"MM_TOKEN_{name.upper().replace('-', '_')}"):
            home_channel(name, spec, mm)
    readonly = (SECRETS / "gh-readonly.token").read_text().strip() if (SECRETS / "gh-readonly.token").exists() else ""
    login = []

    def owner():  # one GitHub call per render, and none when no profile has jobs
        if not login:
            login.append(owner_login())
        return login[0]
    return {"pack": pack, "models": models, "endpoint": endpoint, "mm": mm, "readonly": readonly, "web": web,
            "environ": os.environ, "owner": owner}


def render_profiles(ctx):
    """profile -> (config.yaml text, .env text). Deterministic for the same inputs."""
    rendered = {}
    for name, spec in ctx["pack"]["profiles"].items():
        settings, lines = profile_settings(name, spec, ctx)
        rendered[name] = (to_yaml(profile_config(settings)), ENV_HEADER + "".join(f"{k}={v}\n" for k, v in lines.items()))
    return rendered


def yaml_key(key):
    return key if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", key) else json.dumps(key)


def to_yaml(value, indent=0):
    """Block YAML with every string JSON-quoted (a JSON string is a valid YAML double-quoted scalar), so nothing a
    value contains can change its type or the document's structure."""
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            return "{}\n"
        out = ""
        for key, val in value.items():
            if isinstance(val, (dict, list)) and val:
                out += f"{pad}{yaml_key(str(key))}:\n" + to_yaml(val, indent + 2)
            else:
                out += f"{pad}{yaml_key(str(key))}: " + to_yaml(val, indent + 2)
        return out
    if isinstance(value, list):
        if not value:
            return "[]\n"
        out = ""
        for item in value:
            if isinstance(item, (dict, list)) and item:
                body = to_yaml(item, indent + 2)
                out += f"{pad}- " + body[indent + 2:]
            else:
                out += f"{pad}- " + to_yaml(item, indent + 2)
        return out
    return json.dumps(value) + "\n"


def block(text, indent):
    return "|\n" + "".join(" " * indent + line + "\n" for line in text.splitlines())


def kube_objects(rendered):
    """The ConfigMap of every profile's config.yaml and the Secret of every profile's .env, for the pod YAML. The
    ConfigMap holds no secret value: tokens and keys live only in the Secret (tests/test_crew.py checks this)."""
    config = "".join(f"  {name}.config.yaml: {block(text, 4)}" for name, (text, _) in rendered.items())
    env = "".join(f"  {name}.env: {block(text, 4)}" for name, (_, text) in rendered.items())
    return ("---\n# D-160: every profile's settings, rendered by `deftfolk configure` and mounted read-only.\n"
            f"apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: {PROFILE_CONFIGMAP}\ndata:\n{config}"
            "---\n# D-160: every profile's .env (tokens and keys), mounted read-only, one file per profile.\n"
            f"apiVersion: v1\nkind: Secret\nmetadata:\n  name: {PROFILE_SECRET}\ntype: Opaque\nstringData:\n{env}")


def placeholder_objects(pack):
    """Before the first configure (no models.json or endpoint key yet): empty settings, so the pod still starts."""
    return kube_objects({name: ("{}\n", ENV_HEADER) for name in pack["profiles"]})


def render_kube():
    """`deftfolk up` appends this to the pod YAML. Refuses a pack configure would refuse; before the first configure's
    inputs exist it renders empty profiles and says so."""
    pack = json.loads((CREW / "hermes/profiles.json").read_text())
    check_low_trust(pack)
    if not (DIR / "config/models.json").is_file() or not env_file(SECRETS / "endpoint.env").get("DEFTFOLK_MODEL_API_KEY"):
        print("deftfolk: note: no models.json or model key yet, so the profiles start empty; run 'deftfolk configure' "
              "once they are in place", file=sys.stderr)
        sys.stdout.write(placeholder_objects(pack))
        return
    sys.stdout.write(kube_objects(render_profiles(load_inputs())))


def rendered_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def notes(ctx):
    for name, spec in ctx["pack"]["profiles"].items():
        extract = web_extract(spec, ctx["environ"], ctx["web"])
        if extract is not None and not extract[0]:
            print(f"deftfolk: note: {name} has no page extraction (WEB_EXTRACT_BACKEND is empty), so its briefs "
                  "rest on search snippets and say so; see 'Page reading for the Researcher' in docs/install.md")


def configure_hermes():
    """Render, apply with `deftfolk up` when the rendered profiles changed (one pod restart), then the parts that are
    not static: new profiles' state folders, the root board settings and scheduled jobs."""
    ctx = load_inputs()  # refuses before anything is applied
    spend_config(ctx["models"])
    pack, mm = ctx["pack"], ctx["mm"]
    objects = kube_objects(render_profiles(ctx))
    notes(ctx)
    state = DIR / "run/profiles.sha256"  # written by `deftfolk up` with what it played
    played = state.read_text().strip() if state.exists() else ""
    existing = hermes("profile", "list")
    missing = [name for name in pack["profiles"] if not re.search(rf"(^|\s){re.escape(name)}(\s|$)", existing)]
    for name in missing:
        hermes("profile", "create", name, "--no-credentials", "--no-skills", "--no-alias")
        print(f"deftfolk: created profile {name}")
    # The root profile's board settings (D-64): the only settings still written with the CLI, in one exec.
    hermes_batch([["config", "set", f"kanban.{key}", json.dumps(val)] for key, val in pack["kanban"].items()])
    if played != rendered_digest(objects):
        # The pinned release's own `up` plays the pod YAML with the new ConfigMap and Secret: one restart of the pod.
        up = subprocess.run([str(REPO / "deploy/bin/deftfolk"), "up"],
                            env={**os.environ, "DEFTFOLK_DELEGATED": "1", "DEFTFOLK_DIR": str(DIR)})
        if up.returncode != 0:
            sys.exit("deftfolk: 'deftfolk up' failed, so the rendered profiles are not live; nothing else was changed")
        print("deftfolk: applied the rendered profiles (pod recreated)")
    elif missing:
        run(["podman", "restart", f"{POD}-hermes"])
    else:
        print("deftfolk: profiles unchanged; no restart")
    # D-166: Hermes keeps each conversation's system prompt, so a chat that predates this release would keep answering
    # from the SOUL and skills it replaced (live: a three-day-old direct-message session ignored a new skill). Every
    # continuing session rebuilds its prompt on its next turn; history is kept, at one prompt-cache miss per session.
    hermes_batch([["-p", name, "sessions", "refresh-prompts"] for name in pack["profiles"]])
    print("deftfolk: conversations pick up the current SOUL and skills on their next turn")
    for name in job_profiles(pack):
        spec = pack["profiles"].get(name, {})
        prune_jobs(name, {job["name"] for job in spec.get("jobs", [])})
        for job in spec.get("jobs", []):
            apply_job(name, job, mm)
        resume_jobs(name, recurring(spec))
    for line in paused_jobs(pack):
        print(f"deftfolk: warning: {line}", file=sys.stderr)
    print("deftfolk: Hermes runs the crew pack")


def job_profiles(pack):
    """The profiles whose scheduled jobs configure reconciles: those the pack gives jobs, and any profile of the pack
    with a job store, so a job the pack dropped is still pruned (M6). One exec instead of a `cron list` per profile.
    If no store is found where the pack has jobs, Hermes keeps them elsewhere: then every profile is listed."""
    found = run(["podman", "exec", f"{POD}-hermes", "sh", "-c",
                 "for f in /opt/data/profiles/*/cron/jobs.json; do [ -s \"$f\" ] && echo \"$f\"; done; true"])
    stores = set(re.findall(r"^/opt/data/profiles/([a-z0-9-]+)/cron/jobs\.json$", found, re.M))
    with_jobs = [name for name, spec in pack["profiles"].items() if spec.get("jobs")]
    if with_jobs and not stores:
        return list(pack["profiles"])
    return [name for name in pack["profiles"] if name in stores or name in with_jobs]


def hermes_batch(commands):
    """Several Hermes CLI commands in one `podman exec`, stopping at the first failure."""
    if not commands:
        return ""
    script = " && ".join("hermes " + " ".join(shlex.quote(a) for a in cmd) for cmd in commands)
    return run(["podman", "exec", "-u", "10000", "-e", "HERMES_HOME=/opt/data", f"{POD}-hermes", "sh", "-c", script])


def spend_config(models):
    """D-128: caps are on by default, so the first configure copies the crew pack's caps into config/spend.json. Hermes
    reads both files through a read-only mount (uid 10000), hence world-readable; neither holds a secret. A model without
    a price holds its persona, so say which ones lack one."""
    target = DIR / "config/spend.json"
    if not target.exists():
        target.write_text((CREW / "spend.example.json").read_text())
        print(f"deftfolk: wrote default spend caps to {target}; adjust them there")
    for name in ("spend.json", "models.json"):
        os.chmod(DIR / "config" / name, 0o644)
    prices = models.get("prices_usd_per_mtok") or {}
    unnamed = sorted({v for k, v in models.items() if k.endswith("_model") and v not in prices})
    if unnamed and "*" not in prices:
        print(f"deftfolk: WARNING: no price in config/models.json for {', '.join(unnamed)}. A missing price HOLDS the "
              "personas that use these models: their scheduled jobs skip and nothing is dispatched to them until "
              "prices_usd_per_mtok lists them (D-128)")
    elif unnamed:
        print(f"deftfolk: note: {', '.join(unnamed)} use the `*` price in config/models.json; if that is still the "
              "shipped estimate, replace it with your real prices (D-128)")


def github_server(spec, readonly):
    """A profile's GitHub MCP server: its own App (D-86), the owner's read-only token in read-only mode for a
    low-trust profile that only reads (D-123), or none (D-116). The token stays in the profile's .env."""
    server = {"command": "github-mcp-server", "args": ["stdio"], "prompts": False, "resources": False,
              "tools": {"include": spec["github_tools"]}}
    if spec.get("github_app"):
        app = json.loads((SECRETS / "apps" / f"{spec['github_app']}.json").read_text())
        return {**server, "env": {"GITHUB_APP_ID": app["client_id"], "GITHUB_APP_INSTALLATION_ID": str(app["installation_id"]),
                                  "GITHUB_APP_PRIVATE_KEY_PATH": f"/run/deftfolk/{spec['github_app']}.pem",
                                  "GITHUB_TOOLSETS": "actions,issues,pull_requests,repos"}}
    if spec.get("github_token") == "read-only" and readonly:
        return {**server, "args": ["stdio", "--read-only"],
                "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "${GH_TOKEN}",
                        "GITHUB_TOOLSETS": "repos,issues,pull_requests" if READ_ONLY_ISSUE_TOOLS & set(spec["github_tools"]) else "repos"}}
    return None


def list_jobs(profile):
    """Scheduled jobs of a profile by name. Fails loudly when the list cannot be read or parsed (never guesses "none",
    which would create duplicates)."""
    return {name: job_id for name, (job_id, _) in job_states(profile).items()}


def job_states(profile, tries=30):
    """Scheduled jobs of a profile: name -> (id, state), the state from `hermes cron list --all`'s badge (`active`,
    `paused`, `completed`, `disabled`). Fails loudly like `list_jobs`."""
    result = None
    for _ in range(tries):  # the gateway needs a few seconds after the restart
        result = subprocess.run(["podman", "exec", "-u", "10000", "-e", "HERMES_HOME=/opt/data", f"{POD}-hermes", "hermes",
                                 "-p", profile, "cron", "list", "--all"], capture_output=True, text=True)
        if result.returncode == 0:
            break
        time.sleep(2)
    if result is None or result.returncode != 0:
        sys.exit(f"deftfolk: cannot list scheduled jobs for {profile}; nothing was created or removed")
    listing = ANSI.sub("", result.stdout)
    jobs = {name: (jid, state) for jid, state, name in
            re.findall(r"^\s*([0-9a-f]{8,})\s+\[([^\]]*)\]\s*\n\s*Name:\s*(\S+)", listing, re.M)}
    headers = JOB_HEADER.findall(listing)
    if len(headers) != len(jobs) or (not headers and "No scheduled jobs" not in listing):
        sys.exit(f"deftfolk: cannot parse the scheduled jobs of {profile}; nothing was created or removed")
    return jobs


def prune_jobs(profile, wanted):
    """M6: remove scheduled jobs the pinned pack no longer has, so a rollback or a removed job leaves nothing behind."""
    for name, job_id in sorted(list_jobs(profile).items()):
        if name not in wanted:
            hermes("-p", profile, "cron", "remove", job_id)
            print(f"deftfolk: removed job {name} from {profile} (not in the pinned crew pack)")


def recurring(spec):
    """The recurring jobs a profile should have running: every job in the pinned pack except one-time jobs (a paused
    welcome message stays paused; it ran where the backup was taken)."""
    return {job["name"] for job in spec.get("jobs", []) if not job.get("repeat")}


def resume_jobs(profile, wanted):
    """`hermes import --routines-paused` (restore, D-85) pauses every job ("Paused by the transfer"), and `cron edit`
    does not resume one. Configure is where the owner says this machine runs the crew, and it refuses while the stop
    switch is on, so here every paused job of the pinned pack is resumed at its next scheduled time."""
    for name, (job_id, state) in sorted(job_states(profile).items()):
        if state == "paused" and name in wanted:
            hermes("-p", profile, "cron", "resume", job_id)
            print(f"deftfolk: resumed job {name} for {profile}")


def paused_jobs(pack=None, tries=1):
    """Warnings for recurring pack jobs that are paused, or whose profile's jobs cannot be read. Read-only."""
    pack = pack or json.loads((CREW / "hermes/profiles.json").read_text())
    warnings = []
    for profile, spec in pack["profiles"].items():
        wanted = recurring(spec)
        if not wanted:
            continue
        try:
            states = job_states(profile, tries)
        except SystemExit:
            warnings.append(f"cannot read the scheduled jobs of {profile}")
            continue
        for name in sorted(wanted):
            if states.get(name, ("", ""))[1] == "paused":
                warnings.append(f"job {name} of {profile} is paused; run 'deftfolk configure' to resume it")
    return warnings


def check_jobs():
    """`deftfolk heartbeat`: say which expected jobs are paused (after a restore, or by hand). Warns, never fails."""
    for line in paused_jobs():
        print(f"deftfolk: warning: {line}", file=sys.stderr)


GITHUB_WRITE_TOOLS = {"issue_write", "add_issue_comment", "actions_run_trigger", "create_pull_request", "update_pull_request",
                      "merge_pull_request", "create_or_update_file", "push_files", "create_branch", "delete_file",
                      "sub_issue_write", "assign_copilot_to_issue", "pull_request_review_write", "add_comment_to_pending_review"}


def chat_toolsets(spec):
    """D-166: a profile whose chat may only read GitHub (`chat_github: read-only`) gets the read-only server in
    Mattermost instead of its own; its board runs (Hermes's `cli` toolsets) and scheduled jobs keep the full server.
    A woken chat then cannot do a card's work a second time (live: two spec issues for one card)."""
    if spec.get("chat_github") != "read-only":
        return spec["toolsets"]
    return ["mcp-github-read" if t == "mcp-github" else t for t in spec["toolsets"]]


def chat_github_server(server):
    """The same App, with the server's own read-only mode and the write tools left out of its allowlist."""
    return {**server, "args": ["stdio", "--read-only"],
            "tools": {"include": [t for t in server["tools"]["include"] if t not in GITHUB_WRITE_TOOLS]}}


def cron_toolsets(toolsets):
    return [t for t in toolsets if t != "memory"]


def owner_login():
    return run(["gh", "api", "user", "--jq", ".login"]).strip()


def owner_timezone():
    """The Mac's timezone, so the brief arrives in the owner's morning."""
    if os.environ.get("DEFTFOLK_TIMEZONE"):
        return os.environ["DEFTFOLK_TIMEZONE"]
    target = os.path.realpath("/etc/localtime")
    return target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else "UTC"


def delivery_target(deliver, mm):
    """`mattermost:<channel name>` in the crew pack becomes `mattermost:<channel id>` for Hermes (D-106)."""
    platform, _, channel = deliver.partition(":")
    if platform != "mattermost" or not channel:
        return deliver
    found = channel_id(mm, channel)
    if not found:
        raise SystemExit(f"deftfolk: unknown Mattermost channel '{channel}' in a job; run 'deftfolk mattermost-setup'")
    return f"mattermost:{found}"


def apply_job(profile, job, mm=None):
    """Create or update a scheduled job by name (S3). The agent's own cronjob toolset stays disabled."""
    deliver = delivery_target(job["deliver"], mm or {})
    flags = ["--name", job["name"], "--deliver", deliver, "--catch-up", job.get("catch_up", "off"),
             "--no-wrap-response", "--timezone", owner_timezone()]
    if job.get("monitor_script"):
        flags += ["--monitor-script", job["monitor_script"]]
    if job.get("script"):
        flags += ["--script", job["script"]]
    if job.get("repeat"):  # one-time jobs such as the welcome message
        flags += ["--repeat", str(job["repeat"])]
    if job.get("no_agent"):  # D-114: script-only jobs post their output as is, with no model call
        flags += ["--no-agent"]
    for skill in job.get("skills", []):
        flags += ["--skill", skill]
    job_id = list_jobs(profile).get(job["name"])  # S1: an unreadable list fails loudly instead of duplicating the job
    if job.get("repeat"):  # one-time jobs run once per install: never edited, never recreated
        marker = f"/opt/data/profiles/{profile}/.once-{job['name']}"
        done = subprocess.run(["podman", "exec", f"{POD}-hermes", "test", "-e", marker]).returncode == 0
        if job_id or done:
            print(f"deftfolk: one-time job {job['name']} for {profile} already scheduled or done")
            return
        hermes("-p", profile, "cron", "create", *flags, job["schedule"], job["prompt"])
        as_root(f"touch {marker}; chown 10000:10000 {marker}", {})
        print(f"deftfolk: scheduled one-time job {job['name']} for {profile}")
        return
    if job_id:
        # D-145: an edit only adds, so a job that dropped its monitor, skills or agent says so explicitly
        clear = ([] if job.get("monitor_script") else ["--monitor-script", ""]) + ([] if job.get("skills") else ["--clear-skills"]) \
            + ([] if job.get("no_agent") else ["--agent"])
        hermes("-p", profile, "cron", "edit", job_id, "--schedule", job["schedule"], "--prompt", job["prompt"], *clear, *flags)
        print(f"deftfolk: updated job {job['name']} for {profile}")
    else:
        hermes("-p", profile, "cron", "create", *flags, job["schedule"], job["prompt"])
        print(f"deftfolk: created job {job['name']} for {profile}")


def api(method, path, body=None, token=None, port=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/v4{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.headers, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, json.loads(exc.read() or b"null")


# D-155: teammate conversation between bot personas (Deftfolk/skills docs/mattermost.md, "Conversation and assignment
# are separate paths"). Hermes admits a sender only when Mattermost's account record says it is a bot, only on an explicit
# mention, and its loop guard ends the exchange: a question, an answer, a challenge and a reply after the last human post.
LOOP_GUARD = {"enabled": True, "max_hops": 4, "bot_replies_expect_reply": True}


def peer_chat():
    """DEFTFOLK_PEER_CHAT=1 in config.env lets bot personas answer each other's mentions; off by default."""
    return os.environ.get("DEFTFOLK_PEER_CHAT", "").strip() == "1"


def mattermost_env(token, owner_id, channel, peer):
    """A bot profile's Mattermost settings. The owner allowlist, required mentions and thread replies always hold;
    bot senders are admitted on mention only with teammate conversation on, and never for every post (no `all`)."""
    return {"MATTERMOST_URL": "http://127.0.0.1:8065", "MATTERMOST_TOKEN": token, "MATTERMOST_ALLOWED_USERS": owner_id,
            "MATTERMOST_REQUIRE_MENTION": "true", "MATTERMOST_REPLY_MODE": "thread",
            "MATTERMOST_ALLOW_BOTS": "mentions" if peer else "none", "MATTERMOST_HOME_CHANNEL": channel}


def cases_on():
    """DEFTFOLK_CASES=1 in config.env turns on the private case channel and the host's case intake (D-154)."""
    return os.environ.get("DEFTFOLK_CASES", "").strip() == "1"


def team_channels():
    """The private channels `configure mattermost` keeps (D-159): #decisions, #team (where the owner asks and the team
    discusses, in threads) and #activity (the muted automatic feed) always, #cases when cases are on."""
    return (("decisions", "Decisions"), ("team", "Team"), ("activity", "Activity")) + ((("cases", "Cases"),) if cases_on() else ())


# D-159: Mattermost's own assistant ("Agents", plugin id mattermost-ai; mattermost-plugin-ai before its 1.0) is a second
# assistant identity beside the crew, so setup disables it; Playbooks stays disabled and Calls is left as it is. Threads
# are always collapsed into the Threads view and the owner follows every thread they post in or are mentioned in.
DISABLED_PLUGINS = ("mattermost-ai", "mattermost-plugin-ai", "playbooks")
SERVER_SETTINGS = (("ServiceSettings.CollapsedThreads", "always_on"), ("ServiceSettings.ThreadAutoFollow", "true"))
# D-159: muted for the owner when #activity is created: unread only on a mention, no desktop or push notification
MUTED = {"mark_unread": "mention", "desktop": "none", "push": "none", "email": "false"}
# D-159: the owner's sidebar. Categories are per user; setup only creates them and files a channel that is not yet in
# any custom category, so the owner's own arrangement is never undone on a re-run.
CATEGORIES = (("Team", ("team", "cases", "decisions")), ("Feeds", ("activity", "ops")))


def rename_crew(team_id, token, port):
    """D-159: #crew becomes #team in place, so its id, members, history and the stored MM_CHANNEL_* ids keep working.
    Only when #team does not exist yet and #crew does; True when renamed."""
    if api("GET", f"/teams/{team_id}/channels/name/team", token=token, port=port)[0] == 200:
        return False
    status, _, old = api("GET", f"/teams/{team_id}/channels/name/crew", token=token, port=port)
    if status != 200:
        return False
    status, _, _ = api("PUT", f"/channels/{old['id']}/patch", {"name": "team", "display_name": "Team"}, token, port)
    if status != 200:
        sys.exit(f"deftfolk: could not rename #crew to #team ({status})")
    print("deftfolk: renamed #crew to #team (same channel, same id)")
    return True


def feed_poster(spec):
    """D-159: a bot that posts the automatic feed (a job delivering to #activity; the Chief of staff's, whose bot the
    Temporal worker also posts as) is a member of #activity. No other bot is."""
    return any(job.get("deliver") == "mattermost:activity" for job in spec.get("jobs", []))


def mute_for(channel, user_id, token, port):
    """The channel muted for one member (D-159)."""
    return api("PUT", f"/channels/{channel}/members/{user_id}/notify_props",
               {"channel_id": channel, "user_id": user_id, **MUTED}, token, port)[0] == 200


def ensure_categories(user_id, team_id, channels, token, port):
    """D-159: the owner's "Team" and "Feeds" sidebar categories. Skipped, with a note, where the server refuses."""
    path = f"/users/{user_id}/teams/{team_id}/channels/categories"
    status, _, data = api("GET", path, token=token, port=port)
    if status != 200 or not isinstance(data, dict):
        print(f"deftfolk: note: sidebar categories not set ({status}); arrange the channels by hand")
        return
    custom = [c for c in data.get("categories") or [] if c.get("type") == "custom"]
    filed = {cid for c in custom for cid in c.get("channel_ids") or []}
    for title, names in CATEGORIES:
        ids = [channels[n] for n in names if channels.get(n) and channels[n] not in filed]
        found = next((c for c in custom if c.get("display_name") == title), None)
        if found and ids:
            api("PUT", f"{path}/{found['id']}", {**found, "channel_ids": list(found.get("channel_ids") or []) + ids}, token, port)
        elif not found:
            api("POST", path, {"user_id": user_id, "team_id": team_id, "display_name": title, "type": "custom",
                               "channel_ids": ids}, token, port)


def case_env(mm):
    """The worker's case settings, written to the job profile it reads: off unless cases are on and the channel exists."""
    on = cases_on() and bool(mm.get("MM_CHANNEL_CASES"))
    return {"DEFTFOLK_CASES": "1" if on else "0", "DEFTFOLK_CASE_CHANNEL": mm.get("MM_CHANNEL_CASES", "") if on else ""}


def display_name(name, spec):
    """The specification's title for the D-157 bots; the earlier bots keep the names they were created with."""
    return spec.get("mattermost_display_name") or {"pm": "PM", "cto": "CTO", "cmo": "CMO"}.get(name, name.replace("-", " ").capitalize())


def bot_channels(spec, channels):
    """The channel ids a bot joins. D-157: an advisor or case worker joins #team and #cases (when cases are on), never
    #decisions; the earlier bots keep #decisions, #team and #cases. D-159: only a feed poster joins #activity."""
    roles = ("team", "cases") if spec.get("spec_persona", {}).get("mode") in ("advisor", "case-worker") \
        else ("decisions", "team", "cases")
    return [cid for c, cid in channels.items() if c in roles or (c == "activity" and feed_poster(spec))]


def initials_svg(title):
    """A small distinct avatar: the title's initials on a colour derived from the title (D-157)."""
    words = [w for w in re.split(r"[^A-Za-z]+", title) if w and w.lower() not in ("and", "of")]
    letters = "".join(w[0] for w in words[:2]).upper() or "?"
    hue = sum(map(ord, title)) * 37 % 360
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128"><rect width="128" height="128" rx="64" '
            f'fill="hsl({hue},55%,42%)"/><text x="64" y="80" font-family="Helvetica,Arial,sans-serif" font-size="48" '
            f'font-weight="bold" fill="#fff" text-anchor="middle">{letters}</text></svg>').encode()


def set_icon(uid, svg, token, port):
    """Upload a bot's profile image (multipart, field `image`); an avatar failure never stops the setup."""
    boundary = "deftfolk" + os.urandom(8).hex()
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"icon.svg\"\r\n"
            f"Content-Type: image/svg+xml\r\n\r\n").encode() + svg + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/v4/bots/{uid}/icon", method="POST", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                                          "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=30):
            return True
    except (urllib.error.URLError, OSError):
        return False


def ensure_bot(name, spec, token, port):
    """The bot's user id. Creates the bot only when its username is free, so a re-run never recreates an existing bot;
    a new D-157 bot also gets an initials avatar."""
    status, _, user = api("GET", f"/users/username/{name}", token=token, port=port)
    if status == 200:
        return user["id"]
    title = display_name(name, spec)
    status, _, bot = api("POST", "/bots", {"username": name, "display_name": title, "description": f"Deftfolk {name}"}, token, port)
    if status not in (200, 201):
        sys.exit(f"deftfolk: could not create the Mattermost bot {name} ({status})")
    if spec.get("mattermost_display_name"):
        set_icon(bot["user_id"], initials_svg(title), token, port)
    return bot["user_id"]


def configure_mattermost():
    port = os.environ.get("MM_HOST_PORT", "8065")
    path = SECRETS / "mattermost.env"
    mm = env_file(path)
    owner = os.environ.get("MM_OWNER_USERNAME") or sys.exit("deftfolk: set MM_OWNER_USERNAME in config.env")
    email = os.environ.get("MM_OWNER_EMAIL", f"{owner}@users.noreply.github.com")
    mmctl = ["podman", "exec", f"{POD}-mattermost", "mmctl", "--local"]
    run(mmctl + ["user", "create", "--email", email, "--username", owner, "--password", mm["MM_OWNER_PASSWORD"], "--system-admin"], check=False)
    run(mmctl + ["team", "create", "--name", "deftfolk", "--display-name", "Deftfolk", "--private"], check=False)
    run(mmctl + ["team", "users", "add", "deftfolk", owner], check=False)
    for plugin in DISABLED_PLUGINS:  # D-159: absent on some versions, so a refusal is not an error
        run(mmctl + ["plugin", "disable", plugin], check=False)
    for key, value in SERVER_SETTINGS:
        run(mmctl + ["config", "set", key, value])
    status, headers, _ = api("POST", "/users/login", {"login_id": owner, "password": mm["MM_OWNER_PASSWORD"]}, port=port)
    token = headers.get("Token") or sys.exit(f"deftfolk: owner login failed ({status})")
    _, _, me = api("GET", "/users/me", token=token, port=port)
    _, _, team = api("GET", "/teams/name/deftfolk", token=token, port=port)
    rename_crew(team["id"], token, port)  # before the channels are created, or a second #team would appear beside #crew
    for channel, title in team_channels():
        run(mmctl + ["channel", "create", "--team", "deftfolk", "--name", channel, "--display-name", title, "--private"], check=False)
        run(mmctl + ["channel", "users", "add", f"deftfolk:{channel}", owner], check=False)
    channels = {c: api("GET", f"/teams/{team['id']}/channels/name/{c}", token=token, port=port)[2]["id"] for c, _ in team_channels()}
    if not mm.get("MM_CHANNEL_ACTIVITY") and not mute_for(channels["activity"], me["id"], token, port):
        print("deftfolk: note: could not mute #activity for you; mute it from the channel menu")
    # D-159: MM_CHANNEL_CREW stays, holding #team's id, for anything that still reads the name it had before
    updates = {"MM_OWNER_ID": me["id"], **{f"MM_CHANNEL_{c.upper()}": cid for c, cid in channels.items()},
               "MM_CHANNEL_CREW": channels["team"]}
    pack = json.loads((CREW / "hermes/profiles.json").read_text())
    for name, spec in pack["profiles"].items():
        if spec.get("bot") is False:  # sales and customer-success wait for account isolation; workers are GitHub identities
            continue
        var = name.upper().replace("-", "_")
        uid = ensure_bot(name, spec, token, port)
        api("POST", f"/teams/{team['id']}/members", {"team_id": team["id"], "user_id": uid}, token, port)
        for cid in bot_channels(spec, channels):  # adding a member twice is a no-op in Mattermost
            api("POST", f"/channels/{cid}/members", {"user_id": uid}, token, port)
        updates[f"MM_BOT_ID_{var}"] = uid
        if not mm.get(f"MM_TOKEN_{var}"):  # an existing token is never rotated
            updates[f"MM_TOKEN_{var}"] = api("POST", f"/users/{uid}/tokens", {"description": "deftfolk"}, token, port)[2]["token"]
        print(f"deftfolk: bot {name} ready")
    ops = api("GET", f"/teams/{team['id']}/channels/name/ops", token=token, port=port)  # the SRE's #ops, when set up
    ensure_categories(me["id"], team["id"], {**channels, **({"ops": ops[2]["id"]} if ops[0] == 200 else {})}, token, port)
    merged = {**mm, **updates}
    old = os.umask(0o077)
    path.write_text("".join(f"{k}={v}\n" for k, v in merged.items()))
    path.chmod(0o600)  # also when the file existed with a looser mode
    os.umask(old)
    print("deftfolk: Mattermost configured; run `deftfolk configure` to connect the bots")


if __name__ == "__main__":
    {"hermes": configure_hermes, "mattermost": configure_mattermost, "check-jobs": check_jobs, "render-kube": render_kube}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
