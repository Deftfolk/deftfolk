"""Facts for the PM's weekly plan and review (S6, F11, D-106).

Prints the owner's mission and goals from the pinned HQ issue, what shipped in the last seven days, what waits on the
owner, and the open backlog, for every connected repository. Read-only; the PM writes the review from these facts.
"""
import os
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pm_facts as pf  # noqa: E402

DAYS = 7
GOALS_FILE = "hq/goals.md"
MAX_BACKLOG = 30
PLACEHOLDER = re.compile(r"^<.*>$")
PLAIN_LABEL = re.compile(r"[A-Za-z0-9:._/-]+")


def section(body, name):
    m = re.search(rf"^##\s*{name}\s*$(.*?)(?=^##\s|\Z)", body or "", re.M | re.S | re.I)
    return m.group(1).strip() if m else ""


def mission_and_goals(body):
    """The owner writes these in the HQ issue body. Placeholders count as not set."""
    mission = " ".join(section(body, "Mission").split())
    goals = [g.strip() for g in re.findall(r"^\s*(?:\d+[.)]|[-*])\s+(.+)$", section(body, "Goals"), re.M)]
    goals = [g for g in goals if not PLACEHOLDER.match(g)][:3]
    return ("" if PLACEHOLDER.match(mission) else mission), goals


def hq(repo, owner):
    for issue in pf.gh_pages(f"repos/{repo}/issues?state=open&per_page=100&creator={owner}"):  # page two is not "none"
        if issue["title"] == pf.HQ_TITLE and "pull_request" not in issue:
            return issue
    return None


def iso(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def week(repo, since):
    lines = []
    for pr in pf.gh_list(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100"):
        if pr.get("merged_at") and iso(pr["merged_at"]) >= since:
            lines.append(f"  merged {pr['html_url']} {pf.title(pr)} by {pr['user']['login']} on {pr['merged_at'][:10]}")
    for issue in pf.gh_list(f"repos/{repo}/issues?state=closed&per_page=100&since={since.strftime('%Y-%m-%dT%H:%M:%SZ')}"):
        if "pull_request" not in issue and issue.get("closed_at") and iso(issue["closed_at"]) >= since:
            lines.append(f"  closed {issue['html_url']} {pf.title(issue)} ({issue.get('state_reason') or 'closed'})")
    for rel in pf.gh_list(f"repos/{repo}/releases?per_page=10"):
        stamp = rel.get("published_at") or rel.get("created_at") or ""
        if stamp and iso(stamp) >= since:
            lines.append(f"  release {pf.title({'title': rel['tag_name']}, 40)} {'draft' if rel.get('draft') else 'published'} {rel['html_url']}")
    return lines


def backlog(repo, owner):
    groups = {"approved": [], "awaiting-approval": [], "needs-owner": [], "feedback": [], "other": []}
    for issue in sorted(pf.open_issues(repo), key=lambda i: i["created_at"]):
        if issue["title"] == pf.HQ_TITLE and (issue.get("user") or {}).get("login") == owner:
            continue  # only the owner's HQ issue is hidden; anyone else's issue with that title is backlog
        names = pf.labels(issue)
        key = ("approved" if "agent:ready" in names else "needs-owner" if "needs:owner" in names
               else "awaiting-approval" if "triage:done" in names
               else "feedback" if names & set(pf.FEEDBACK_LABELS) else "other")
        tags = ",".join(n if PLAIN_LABEL.fullmatch(n) else pf.title({"title": n}, 50) for n in sorted(names)) or "none"
        groups[key].append(f"  {key} {issue['html_url']} {pf.title(issue)} labels={tags} opened={issue['created_at'][:10]}")
    out = [line for key in groups for line in groups[key]]
    return out[:MAX_BACKLOG] + ([f"  and {len(out) - MAX_BACKLOG} more"] if len(out) > MAX_BACKLOG else [])


def main(now=None):
    repos, owner = pf.repos(), pf.owner()
    if not repos or not owner:
        print("WEEKLY unavailable: DEFTFOLK_REPOS or DEFTFOLK_OWNER is not set")
        return
    since = (now or datetime.now(timezone.utc)) - timedelta(days=DAYS)
    try:
        issue = hq(repos[0], owner)
        merged = pf.merged_file(repos[0], GOALS_FILE)
        others = [] if merged is not None or not issue else sorted(pf.editors(repos[0], issue["number"]) - {owner})
        source = merged if merged is not None else (issue["body"] if issue and not others else "")
        mission, goals = mission_and_goals(source)
        print(f"HQ {repos[0]}#{issue['number']}" if issue else "HQ none")
        print(f"GOALS SOURCE {GOALS_FILE} (merged by the owner)" if merged is not None else "GOALS SOURCE the HQ issue")
        if others:  # someone else rewrote the owner's goals: do not steer the review by them
            print(f"MISSION untrusted: the HQ issue body was edited by {', '.join(others)}; ask the owner to check it")
        else:
            print(f"MISSION {mission or 'not set'}")
        print("GOALS" + ("" if goals else " not set"))
        for n, goal in enumerate(goals, 1):
            print(f"  {n}. {goal}")
        print(f"WEEK since {since.strftime('%Y-%m-%d')}")
        for repo in repos:
            print(f"REPO {repo}")
            shipped = week(repo, since)
            open_ = backlog(repo, owner)
            for name, lines in (("SHIPPED", shipped), ("OPEN", open_)):
                print(name if lines else f"{name} nothing")
                for line in lines:
                    print(line)
    except pf.READ_ERRORS as e:
        print(f"WEEKLY unavailable: {e if isinstance(e, RuntimeError) else 'unexpected response (' + type(e).__name__ + ')'}")


def spend_gate():
    """D-128: the wake gate as the last line when the pm may not spend."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
    try:
        import spend
    except ImportError:
        print('{"wakeAgent": false}')
        return
    spend.print_gate("pm", quiet_when_allowed=True)


if __name__ == "__main__":
    main()
    spend_gate()
