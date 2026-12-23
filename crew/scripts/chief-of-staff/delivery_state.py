"""Delivery state for the Chief of staff's scheduled run (S3, D-100).

Hermes runs this as the delivery job's monitor script on every tick. It reads GitHub with the profile's read-only
token and the board with the hermes CLI, and prints the facts plus the actions they call for. Output is stable
(no timestamps) so Hermes wakes the Chief of staff only when something changed. It never changes anything itself.

Environment: DEFTFOLK_REPOS (space-separated owner/repo), DEFTFOLK_OWNER (the owner's GitHub login), GH_TOKEN.
"""
import json
import os
import re
import subprocess
import sys
import time

ENGINEER = "deftfolk-engineer[bot]"
REVIEWER = "deftfolk-reviewer[bot]"
WORKFLOW = "engineer.lock.yml"
REVIEW_WORKFLOW = "reviewer.lock.yml"
MAX_REVIEW = 2  # review attempts per head commit before the owner is asked
MAX_IMPLEMENT = 2  # attempts before the owner is asked
MAX_RETRY_WINDOWS = 4  # 2 hours of the same pending dispatches without a run before the owner is told
RUN_WINDOW_DAYS = 60  # attempt counts look back this far; older runs no longer count
MAX_FIX = 3  # fix runs per pull request before the owner is asked (D-91, AT-07: at most two review rounds)
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
RUN_NAME = re.compile(r"^Engineer #(\d+) (implement|fix|supersede) ?(\d*)$")
PASS_LINE = "Verdict: all criteria met"  # the reviewer's explicit pass; a COMMENT without it is not a pass
CLOSES = re.compile(r"(?i)\b(?:closes|fixes|resolves) #(\d+)\b")
# J7, D-120: what the owner can do about stuck work, recommended first. The delivery-loop skill words each option
# and its one GitHub step. "retry" works because attempts count only from the owner's latest agent:ready.
OPTIONS = {
    "stuck conflict": ("retry", "take-over", "close"),
    "stuck test-failed": ("retry", "take-over", "split"),
    "stuck changes-requested": ("edit-spec", "take-over", "retry"),
    "failed": ("split", "retry", "close"),
    "review-failed": ("review-yourself", "retry", "close"),
    "needs-owner": ("edit-spec", "split", "close"),
    "stalled": ("check-actions", "check-app", "pause"),
}


def options(situation):
    return "options=" + ",".join(OPTIONS[situation])


def quoted(text, n=70):
    """Untrusted titles: one line, JSON-quoted, truncated, so they cannot pose as facts or actions (audit A5)."""
    return json.dumps(" ".join((text or "").split())[:n])


def profile_token():
    """Hermes strips credentials from monitor-script environments, so read the profile's own read-only token (D-87)."""
    if os.environ.get("GH_TOKEN"):
        return os.environ["GH_TOKEN"]
    env = os.path.join(os.environ.get("HERMES_HOME", ""), ".env")
    if os.path.isfile(env):
        for line in open(env, encoding="utf-8"):
            if line.startswith("GH_TOKEN="):
                return line.split("=", 1)[1].strip()
    return ""


TIMEOUT = 60  # seconds per GitHub or board read; a hung read must not stall the tick (S8 chaos)
READ_ERRORS = (RuntimeError, KeyError, TypeError, ValueError, AttributeError, IndexError)


def redact(text):
    return text.replace(TOKEN, "***") if TOKEN else text


def read(args, what, token=True):
    """One read. Errors, timeouts and empty or malformed output raise RuntimeError: never an empty answer (D-122)."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT,
                           env={**os.environ, "GH_TOKEN": TOKEN} if TOKEN and token else None)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{what} timed out after {TIMEOUT}s") from None
    except OSError as e:
        raise RuntimeError(f"{what} could not run: {e.strerror or e}") from None
    if r.returncode != 0:
        raise RuntimeError(f"{what}: {redact(r.stderr.strip())[:200]}")
    if not r.stdout.strip():
        raise RuntimeError(f"{what}: empty response")
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise RuntimeError(f"{what}: malformed response") from None


def gh(path):
    return read(["gh", "api", "-H", "Accept: application/vnd.github+json", path], f"GitHub read failed for {path.split('?')[0]}")


def gh_list(path):
    items = gh(path)
    if not isinstance(items, list):
        raise RuntimeError(f"GitHub read failed for {path.split('?')[0]}: expected a list")
    return items


def gh_pages(path, key=None):
    """Every page of a list endpoint (audit B5-B7): a later item must never hide behind page one."""
    what = f"GitHub read failed for {path.split('?')[0]}"
    pages = read(["gh", "api", "--paginate", "--slurp", "-H", "Accept: application/vnd.github+json", path], what)
    if not isinstance(pages, list) or not pages:
        raise RuntimeError(f"{what}: unexpected response")
    out = []
    for page in pages:
        items = page.get(key) if key and isinstance(page, dict) else (page if not key else None)
        if not isinstance(items, list):  # an error object or a cut-off page is not "no items"
            raise RuntimeError(f"{what}: unexpected page")
        out += items
    return out


def since(days):
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() - days * 86400))


def cards():
    board = read(["hermes", "kanban", "list", "--json"], "board read failed", token=False)  # the board needs no GitHub token
    if not isinstance(board, list):
        raise RuntimeError("board read failed: expected a list")
    return {c["title"]: c for c in board if c.get("title", "").startswith("Deliver ")}


def runs_by_issue(repo):
    out = {}
    for run in gh_pages(f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?per_page=100&created=>={since(RUN_WINDOW_DAYS)}",
                        "workflow_runs"):
        m = RUN_NAME.fullmatch(run.get("display_title") or run.get("name") or "")
        if m:
            out.setdefault(int(m[1]), []).append({"mode": m[2], "pr": int(m[3]) if m[3] else None, "status": run["status"],
                                                  "conclusion": run.get("conclusion"), "created": run["created_at"],
                                                  "url": run["html_url"]})
    return out


def review_runs(repo):
    """Reviewer runs, keyed by pull request number where known (dispatch runs) and by head sha (PR-event runs)."""
    out = []
    for run in gh_pages(f"repos/{repo}/actions/workflows/{REVIEW_WORKFLOW}/runs?per_page=100&created=>={since(RUN_WINDOW_DAYS)}",
                        "workflow_runs"):
        m = re.fullmatch(r"Reviewer #(\d+)", run.get("display_title") or "")
        out.append({"pr": int(m[1]) if m else None, "sha": run.get("head_sha", ""), "event": run.get("event"),
                    "status": run["status"], "conclusion": run.get("conclusion"), "created": run["created_at"],
                    "url": run["html_url"]})
    return out


APPROVAL_QUERY = """query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issue(number:$n){
 timelineItems(last:100,itemTypes:[LABELED_EVENT,RENAMED_TITLE_EVENT]){nodes{__typename
  ... on LabeledEvent{createdAt actor{login} label{name}} ... on RenamedTitleEvent{createdAt actor{login}}}}
 userContentEdits(last:50){nodes{editedAt editor{login}}}}}}"""


def gh_graphql(query, **fields):
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for k, v in fields.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    body = read(args, "GitHub GraphQL read failed")
    if not isinstance(body, dict) or body.get("errors") or not body.get("data"):
        raise RuntimeError("GitHub GraphQL read failed: the response carried errors or no data")
    return body["data"]


def approval(repo, number, owner):
    """Who approved, and whether anyone else changed the issue since (S8 audit A1, A3).

    Reads the newest timeline events, so long issues cannot hide a later label. The approval covers the text the
    owner saw: a title or body edit by anyone but the owner after the label voids it until the owner labels again.
    Returns (approver_login, edited_by_or_None, approved_at). Attempts count only from approved_at, so the owner
    retries stuck work by removing and re-adding agent:ready (J7, D-120)."""
    o, r = repo.split("/", 1)
    issue = (gh_graphql(APPROVAL_QUERY, o=o, r=r, n=int(number)).get("repository") or {}).get("issue")
    if not issue:  # an unreadable issue is an outage, never "no approval needed"
        raise RuntimeError(f"GitHub GraphQL read failed: issue {repo}#{number} not returned")
    events = issue["timelineItems"]["nodes"]
    labels = [e for e in events if e["__typename"] == "LabeledEvent" and (e.get("label") or {}).get("name") == "agent:ready"]
    if not labels:
        return None, None, ""
    last = sorted(labels, key=lambda e: e["createdAt"])[-1]  # the newest label decides, whatever the order
    since, who = last["createdAt"], (last.get("actor") or {}).get("login")
    changes = [(e["createdAt"], (e.get("actor") or {}).get("login")) for e in events if e["__typename"] == "RenamedTitleEvent"]
    changes += [(e["editedAt"], (e.get("editor") or {}).get("login")) for e in issue["userContentEdits"]["nodes"]]
    later = sorted(login or "unknown" for at, login in changes if at > since and login != owner)
    return who, (later[-1] if later else None), since


def verdict(body):
    """The review's last `Verdict:` line (D-101). Quoting the pass line mid-sentence, or ending with another verdict,
    is not a pass; a footer gh-aw appends after the verdict does not hide it."""
    lines = [line.strip().strip("*_`> ").strip() for line in (body or "").splitlines()]
    verdicts = [line for line in lines if line.startswith("Verdict:")]
    return verdicts[-1] if verdicts else ""


def pr_facts(repo, pr):
    full = gh(f"repos/{repo}/pulls/{pr['number']}")
    head = full["head"]["sha"]
    head_date = gh(f"repos/{repo}/commits/{head}")["commit"]["committer"]["date"]
    # Only the GitHub Actions `test` check counts, as in branch protection (D-108 item 6): another App's check run
    # with the same name must not make a pull request look green.
    checks = [c for c in gh(f"repos/{repo}/commits/{head}/check-runs?check_name=test")["check_runs"]
              if (c.get("app") or {}).get("slug") == "github-actions"]
    test = checks[0]["conclusion"] or checks[0]["status"] if checks else "missing"
    reviews = [r for r in gh_pages(f"repos/{repo}/pulls/{pr['number']}/reviews?per_page=100") if r["user"]["login"] == REVIEWER]
    latest = reviews[-1] if reviews else None
    review = "none"
    if latest:
        passed = latest["state"] == "COMMENTED" and verdict(latest.get("body")) == PASS_LINE
        review = ("changes-requested" if latest["state"] == "CHANGES_REQUESTED" else "passed" if passed else "unverified") + \
                 ("" if latest["commit_id"] == head else " (older commit)")
    return {"number": pr["number"], "url": pr["html_url"], "head": head[:7], "head_date": head_date,
            "conflict": full.get("mergeable_state") == "dirty", "test": test, "review": review,
            "review_date": latest["submitted_at"] if latest else "", "merged": bool(full.get("merged_at")),
            "state": full["state"]}


def repo_state(repo, owner, board, actions, lines):
    default = gh(f"repos/{repo}")["default_branch"]
    runs = runs_by_issue(repo)
    busy = any(r["status"] in ACTIVE for rs in runs.values() for r in rs)
    reviews_ran = review_runs(repo)
    # Every open PR (a PR waiting for the owner must never look missing), plus the newest closed ones for merges.
    pulls = [p for p in gh_pages(f"repos/{repo}/pulls?state=open&per_page=100")
             + gh_list(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100")
             if p["user"]["login"] == ENGINEER and p["title"].startswith("[agent] ")]
    pr_for = {}
    for p in pulls:
        m = CLOSES.search(p.get("body") or "")
        if m:
            pr_for.setdefault(int(m[1]), []).append(p)
    issues = {i["number"]: i for i in gh_pages(f"repos/{repo}/issues?labels=agent:ready&state=open&per_page=100")
              if "pull_request" not in i}
    # Board titles are not trusted (D-64): only an exact "Deliver owner/repo#N" title tracks an issue.
    tracked = {int(m[1]) for t in board for m in [re.fullmatch(rf"Deliver {re.escape(repo)}#(\d+)", t)] if m}
    lines.append(f"repo {repo} (default branch {default}); engineer {'busy' if busy else 'idle'}")
    # V2: a finished spec reaches the owner as a decision right away, not only in the next brief.
    for spec in gh_pages(f"repos/{repo}/issues?labels=triage:done&state=open&per_page=100"):
        names = {l["name"] for l in spec.get("labels", [])}
        if "pull_request" in spec or names & {"agent:ready", "needs:owner"}:
            continue
        lines.append(f"  issue #{spec['number']} {quoted(spec['title'])}: specified, waiting for the owner's approval")
        actions.append(f"tell-owner spec-ready repo={repo} issue={spec['number']} url={spec['html_url']}")
    dispatch = []  # at most one engineer dispatch per repository per tick; fixes first

    for number in sorted(set(issues) | tracked | {n for n in pr_for if n in tracked}):
        card = board.get(f"Deliver {repo}#{number}")
        issue = issues.get(number)
        labels = {l["name"] for l in (issue or {}).get("labels", [])}
        title = quoted((issue or {}).get("title", ""))
        approved_at = ""
        if issue:
            who, edited_by, approved_at = approval(repo, number, owner)
            if who != owner:
                lines.append(f"  issue #{number} {title}: agent:ready added by {who}, not the owner; not approved")
                actions.append(f"tell-owner unapproved repo={repo} issue={number} labelled_by={who}")
                continue
            if edited_by:
                lines.append(f"  issue #{number} {title}: edited by {edited_by} after the owner approved; not approved")
                actions.append(f"tell-owner edited-after-approval repo={repo} issue={number} edited_by={edited_by}")
                continue
        issue_runs = [r for r in runs.get(number, []) if r["created"] > approved_at]
        prs = pr_for.get(number, [])
        open_prs = [p for p in prs if p["state"] == "open"]
        merged = [p for p in prs if p.get("merged_at")]
        card_txt = f"card {card['id']} {card['status']}" if card else "no card"
        if merged and not open_prs:
            url = merged[0]["html_url"]
            lines.append(f"  issue #{number}: merged in {url}; {card_txt}")
            if card and card["status"] not in ("done", "archived"):
                actions.append(f"complete-card card={card['id']} published_pr={url}")
            continue
        if not issue:
            if card and card["status"] not in ("done", "archived"):
                lines.append(f"  issue #{number}: no longer approved or closed without a merged PR; {card_txt}")
                actions.append(f"block-card card={card['id']} reason=\"issue closed or approval removed without a merged PR\"")
            continue
        if not card:
            actions.append(f"create-card repo={repo} issue={number}")
        if "needs:owner" in labels:
            lines.append(f"  issue #{number} {title}: waiting for the owner (needs:owner); {card_txt}")
            actions.append(f"tell-owner needs-owner repo={repo} issue={number} url={issue['html_url']} {options('needs-owner')}")
            continue
        if len(open_prs) > 1:  # a superseded PR the Engineer could not close (D-103)
            actions.append(f"tell-owner close-superseded repo={repo} issue={number} "
                           f"prs={','.join(p['html_url'] for p in open_prs[1:])} keep={open_prs[0]['html_url']}")
        if open_prs:
            f = pr_facts(repo, open_prs[0])
            fix_runs = [r for r in issue_runs if r["mode"] in ("fix", "supersede") and r["pr"] == f["number"]]
            running = [r for r in issue_runs if r["status"] in ACTIVE]
            lines.append(f"  issue #{number} {title}: PR #{f['number']} head {f['head']} test={f['test']} "
                         f"review={f['review']} conflict={'yes' if f['conflict'] else 'no'} fix-runs={len(fix_runs)}; {card_txt}")
            if running:
                continue
            reason = "conflict" if f["conflict"] else "test-failed" if f["test"] in ("failure", "timed_out", "cancelled") \
                else "changes-requested" if f["review"] == "changes-requested" else None
            if reason:
                since = max(f["head_date"], f["review_date"])
                tried = [r for r in fix_runs if r["created"] > since]
                if tried or len(fix_runs) >= MAX_FIX:
                    actions.append(f"tell-owner stuck repo={repo} issue={number} pr={f['url']} reason={reason} "
                                   f"fix-runs={len(fix_runs)} last-run={(tried or fix_runs)[-1]['url']} "
                                   f"{options('stuck ' + reason)}")
                elif reason == "conflict":  # merging main would drag its .github changes into the PR (D-103)
                    dispatch.append(f"dispatch-supersede repo={repo} issue={number} pr={f['number']} ref={default}")
                else:
                    dispatch.append(f"dispatch-fix repo={repo} issue={number} pr={f['number']} reason={reason} ref={default}")
            elif f["test"] == "success" and f["review"] == "passed":
                actions.append(f"tell-owner ready-to-merge repo={repo} issue={number} pr={f['url']}")
            elif f["test"] == "success" and (f["review"] in ("none", "unverified") or f["review"].endswith("(older commit)")):
                # The review for this head is missing: wait for a running review, else retry a failed one.
                seen = [r for r in reviews_ran if (r["pr"] == f["number"] and r["created"] > f["head_date"])
                        or (r["event"] == "pull_request" and r["sha"].startswith(f["head"]))]
                if f["review"] == "unverified" and not seen:  # an unverified review counts as one attempt
                    seen = [{"status": "completed", "url": f["url"], "created": f["review_date"]}]
                attempts = [r for r in seen if r["created"] > approved_at]  # the owner's re-approval restarts the count
                if any(r["status"] in ACTIVE for r in seen):
                    lines.append(f"  PR #{f['number']}: reviewer running")
                elif not seen:
                    lines.append(f"  PR #{f['number']}: waiting for the reviewer to start")
                elif not attempts:  # the owner re-approved after failed reviews: start one again
                    actions.append(f"dispatch-review repo={repo} issue={number} pr={f['number']} ref={default}")
                elif len(attempts) >= MAX_REVIEW:
                    actions.append(f"tell-owner review-failed repo={repo} issue={number} pr={f['url']} "
                                   f"attempts={len(attempts)} last-run={attempts[0]['url']} {options('review-failed')}")
                else:
                    actions.append(f"dispatch-review repo={repo} issue={number} pr={f['number']} ref={default}")
            continue
        impl = [r for r in issue_runs if r["mode"] == "implement"]
        if any(r["status"] in ACTIVE for r in impl):
            lines.append(f"  issue #{number} {title}: engineer implementing ({impl[0]['url']}); {card_txt}")
        elif len(impl) >= MAX_IMPLEMENT:
            lines.append(f"  issue #{number} {title}: {len(impl)} engineer runs without a pull request; {card_txt}")
            actions.append(f"tell-owner failed repo={repo} issue={number} runs={len(impl)} last-run={impl[0]['url']} "
                           f"{options('failed')}")
        else:
            lines.append(f"  issue #{number} {title}: approved, {len(impl)} engineer runs so far; {card_txt}")
            dispatch.append(f"dispatch-implement repo={repo} issue={number} ref={default}")
    if dispatch and not busy:
        dispatch.sort(key=lambda a: (a.startswith("dispatch-implement"), a))
        actions.append(dispatch[0])
        if len(dispatch) > 1:
            lines.append(f"  queued after this: {', '.join(a.split()[2] for a in dispatch[1:])}")
    elif dispatch:
        lines.append(f"  waiting for the engineer: {', '.join(a.split()[2] for a in dispatch)}")


TOKEN = ""


def main():
    global TOKEN
    TOKEN = profile_token()
    repos = os.environ.get("DEFTFOLK_REPOS", "").split()
    owner = os.environ.get("DEFTFOLK_OWNER", "")
    if not repos or not owner:
        print("delivery: DEFTFOLK_REPOS or DEFTFOLK_OWNER is not set; nothing to coordinate")
        return
    lines, actions = [], []
    try:
        board = cards()
        for repo in repos:
            repo_state(repo, owner, board, actions, lines)
    except READ_ERRORS as e:  # stable text, so a lasting outage wakes the agent once, not every tick
        print(f"delivery: cannot read state: {e if isinstance(e, RuntimeError) else 'unexpected response (' + type(e).__name__ + ')'}")
        print("ACTIONS\ntell-owner state-unavailable")
        return
    window = int(time.time()) // 1800
    stalled = pending_windows(actions, window) >= MAX_RETRY_WINDOWS
    if stalled:  # audit B4: the same dispatches keep failing to start runs; stop re-waking and tell the owner once
        actions = [a for a in actions if a.startswith("tell-owner")] + \
                  [f"tell-owner stalled pending={','.join(sorted(a.split()[0] for a in actions if not a.startswith('tell-owner')))} "
                   f"{options('stalled')}"]
    print("\n".join(lines))
    print("ACTIONS")
    print("\n".join(actions) if actions else "none")
    if any(not a.startswith("tell-owner") for a in actions):
        # Pending work re-wakes the agent every 30 minutes in case a previous run did not act.
        print(f"retry-window {window}")


def pending_windows(actions, window):
    """How many 30-minute windows the same pending dispatches have waited. Kept in the profile's own home."""
    pending = sorted(a for a in actions if not a.startswith("tell-owner"))
    path = os.path.join(os.environ.get("HERMES_HOME") or "/tmp", "delivery_pending.json")
    try:
        state = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if not pending:
        state = {}
    elif state.get("pending") != pending:
        state = {"pending": pending, "since": window}
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except OSError:
        pass
    return window - state["since"] if pending else 0


if __name__ == "__main__":
    sys.exit(main())
