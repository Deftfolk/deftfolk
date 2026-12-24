"""Spend meter and GitHub backstop for the gh-aw workers (D-128, F7, F14). Thin glue over `gh`.

Usage (through `deploy/bin/deftfolk`, which sets the environment):
  deftfolk_spend.py enforce   read usage, write the ledger, disable an over-cap worker's workflow, re-enable it after
                              the reset (never while the stop switch is on)
  deftfolk_spend.py report    read usage and write the ledger; changes nothing on GitHub
  deftfolk_spend.py held      the workflow files held for spend, one per line (`deftfolk resume` keeps them disabled)

gh-aw's own `max-daily-ai-credits` guard skips workflow_dispatch runs, and every Deftfolk worker is dispatched, so the
daily cap is enforced here instead: GitHub refuses runs of a disabled workflow, whoever dispatches them.

Usage per run comes from the run's `usage` artifact. Completed runs are cached in spend/runs.json (a finished run's
usage never changes). A failed GitHub read makes that persona's figure unavailable (D-122): it is never read as zero,
and an unavailable figure neither disables nor re-enables anything.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "crew/scripts/common"))
import spend  # noqa: E402

DIR = Path(os.environ.get("DEFTFOLK_DIR", Path.home() / ".deftfolk"))
CONFIG = DIR / "config"
SPEND = DIR / "spend"
TIMEOUT = 60  # seconds per GitHub read
CACHE_DAYS = 40
FORK_WORKFLOWS = {"engineer.lock.yml", "reviewer.lock.yml"}  # D-132: a contribution fork has no release workflow


def repos_with(workflow, repos):
    """The connected repositories that carry this workflow: contribution forks (config/upstreams.json) only carry the
    Engineer and Reviewer, so the release persona is neither metered nor held there."""
    try:
        forks = set(json.loads((CONFIG / "upstreams.json").read_text()))
    except (OSError, ValueError):
        forks = set()
    return [r for r in repos if workflow in FORK_WORKFLOWS or r not in forks]


def owner_timezone():
    """The Mac's timezone (same rule as configure): the owner's day and month."""
    if os.environ.get("DEFTFOLK_TIMEZONE"):
        return os.environ["DEFTFOLK_TIMEZONE"]
    target = os.path.realpath("/etc/localtime")
    return target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else "UTC"


def gh(args, binary=False):
    """One gh call. Errors and timeouts raise RuntimeError; the token never reaches the message."""
    try:
        r = subprocess.run(["gh", *args], capture_output=True, timeout=TIMEOUT, text=not binary)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"gh {args[0]} timed out after {TIMEOUT}s") from None
    except OSError as e:
        raise RuntimeError(f"gh could not run: {e.strerror or e}") from None
    if r.returncode != 0:
        err = r.stderr if isinstance(r.stderr, str) else r.stderr.decode("utf-8", "replace")
        raise RuntimeError(f"gh {args[0]} failed: {spend_redact(err.strip().splitlines()[-1] if err.strip() else 'no message')}")
    return r.stdout


def spend_redact(text):
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    return text.replace(token, "***")[:200] if token else text[:200]


def gh_json(path):
    out = gh(["api", "--paginate", "--slurp", path])
    pages = json.loads(out) if out.strip() else None
    if not isinstance(pages, list):
        raise RuntimeError(f"unexpected response for {path.split('?')[0]}")
    return pages


def runs_since(repo, workflow, since):
    """Every run of a workflow created on or after `since` (a date), all pages."""
    pages = gh_json(f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=100&created=>={since:%Y-%m-%d}")
    runs = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("workflow_runs"), list):
            raise RuntimeError(f"unexpected run list for {workflow} in {repo}")
        runs += page["workflow_runs"]
    return runs


def run_usage(repo, run, persona):
    """(records, metered) for one completed run. No `usage` artifact means unmetered, not an error."""
    at = datetime.strptime(run["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    pages = gh_json(f"repos/{repo}/actions/runs/{run['id']}/artifacts?per_page=100")
    artifacts = [a for p in pages for a in (p.get("artifacts") or [] if isinstance(p, dict) else [])]
    usage = [a for a in artifacts if a.get("name") == "usage" and not a.get("expired")]
    if not usage:
        return [], False
    data = gh(["api", f"repos/{repo}/actions/artifacts/{usage[0]['id']}/zip"], binary=True)
    return spend.usage_from_artifact(data, persona, at), True


def read_github(repos, now, tz, cache):
    """(records, unavailable, unmetered, cache) for the gh-aw workers over the current month."""
    month_start, _ = spend.window_bounds("month", now, tz)
    since = month_start.astimezone(timezone.utc).date()
    records, unavailable, unmetered = [], {}, {}
    for persona, workflow in spend.WORKFLOWS.items():
        try:
            for repo in repos_with(workflow, repos):
                for run in runs_since(repo, workflow, since):
                    if run.get("status") != "completed":
                        continue  # still running: counted when it finishes; max-ai-credits bounds it meanwhile
                    key = f"{repo}#{run['id']}"
                    if key not in cache:
                        recs, metered = run_usage(repo, run, persona)
                        cache[key] = {"at": run["created_at"], "records": recs, "metered": metered}
                    entry = cache[key]
                    records += entry["records"]
                    if not entry["metered"]:
                        unmetered[persona] = unmetered.get(persona, 0) + 1
        except (RuntimeError, KeyError, TypeError, ValueError) as e:
            unavailable[persona] = str(e) if isinstance(e, RuntimeError) else f"unexpected response ({type(e).__name__})"
            records = [r for r in records if r.get("persona") != persona]
    horizon = (now - timedelta(days=CACHE_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cache = {k: v for k, v in cache.items() if v.get("at", "") >= horizon}
    return records, unavailable, unmetered, cache


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    os.chmod(tmp, 0o644)  # the Hermes container reads it through a read-only mount
    os.replace(tmp, path)


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default
    except ValueError:
        raise RuntimeError(f"{path.name} is corrupt; fix or remove it") from None


def stopped():
    return (DIR / "stopped").exists()


def workflow_state(repo, workflow):
    try:
        return json.loads(gh(["api", f"repos/{repo}/actions/workflows/{workflow}"])).get("state", "unknown")
    except (RuntimeError, ValueError):
        return "unknown"


def wait_state(repo, workflow, want, sleep=time.sleep):
    state = "unknown"
    for _ in range(6):  # GitHub applies enable and disable with a short delay
        state = workflow_state(repo, workflow)
        if state == want:
            return state
        sleep(2)
    return state


def set_workflow(repo, workflow, enable, sleep=time.sleep):
    try:
        gh(["workflow", "enable" if enable else "disable", workflow, "--repo", repo])
    except RuntimeError:
        pass  # already in that state is fine: the read-back decides
    return wait_state(repo, workflow, "active" if enable else "disabled_manually", sleep)


def enforce(budgets, held, repos, tz, sleep=time.sleep, is_stopped=stopped):
    """Disable over-cap workers and re-enable those back under. Returns (held, report lines, failed)."""
    lines, failed = [], False
    for b in budgets:
        workflow = spend.WORKFLOWS.get(b.persona)
        if not workflow:
            continue
        if b.state == "over":
            for repo in repos_with(workflow, repos):  # every run: a newly connected repository or a manual enable is disabled again
                if set_workflow(repo, workflow, False, sleep) != "disabled_manually":
                    lines.append(f"FAILED to disable {workflow} in {repo}")
                    failed = True
            if b.persona not in held:
                lines.append(f"{b.persona}: {b.reason}; {workflow} disabled until "
                             f"{b.resets_at.astimezone(tz):%Y-%m-%d %H:%M}")
            held[b.persona] = {"workflow": workflow, "since": held.get(b.persona, {}).get("since")
                               or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                               "until": b.resets_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        elif b.persona in held and spend.allowed(b):
            if is_stopped():
                lines.append(f"{b.persona}: back under its caps, but the stop switch is on; {workflow} stays disabled")
                continue
            ok = True
            for repo in repos_with(workflow, repos):
                state = set_workflow(repo, workflow, True, sleep)
                if is_stopped():  # stop ran meanwhile: it wins, and this enable is undone at once
                    for r in repos_with(workflow, repos):
                        set_workflow(r, workflow, False, sleep)
                    lines.append(f"{b.persona}: the stop switch went on while re-enabling; {workflow} disabled again")
                    ok = False
                    break
                if state != "active":
                    lines.append(f"FAILED to enable {workflow} in {repo} (state: {state})")
                    ok, failed = False, True
            if ok:
                del held[b.persona]
                lines.append(f"{b.persona}: back under its caps; {workflow} enabled")
        elif b.persona in held:
            lines.append(f"{b.persona}: still held ({b.state}: {b.reason})")
    return held, lines, failed


def meter(now, tz, repos):
    """Read gh-aw usage, write the ledger, and return every persona's budget as the Mac sees it."""
    cache = load_json(SPEND / "runs.json", {})
    records, unavailable, unmetered, cache = read_github(repos, now, tz, cache)
    write_json(SPEND / "runs.json", cache)
    ledger = {"generated_at": now.timestamp(), "timezone": getattr(tz, "key", str(tz)), "records": records,
              "unavailable": unavailable, "unmetered": unmetered}
    write_json(SPEND / "github.json", ledger)
    paths = {"config_dir": str(CONFIG), "ledger_path": str(SPEND / "github.json"),
             "profiles_dir": os.environ.get("DEFTFOLK_HERMES_PROFILES", "/nonexistent")}
    return [spend.check_budget(p, now, tz=tz, **paths) for p in spend.WORKFLOWS], unmetered


def main(argv):
    mode = argv[1] if len(argv) > 1 else ""
    if mode == "held":
        for entry in load_json(SPEND / "held.json", {}).values():
            print(entry["workflow"])
        return 0
    if mode not in ("enforce", "report"):
        sys.exit(__doc__)
    ensure_config()
    tz = spend.local_tz(owner_timezone())
    now = datetime.now(timezone.utc)
    repos = os.environ.get("CONNECTED_REPOS", "").strip('"').split()
    budgets, unmetered = meter(now, tz, repos)
    for b in budgets:
        extra = f" ({unmetered[b.persona]} runs without usage data)" if unmetered.get(b.persona) else ""
        print(f"deftfolk: spend {b.persona}: today {spend.figure_text(b.day)}, month {spend.figure_text(b.month)} USD, "
              f"{b.state}{': ' + b.reason if b.reason else ''}{extra}")
    if mode == "report":
        return 0
    held, lines, failed = enforce(budgets, load_json(SPEND / "held.json", {}), repos, tz)
    write_json(SPEND / "held.json", held)
    for line in lines:
        print(f"deftfolk: {line}", file=sys.stderr if line.startswith("FAILED") else sys.stdout)
    return 1 if failed else 0


def ensure_config():
    """Caps are on by default (F7): the first run copies the crew pack's defaults into the instance's config."""
    target = CONFIG / "spend.json"
    if not target.exists():
        crew = Path(os.environ.get("CREW_DIR") or REPO / "crew")
        CONFIG.mkdir(parents=True, exist_ok=True)
        target.write_text((crew / "spend.example.json").read_text())
        print(f"deftfolk: wrote default spend caps to {target}; adjust them there")
    for name in ("spend.json", "models.json"):  # the Hermes container reads both through a read-only mount
        if (CONFIG / name).exists():
            os.chmod(CONFIG / name, 0o644)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except RuntimeError as e:
        sys.exit(f"deftfolk: spend: {e}")
