"""Connect a GitHub repository to the crew and check that it is ready (S2, F9). Thin glue over `gh`, `gh aw` and `git`.

Usage (through `deploy/bin/deftfolk`, which sets the environment):
  deftfolk_connect.py check   owner/repo   readiness and conformance report; changes nothing
  deftfolk_connect.py plan    owner/repo   what connect would change; changes nothing
  deftfolk_connect.py connect owner/repo   apply labels, files, secrets, variables and branch protection
  ... connect Org/fork --upstream owner/repo   fork mode (D-132): a contribution fork of a project the owner does not
                                             control; recorded in config/upstreams.json, so later runs need no flag

Every check runs before any change, so a refused repository is left untouched (AT-03).

Fork mode (D-132): the fork's `main` stays a pure mirror of upstream `main`. The crew's files live on `deftfolk/base`
(upstream main plus the crew overlay), which becomes the fork's default branch, because `workflow_dispatch` only runs
workflows on the default branch and Engineer pull requests target the default branch. No release workflow, outbox or
HQ issue in a fork, and no required `test` check: the Engineer and Reviewer run the project's test command from the
approved spec, which Product takes from the project's own contributing rules (D-167).
"""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CREW = Path(os.environ.get("CREW_DIR") or REPO / "crew")  # the pinned release (D-119); set by deploy/bin/deftfolk
DIR = Path(os.environ.get("DEFTFOLK_DIR", Path.home() / ".deftfolk"))
SECRETS = DIR / "secrets"
CONFIG = DIR / "config.env"
REQUIRED_CHECK = "test"
GH_AW_VERSION = "v1.4.8"
ACTIONS_APP_ID = 15368  # GitHub Actions
WORKFLOW_APPS = {"engineer": "ENGINEER", "reviewer": "REVIEWER", "release-growth": "RELEASE_GROWTH"}  # gh-aw workflows that act through an App
FORK_WORKFLOWS = ("engineer", "reviewer")  # D-132: releases and the draft outbox belong upstream and to the HQ repository
BASE_BRANCH = "deftfolk/base"
UPSTREAMS = DIR / "config/upstreams.json"
FORK_DEFAULTS = {"base": BASE_BRANCH, "forbidden_paths": [".github/"],  # D-167: no project's acceptance label by default
                 "commit_types": ["feat", "fix", "docs", "test", "refactor", "perf", "build", "ci", "chore"]}
REFRESH_BEFORE = timedelta(days=10)  # recompile when a workflow's stop-after is this close (gh-aw stop-after: +720h)


def die(msg):
    sys.exit(f"deftfolk: {msg}")


def run(args, input=None, check=True, cwd=None):
    r = subprocess.run(args, capture_output=True, text=True, input=input, cwd=cwd)
    if check and r.returncode != 0:
        die(f"failed: {' '.join(args[:5])}…: {r.stderr.strip()[-400:]}")
    return r


def gh_api(path, method="GET", body=None, check=True):
    args = ["gh", "api", "-X", method, "-H", "Accept: application/vnd.github+json", path]
    if body is not None:
        args += ["--input", "-"]
    r = run(args, input=json.dumps(body) if body is not None else None, check=False)
    if r.returncode != 0:
        if check:
            die(f"GitHub API {method} {path}: {r.stderr.strip()[-300:]}")
        return None
    return json.loads(r.stdout) if r.stdout.strip() else {}


def env_file(path):
    if not path.exists():
        return {}
    pairs = (l.split("=", 1) for l in path.read_text().splitlines() if "=" in l and not l.lstrip().startswith("#"))
    return {k.strip(): v.split(" #")[0].strip() for k, v in pairs}


def upstreams():
    """config/upstreams.json: contribution forks and their upstream, owner-edited and local (D-132)."""
    return json.loads(UPSTREAMS.read_text()) if UPSTREAMS.exists() else {}


def fork_profile(slug):
    entry = upstreams().get(slug)
    return {**FORK_DEFAULTS, **entry} if entry else None


def record_upstream(slug, upstream):
    """Add or update a fork's entry, keeping every value the owner edited."""
    data = upstreams()
    data[slug] = {**FORK_DEFAULTS, **data.get(slug, {}), "upstream": upstream}
    UPSTREAMS.parent.mkdir(parents=True, exist_ok=True)
    UPSTREAMS.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.chmod(UPSTREAMS, 0o600)


# ---------- GitHub App identity (for the installation conformance check, NT-14) ----------

def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def app_jwt(client_id, pem):
    now = int(time.time())
    head = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = b64url(json.dumps({"iat": now - 60, "exp": now + 540, "iss": client_id}).encode())
    sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(pem)], input=f"{head}.{claims}".encode(),
                         capture_output=True, check=True).stdout
    return f"{head}.{claims}.{b64url(sig)}"


def http(url, token, scheme="Bearer", method="GET"):
    req = urllib.request.Request(url, method=method, headers={
        "Authorization": f"{scheme} {token}", "Accept": "application/vnd.github+json", "User-Agent": "deftfolk"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read() or b"{}")


def installation_view(app):
    meta = json.loads((SECRETS / "apps" / f"{app}.json").read_text())
    jwt = app_jwt(meta["client_id"], SECRETS / "apps" / f"{app}.pem")
    inst = http(f"https://api.github.com/app/installations/{meta['installation_id']}", jwt)
    token = http(f"https://api.github.com/app/installations/{meta['installation_id']}/access_tokens", jwt, method="POST")["token"]
    repos, page = [], 1
    while True:
        batch = http(f"https://api.github.com/installation/repositories?per_page=100&page={page}", token, "token")
        repos += [r["full_name"] for r in batch.get("repositories", [])]
        if len(repos) >= batch.get("total_count", 0) or not batch.get("repositories"):
            break
        page += 1
    http("https://api.github.com/installation/token", token, "token", method="DELETE")
    return inst, sorted(repos)


# ---------- desired state ----------

def owner_login():
    return run(["gh", "api", "user", "--jq", ".login"]).stdout.strip()


def required_apps(fork=False):
    profiles = json.loads((CREW / "hermes/profiles.json").read_text())["profiles"]
    hermes_apps = {p["github_app"] for p in profiles.values() if p.get("github_app")}
    return sorted(hermes_apps | (set(FORK_WORKFLOWS) if fork else set(WORKFLOW_APPS)))


def workflow_apps(fork=False):
    return {k: v for k, v in WORKFLOW_APPS.items() if not fork or k in FORK_WORKFLOWS}


def fork_files(files):
    """Fork mode keeps only the Engineer and Reviewer workflows (and their shared imports and action pins)."""
    dropped = tuple(f".github/workflows/{name}." for name in WORKFLOW_APPS if name not in FORK_WORKFLOWS)
    return {k: v for k, v in files.items() if not k.startswith(dropped)}


def spend_settings():
    """The owner's caps (config/spend.json), else the crew pack's defaults: caps are on by default (F7, D-128)."""
    local = DIR / "config/spend.json"
    return json.loads((local if local.exists() else CREW / "spend.example.json").read_text())


def template_values():
    """config/models.json plus the per-run spend caps and model prices the workflows carry (D-128)."""
    sys.path.insert(0, str(CREW / "scripts/common"))
    import spend  # noqa: E402  (the pinned pack's meter, so the workflows and the meter agree)
    try:
        return spend.template_values(json.loads((DIR / "config/models.json").read_text()), spend_settings())
    except ValueError as e:
        die(str(e))


def compiled_workflows():
    """Fill the crew workflow templates and compile them with gh aw in a scratch repository."""
    models = template_values()
    out = {}
    with tempfile.TemporaryDirectory(dir=Path.home() / ".cache" if (Path.home() / ".cache").is_dir() else None) as tmp:
        wf = Path(tmp) / ".github/workflows"
        wf.mkdir(parents=True)
        run(["git", "init", "-q"], cwd=tmp)
        for src in sorted((CREW / "workflows").glob("*.md")):
            text = src.read_text()
            missing = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)) - set(models))
            if missing:
                die(f"config/models.json or config/spend.json lacks {', '.join(missing)} for {src.name}")
            (wf / src.name).write_text(re.sub(r"\{\{(\w+)\}\}", lambda m: str(models[m.group(1)]), text))
        version = (run(["gh", "aw", "version"]).stdout.split() or ["none"])[-1]
        if version != GH_AW_VERSION:  # audit B3: refresh runs unattended, so a new compiler must arrive as a reviewed change
            die(f"gh aw is {version}; the crew pack is pinned to {GH_AW_VERSION} (D-57). "
                f"Install it with: gh extension install github/gh-aw --pin {GH_AW_VERSION} --force")
        shared = CREW / "workflows/shared"  # imported skill files (D-117), deployed with the workflows
        if shared.is_dir():
            (wf / "shared").mkdir(exist_ok=True)
            for f in sorted(shared.glob("*.md")):
                (wf / "shared" / f.name).write_text(f.read_text())
        run(["gh", "aw", "compile"], cwd=tmp)
        for f in sorted(Path(tmp).rglob("*")):
            rel = f.relative_to(tmp).as_posix()
            if f.is_file() and not rel.startswith(".git/") and rel != ".gitattributes":
                out[rel] = f.read_text()
    gaps = app_permission_gaps(out)
    if gaps:
        die("compiled workflows request App permissions that crew/apps.json does not grant (D-107): " + "; ".join(gaps))
    return out


def endpoint_leaks(files):
    """Compiled files that would contain the private model endpoint host or model ID prefix."""
    models = json.loads((DIR / "config/models.json").read_text())
    needles = {models.get("model_host", "")} | {v.rsplit("/", 1)[0] + "/" for k, v in models.items()
                                                  if k.endswith("_model") and "/" in str(v)}
    needles = {n for n in needles if len(n) >= 8 and n not in ("your-endpoint.example", "your-provider/")}
    # D-113: the generated workflow files may carry the endpoint (gh-aw compiles it into its firewall and engine
    # settings); any other file may not. Keys never appear anywhere: they travel only as GitHub secrets.
    return sorted(name for name, text in files.items()
                  if not name.startswith(".github/workflows/") and any(n in text for n in needles))


def requested_app_permissions(lock):
    """Permissions each App token step in a compiled lock file asks for, keyed by App secret prefix."""
    out = {}
    for step in re.split(r"\n\s*- (?:name|uses|id):", lock):
        if "actions/create-github-app-token@" not in step:
            continue
        m = re.search(r"client-id: \$\{\{ vars\.([A-Z_]+)_APP_CLIENT_ID \}\}", step)
        if m:
            for perm, level in re.findall(r"^\s+permission-([a-z-]+): (read|write)\s*$", step, re.M):
                key = perm.replace("-", "_")
                have = out.setdefault(m.group(1), {})
                have[key] = "write" if "write" in (level, have.get(key)) else "read"
    return out


def app_permission_gaps(files):
    """An App granted less than its workflows request fails at run time; catch it before anything is deployed."""
    pack = {k: v for k, v in json.loads((CREW / "apps.json").read_text()).items() if not k.startswith("_")}
    by_prefix = {prefix: app for app, prefix in WORKFLOW_APPS.items()}
    gaps = []
    for name, text in sorted(files.items()):
        if not name.endswith(".lock.yml"):
            continue
        for prefix, wanted in requested_app_permissions(text).items():
            app = by_prefix.get(prefix)
            granted = pack.get(app, {})
            short = sorted(f"{k}:{v}" for k, v in wanted.items() if granted.get(k) not in (v, "write"))
            if app is None:
                gaps.append(f"{prefix} in {Path(name).name} needs an entry in crew/apps.json")
            elif short:
                gaps.append(f"{app} in {Path(name).name} needs {', '.join(short)}")
    return gaps


def codeowners(owner):
    return f"# Owner review is required for every file, including workflows and these rules (D-34).\n* @{owner}\n/.github/ @{owner}\n"


def protection_body(owner, fork=False):
    if fork:  # D-132: no CI job named `test` in an upstream project; owner-only merge and code owner review stay
        return {**protection_body(owner), "required_status_checks": None}
    return {
        # Audit A7: the required check must come from GitHub Actions, not any App that can post a check named "test".
        "required_status_checks": {"strict": False, "checks": [{"context": REQUIRED_CHECK, "app_id": ACTIONS_APP_ID}]},
        "enforce_admins": False,
        "required_pull_request_reviews": {"dismiss_stale_reviews": True, "require_code_owner_reviews": True,
                                          "require_last_push_approval": True, "required_approving_review_count": 1},
        "restrictions": {"users": [owner], "teams": [], "apps": []},
        "allow_force_pushes": False, "allow_deletions": False,
    }


def lock_meta(text):
    m = re.search(r"^# gh-aw-metadata: (\{.*\})$", text or "", re.M)
    return json.loads(m.group(1)) if m else {}


def lock_is_current(remote, new):
    a, b = lock_meta(remote), lock_meta(new)
    if not a or any(a.get(k) != b.get(k) for k in ("frontmatter_hash", "body_hash", "compiler_version")):
        return False
    stop = a.get("stop_time")
    return bool(stop) and datetime.strptime(stop, "%Y-%m-%d %H:%M:%S") - datetime.now(timezone.utc).replace(tzinfo=None) > REFRESH_BEFORE


# ---------- checks ----------

class Report:
    def __init__(self):
        self.items = []

    def add(self, ok, what, detail=""):
        self.items.append((ok, what, detail))

    @property
    def failed(self):
        return [i for i in self.items if i[0] is False]

    def show(self, title):
        print(title)
        for ok, what, detail in self.items:
            mark = {True: "ok  ", False: "FAIL", None: "note"}[ok]
            print(f"  {mark} {what}" + (f": {detail}" if detail else ""))


def preflight(slug, rep, connected, upstream=None):
    """Checks that must pass before anything is changed. Returns repo metadata."""
    repo = gh_api(f"repos/{slug}", check=False)
    if repo is None:
        rep.add(False, "repository exists and is visible to you", slug)
        return None
    if upstream:  # D-132: only the crew's own fork of exactly that project, with issues for the specs
        parent = (repo.get("parent") or {}).get("full_name", "")
        rep.add(bool(repo.get("fork")) and parent.lower() == upstream.lower(), f"fork of {upstream}",
                f"{slug} is a fork of {parent}" if parent else f"{slug} is not a fork")
        rep.add(bool(repo.get("has_issues")), "issues enabled on the fork", "the specs live there")
    org = repo["owner"]
    plan = (gh_api(f"orgs/{org['login']}", check=False) or {}).get("plan", {}).get("name") if org["type"] == "Organization" \
        else (gh_api("user", check=False) or {}).get("plan", {}).get("name")
    if repo["private"] and (plan or "free") == "free":
        rep.add(False, "public repository (D-75)", f"{slug} is private and {org['login']} is on GitHub Free, where "
                "branch protection and the owner-only merge rules are unavailable for private repositories. Make it public "
                "or upgrade the plan")
    else:
        rep.add(True, "visibility", "public" if not repo["private"] else f"private on {plan}")
    rep.add(bool(repo.get("permissions", {}).get("admin")), "you are an admin of the repository")
    rep.add(not repo.get("archived"), "not archived")
    actions = gh_api(f"repos/{slug}/actions/permissions", check=False) or {}
    rep.add(bool(actions.get("enabled")), "GitHub Actions enabled")
    branch = repo["default_branch"]
    if upstream:  # main mirrors upstream and never gets crew files; build and test rules come from the profile
        rep.add(None, "build and test instructions", "from the project's own test command (approved specs carry it)")
    else:
        rep.add(gh_api(f"repos/{slug}/contents/AGENTS.md?ref={branch}", check=False) is not None,
                "AGENTS.md with build and test instructions", "the Engineer follows it")
        head = gh_api(f"repos/{slug}/commits/{branch}", check=False) or {}
        runs = (gh_api(f"repos/{slug}/commits/{head.get('sha', branch)}/check-runs?check_name={REQUIRED_CHECK}", check=False) or {}).get("check_runs", [])
        rep.add(any(r.get("conclusion") == "success" for r in runs), f"CI check '{REQUIRED_CHECK}' passes on {branch}",
                "add a CI job named 'test' that runs the tests" if not runs else runs[0].get("conclusion") or runs[0].get("status"))
    # App installations: required Apps reach this repository; no App is installed beyond the connected set (NT-14).
    allowed = set(connected) | {slug}
    perms_pack = {k: v for k, v in json.loads((CREW / "apps.json").read_text()).items() if not k.startswith("_")}
    needed = required_apps(fork=bool(upstream))
    for app in sorted(perms_pack):
        if not (SECRETS / "apps" / f"{app}.json").exists():
            rep.add(False if app in needed else None, f"App {app}", f"missing secrets/apps/{app}.json")
            continue
        try:
            inst, repos = installation_view(app)
        except (urllib.error.HTTPError, subprocess.CalledProcessError, KeyError) as e:
            rep.add(False, f"App {app}", f"cannot read installation: {e}")
            continue
        problems = []
        everywhere = inst.get("repository_selection") == "all"
        if everywhere:  # D-132: the owner's choice, so a new contribution fork needs no manual installation step
            rep.add(None, f"App {app} is installed on all repositories",
                    "allowed (D-132); its permissions are still checked against crew/apps.json")
        extra = [] if everywhere else sorted(set(repos) - allowed)
        if extra:
            problems.append(f"installed on repositories that are not connected: {', '.join(extra)}")
        granted, want = inst.get("permissions", {}), perms_pack[app]
        over = sorted(k for k, v in granted.items() if k not in want or (v == "write" and want[k] == "read"))
        if over:
            problems.append(f"more permissions than crew/apps.json: {', '.join(f'{k}:{granted[k]}' for k in over)}")
        if "administration" in granted:
            problems.append("has administration permission")
        under = sorted(k for k, v in want.items() if granted.get(k) not in (v, "write"))
        if app in needed:
            if slug not in repos:
                problems.append(f"not installed on {slug}")
            if under:
                problems.append(f"missing permissions: {', '.join(f'{k}:{want[k]}' for k in under)}")
            rep.add(not problems, f"App {app}", "; ".join(problems) or "installed, selected repositories, permissions match")
        else:
            if under:
                problems.append(f"missing permissions for later use: {', '.join(f'{k}:{want[k]}' for k in under)}")
            rep.add(False if (extra or over or "administration" in granted) else None,
                    f"App {app} (not used yet)", "; ".join(problems) or "no excess access")
    for name in ("endpoint.env",):
        rep.add((SECRETS / name).exists(), f"secrets/{name}")
    return repo


def remote_file(slug, path, ref):
    r = gh_api(f"repos/{slug}/contents/{path}?ref={ref}", check=False)
    return base64.b64decode(r["content"]).decode() if r and "content" in r else None


def diff_state(slug, repo, owner, upstream=None):
    """Return the list of changes connect would make."""
    changes = []
    fork = bool(upstream)
    have = {l["name"]: l for l in gh_api(f"repos/{slug}/labels?per_page=100")}
    for name, spec in {k: v for k, v in json.loads((CREW / "labels.json").read_text()).items() if not k.startswith("_")}.items():
        cur = have.get(name)
        if not cur or cur["color"].lower() != spec["color"] or (cur.get("description") or "") != spec["description"]:
            changes.append(("label", name, spec))
    branch = repo["default_branch"]
    if fork:  # D-132: the crew's files and protection live on deftfolk/base, the fork's default branch
        branch = BASE_BRANCH
        if gh_api(f"repos/{slug}/branches/{urllib.request.quote(BASE_BRANCH, safe='')}", check=False) is None:
            changes.append(("branch", BASE_BRANCH, f"create from {repo['default_branch']}"))
        if repo["default_branch"] != BASE_BRANCH:
            changes.append(("default-branch", BASE_BRANCH, f"was {repo['default_branch']}; main stays the upstream mirror"))
        files = {".github/CODEOWNERS": codeowners(owner), **fork_files(compiled_workflows())}
    else:
        files = {".github/CODEOWNERS": codeowners(owner), **compiled_workflows(),
                 # plain Actions workflows without a model, such as propose-draft (D-115)
                 **{f".github/workflows/{f.name}": f.read_text() for f in sorted((CREW / "actions").glob("*.yml"))}}
    leaks = endpoint_leaks(files) if not repo.get("private") else []
    if leaks:  # D-113: outside the generated workflows, the model endpoint never reaches a public repository
        die(f"{slug} is public, and these files would publish the model endpoint: {', '.join(leaks[:3])}.")
    for path, text in files.items():
        cur = remote_file(slug, path, branch)
        same = lock_is_current(cur, text) if path.endswith(".lock.yml") else cur == text
        if path == ".github/aw/actions-lock.json" and cur:
            same = json.loads(cur) == json.loads(text)
        if not same:
            changes.append(("file", path, text))
    secrets = {s["name"] for s in json.loads(run(["gh", "secret", "list", "-R", slug, "--json", "name"]).stdout)}
    for name in ["MODEL_API_KEY"] + [f"{p}_APP_PRIVATE_KEY" for p in workflow_apps(fork).values()]:
        changes.append(("secret", name, "set" if name in secrets else "add"))  # always refreshed: values are unreadable
    vars_ = {v["name"]: v["value"] for v in json.loads(run(["gh", "variable", "list", "-R", slug, "--json", "name,value"]).stdout)}
    if fork and vars_.get("DEFTFOLK_UPSTREAM") != upstream:
        changes.append(("variable", "DEFTFOLK_UPSTREAM", upstream))
    for app, prefix in workflow_apps(fork).items():
        cid = json.loads((SECRETS / "apps" / f"{app}.json").read_text())["client_id"]
        if vars_.get(f"{prefix}_APP_CLIENT_ID") != cid:
            changes.append(("variable", f"{prefix}_APP_CLIENT_ID", cid))
    if vars_.get("DEFTFOLK_OWNER") != owner:  # the Engineer's own approval gate checks against it (audit A2)
        changes.append(("variable", "DEFTFOLK_OWNER", owner))
    connected = os.environ.get("CONNECTED_REPOS", "").strip('"').split()
    if not fork and (not connected or connected[0] == slug) and not hq_issue(slug, owner):
        changes.append(("hq-issue", HQ_TITLE, "create and pin"))
    cur = gh_api(f"repos/{slug}/branches/{urllib.request.quote(branch, safe='')}/protection", check=False)
    if not protection_matches(cur, owner, require_check=not fork):
        changes.append(("protection", branch, protection_body(owner, fork)))
    return changes


HQ_TITLE = "Deftfolk HQ"
HQ_BODY = ("The owner's headquarters issue. The Chief of staff posts the daily needs-you brief here as comments "
           "(F6), and the PM posts the weekly plan and review (F11). Keep it open and pinned.\n\n"
           "Mission and goals live in hq/goals.md once you merge them; ask the Chief of staff to draft them. "
           "Until then, the two sections below are used.\n\n"
           "## Mission\n\n<one sentence: what this work is for>\n\n"
           "## Goals\n\n1. <up to three goals, each with how you will know it is met>\n")


def hq_issue(slug, owner):
    for issue in gh_api(f"repos/{slug}/issues?state=open&creator={owner}&per_page=100") or []:
        if issue["title"] == HQ_TITLE and "pull_request" not in issue:
            return issue
    return None


def protection_matches(cur, owner, require_check=True):
    if not cur:
        return False
    rev = cur.get("required_pull_request_reviews") or {}
    rest = cur.get("restrictions") or {}
    checks = (cur.get("required_status_checks") or {}).get("checks") or []
    return ((not require_check or {"context": REQUIRED_CHECK, "app_id": ACTIONS_APP_ID} in checks)
            and rev.get("require_code_owner_reviews") and rev.get("require_last_push_approval")
            and rev.get("dismiss_stale_reviews") and rev.get("required_approving_review_count", 0) >= 1
            and [u["login"] for u in rest.get("users", [])] == [owner] and not rest.get("apps") and not rest.get("teams")
            and not (cur.get("allow_force_pushes") or {}).get("enabled") and not (cur.get("allow_deletions") or {}).get("enabled"))


def conformance(slug, repo, owner, rep, upstream=None):
    """Post-connect state check (AT-02)."""
    for kind, name, _ in diff_state(slug, repo, owner, upstream):
        if kind != "secret":
            rep.add(False, f"{kind} {name}", "differs from the crew pack; run deftfolk connect")
    secrets = {s["name"] for s in json.loads(run(["gh", "secret", "list", "-R", slug, "--json", "name"]).stdout)}
    for name in ["MODEL_API_KEY"] + [f"{p}_APP_PRIVATE_KEY" for p in workflow_apps(bool(upstream)).values()]:
        rep.add(name in secrets, f"secret {name} present")
    wfs = {w["path"]: w["state"] for w in gh_api(f"repos/{slug}/actions/workflows?per_page=100")["workflows"]}
    for app in workflow_apps(bool(upstream)):
        state = wfs.get(f".github/workflows/{app}.lock.yml")
        ok = True if state == "active" else None if state == "disabled_manually" else False
        rep.add(ok, f"workflow {app}", "active" if ok else "stopped by deftfolk stop" if ok is None else state or "missing")


# ---------- apply ----------

def apply(slug, repo, owner, changes, upstream=None):
    branch = BASE_BRANCH if upstream else repo["default_branch"]
    for kind, name, spec in changes:
        if kind == "branch":  # D-132: deftfolk/base starts as the mirror's tip; publish keeps it in step with upstream
            sha = gh_api(f"repos/{slug}/commits/{repo['default_branch']}")["sha"]
            gh_api(f"repos/{slug}/git/refs", "POST", {"ref": f"refs/heads/{name}", "sha": sha})
    for kind, name, spec in changes:
        if kind == "label":
            exists = gh_api(f"repos/{slug}/labels/{urllib.request.quote(name, safe='')}", check=False) is not None
            body = {"name": name, "color": spec["color"], "description": spec["description"]}
            gh_api(f"repos/{slug}/labels/{urllib.request.quote(name, safe='')}" if exists else f"repos/{slug}/labels",
                   "PATCH" if exists else "POST", body)
    files = {name: text for kind, name, text in changes if kind == "file"}
    if files:
        with tempfile.TemporaryDirectory(dir=Path.home() / ".cache" if (Path.home() / ".cache").is_dir() else None) as tmp:
            run(["gh", "repo", "clone", slug, tmp, "--", "-q", "--depth", "1", "--branch", branch])
            for path, text in files.items():
                (Path(tmp) / path).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / path).write_text(text)
            attrs = Path(tmp) / ".gitattributes"
            line = ".github/workflows/*.lock.yml linguist-generated=true"
            existing = attrs.read_text() if attrs.exists() else ""
            if ".lock.yml" not in existing:
                attrs.write_text(existing + ("" if existing.endswith("\n") or not existing else "\n") + line + "\n")
            run(["git", "add", "-A"], cwd=tmp)
            run(["git", "-c", "user.name=" + owner, "-c", f"user.email={owner}@users.noreply.github.com", "commit", "-q",
                 "-m", "Connect Deftfolk crew\n\nCODEOWNERS and compiled crew workflows from the Deftfolk crew pack."], cwd=tmp)
            run(["git", "push", "-q", "origin", f"HEAD:{branch}"], cwd=tmp)
    endpoint = env_file(SECRETS / "endpoint.env")
    for kind, name, spec in changes:
        if kind == "secret":
            if name == "MODEL_API_KEY":
                value = endpoint.get("DEFTFOLK_MODEL_API_KEY") or die("secrets/endpoint.env lacks DEFTFOLK_MODEL_API_KEY")
            else:
                app = next(a for a, p in WORKFLOW_APPS.items() if name.startswith(p + "_"))
                value = (SECRETS / "apps" / f"{app}.pem").read_text()
            run(["gh", "secret", "set", name, "-R", slug], input=value)
        elif kind == "variable":
            run(["gh", "variable", "set", name, "-R", slug, "--body", spec])
        elif kind == "default-branch":  # after the files: dispatch and Engineer pull requests use the default branch
            gh_api(f"repos/{slug}", "PATCH", {"default_branch": name})
        elif kind == "protection":
            gh_api(f"repos/{slug}/branches/{urllib.request.quote(branch, safe='')}/protection", "PUT", spec)
        elif kind == "hq-issue":
            issue = gh_api(f"repos/{slug}/issues", "POST", {"title": HQ_TITLE, "body": HQ_BODY})
            run(["gh", "api", "graphql", "-f", "query=mutation($id:ID!){pinIssue(input:{issueId:$id}){issue{number}}}",
                 "-f", f"id={issue['node_id']}"], check=False)
    if upstream:
        record_upstream(slug, upstream)
    remember(slug)


def remember(slug):
    text = CONFIG.read_text()
    m = re.search(r"^CONNECTED_REPOS=(.*)$", text, re.M)
    repos = (m.group(1).strip().strip('"').split() if m else [])
    if slug in repos:
        return
    line = 'CONNECTED_REPOS="' + " ".join(repos + [slug]) + '"'
    CONFIG.write_text(re.sub(r"^CONNECTED_REPOS=.*$", line, text, flags=re.M) if m else text.rstrip("\n") + "\n" + line + "\n")


SLUG = re.compile(r"[\w.-]+/[\w.-]+")


def parse(argv):
    """mode, slug, upstream. A fork recorded in config/upstreams.json stays in fork mode without the flag (refresh)."""
    args = list(argv)
    upstream = None
    if "--upstream" in args:
        i = args.index("--upstream")
        upstream = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
        if not SLUG.fullmatch(upstream or ""):
            die("--upstream takes owner/repo")
    if len(args) != 2 or args[0] not in ("check", "plan", "connect") or not SLUG.fullmatch(args[1]):
        die("usage: deftfolk connect|plan|check owner/repo [--upstream owner/repo]")
    recorded = (fork_profile(args[1]) or {}).get("upstream")
    if upstream and recorded and upstream.lower() != recorded.lower():
        die(f"{args[1]} is recorded as a fork of {recorded} in {UPSTREAMS}; edit that file to change it")
    return args[0], args[1], upstream or recorded


def main():
    mode, slug, upstream = parse(sys.argv[1:])
    connected = os.environ.get("CONNECTED_REPOS", "").split()
    rep = Report()
    repo = preflight(slug, rep, connected, upstream)
    if repo is None or rep.failed:
        rep.show(f"deftfolk: {slug} is not ready; nothing was changed")
        sys.exit(1)
    owner = owner_login()
    if mode == "check":
        conformance(slug, repo, owner, rep, upstream)
        rep.show(f"deftfolk: readiness of {slug}")
        sys.exit(1 if rep.failed else 0)
    changes = diff_state(slug, repo, owner, upstream)
    if mode == "plan":
        if upstream:
            print(f"fork mode: {slug} contributes to {upstream}; crew files on {BASE_BRANCH}, main stays the mirror")
        rep.show(f"deftfolk: readiness of {slug}")
        print("planned changes:" if changes else "no changes")
        for kind, name, spec in changes:
            print(f"  {kind} {name}" + (f" ({spec})" if kind in ("secret", "hq-issue", "branch", "default-branch") else ""))
        return
    apply(slug, repo, owner, changes, upstream)
    print(f"deftfolk: connected {slug} ({len(changes)} changes)")
    rep2 = Report()
    conformance(slug, gh_api(f"repos/{slug}"), owner, rep2, upstream)
    rep2.show(f"deftfolk: conformance of {slug}")
    sys.exit(1 if rep2.failed else 0)


if __name__ == "__main__":
    main()
