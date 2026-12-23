"""Feedback waiting for the PM (S6, F12, D-106).

Hermes runs this as the feedback job's monitor script. It lists open issues that people other than the owner and
the crew opened and that nobody has triaged yet, oldest first, at most MAX_ITEMS per run. Output is stable (no
timestamps), so the PM wakes only when the list changes. It never changes anything itself.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pm_facts as pf  # noqa: E402

MAX_ITEMS = 5  # bounds one run's work and model spend; the rest wait for the next change
SKIP = set(pf.FEEDBACK_LABELS) | {"triage:done", "agent:ready", "needs:owner"}


def waiting(repo, owner):
    out = []
    for issue in pf.open_issues(repo):
        user = issue.get("user") or {}
        if user.get("login") == owner or user.get("type") == "Bot" or pf.labels(issue) & SKIP:
            continue
        if issue.get("title") == pf.HQ_TITLE:
            continue
        out.append((issue["created_at"], f"feedback repo={repo} issue={issue['number']} author={user.get('login')} "
                                         f"title={pf.title(issue)}"))
    return out


def main():
    repos, owner = pf.repos(), pf.owner()
    if not repos or not owner:
        print("FEEDBACK unavailable: DEFTFOLK_REPOS or DEFTFOLK_OWNER is not set")
        return
    try:
        items = sorted(item for repo in repos for item in waiting(repo, owner))
    except RuntimeError as e:
        print(f"FEEDBACK unavailable: {e}")
        return
    print(f"FEEDBACK {len(items)} waiting" if items else "FEEDBACK none")
    for _, line in items[:MAX_ITEMS]:
        print(line)
    if len(items) > MAX_ITEMS:
        print(f"and {len(items) - MAX_ITEMS} more after these are triaged")


if __name__ == "__main__":
    main()
