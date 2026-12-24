"""`deftfolk outcomes [--days N] [--json]`: what happened to the work the owner delegated (docs/product.md success
measures, docs/validation.md). Read-only, deterministic, no model.

Reads GitHub with `gh` and GH_TOKEN (`deploy/bin/deftfolk` passes the read-only token, secrets/gh-readonly.token),
for every repository in DEFTFOLK_REPOS (else CONNECTED_REPOS). The owner is DEFTFOLK_OWNER, else MM_OWNER_USERNAME.
Crew bot logins come from crew/apps.json. The computation is crew/scripts/common/outcomes.py.

Every list is read with all its pages, and a page that is not a list is a failure, never "no more items". A failed
read makes that repository `unavailable` with the reason and the command exits 1: it never reports zeros (D-122).
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "crew/scripts/common"))
import outcomes  # noqa: E402

TIMEOUT = 60
ENGINEER_WORKFLOW = "engineer.lock.yml"


def redact(text):
    token = os.environ.get("GH_TOKEN") or ""
    return (text.replace(token, "***") if token else text)[:200]


def pages(path, key=None):
    """Every page of a GitHub list endpoint. Errors, empty output and malformed pages raise RuntimeError."""
    what = f"GitHub read failed for {path.split('?')[0]}"
    try:
        r = subprocess.run(["gh", "api", "--paginate", "--slurp", "-H", "Accept: application/vnd.github+json", path],
                           capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{what}: timed out after {TIMEOUT}s") from None
    except OSError as e:
        raise RuntimeError(f"{what}: gh could not run: {e.strerror or e}") from None
    if r.returncode != 0:
        raise RuntimeError(f"{what}: {redact(r.stderr.strip()) or 'no message'}")
    try:
        body = json.loads(r.stdout)
    except ValueError:
        raise RuntimeError(f"{what}: malformed response") from None
    if not isinstance(body, list) or not body:
        raise RuntimeError(f"{what}: unexpected response")
    out = []
    for page in body:
        items = page.get(key) if key and isinstance(page, dict) else (page if not key else None)
        if not isinstance(items, list):  # an error object or a cut-off page is not "no items"
            raise RuntimeError(f"{what}: unexpected page")
        out += items
    return out


def read_repo(repo, owner, bots, now, days, fetch=pages):
    """The facts outcomes.repository needs, or {"repo", "error"} on any read failure."""
    since = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        issues = [i for i in fetch(f"repos/{repo}/issues?state=all&since={since}&per_page=100")
                  if "pull_request" not in i]
        for i in issues:
            i["timeline"] = fetch(f"repos/{repo}/issues/{i['number']}/timeline?per_page=100")
        facts = {"repo": repo, "issues": issues,
                 "pulls": fetch(f"repos/{repo}/pulls?state=all&sort=created&direction=desc&per_page=100"),
                 "runs": fetch(f"repos/{repo}/actions/workflows/{ENGINEER_WORKFLOW}/runs?per_page=100"
                               f"&created=>={since[:10]}", "workflow_runs"),
                 "details": {}}
        for n in outcomes.needed(facts, owner, bots, now, days):
            facts["details"][n] = {"timeline": fetch(f"repos/{repo}/issues/{n}/timeline?per_page=100"),
                                   "commits": fetch(f"repos/{repo}/pulls/{n}/commits?per_page=100")}
        return facts
    except (RuntimeError, outcomes.FactsError, KeyError, TypeError) as e:
        return {"repo": repo, "error": str(e) or type(e).__name__}


def main(argv=None, now=None, fetch=pages):
    ap = argparse.ArgumentParser(prog="deftfolk outcomes", description=__doc__.split("\n\n")[0])
    ap.add_argument("--days", type=int, default=30, help="window: issues first approved in the last N days (default 30)")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    if args.days < 1:
        ap.error("--days must be at least 1")
    repos = (os.environ.get("DEFTFOLK_REPOS") or os.environ.get("CONNECTED_REPOS") or "").strip('"').split()
    owner = os.environ.get("DEFTFOLK_OWNER") or os.environ.get("MM_OWNER_USERNAME") or ""
    if not owner:
        print("deftfolk outcomes: unavailable: no owner login (set MM_OWNER_USERNAME in config.env)", file=sys.stderr)
        return 1
    try:
        bots = outcomes.bot_logins(json.loads((REPO / "crew/apps.json").read_text()))
    except (OSError, ValueError, outcomes.FactsError) as e:
        print(f"deftfolk outcomes: unavailable: crew bot identities: {e}", file=sys.stderr)
        return 1
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    facts = [read_repo(r, owner, bots, now, args.days, fetch) for r in repos]
    rep = outcomes.report(facts, owner, bots, now, args.days)
    sys.stdout.write(json.dumps(rep, indent=1, sort_keys=True) + "\n" if args.json else outcomes.render(rep))
    return 1 if rep["total"] == outcomes.UNAVAILABLE else 0


if __name__ == "__main__":
    sys.exit(main())
