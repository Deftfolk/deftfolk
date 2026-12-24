"""Feedback and owner ideas waiting for the PM (S6, F12, D-106, J2b D-120).

Hermes runs this as the feedback job's monitor script. It lists two things, oldest first, at most MAX_ITEMS each:

- FEEDBACK: open issues that people other than the owner and the crew opened and that nobody has triaged yet;
- IDEAS: open issues the owner opened in the last IDEA_WINDOW_DAYS with no label at all, which Product turns into a
  new, linked spec issue (J2b) and then labels `triage:specced`, so they are not listed again. Older or labelled owner
  issues are the owner's own backlog and are left alone. An idea whose body someone other than the owner edited, or
  whose title someone else renamed, is listed as `idea-untrusted`: the text may not be the owner's.

Output is stable (no timestamps), so the PM wakes only when a list changes. It never changes anything itself.
Titles are untrusted text and are JSON-quoted.
"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pm_facts as pf  # noqa: E402

MAX_ITEMS = 5  # bounds one run's work and model spend; the rest wait for the next change
IDEA_WINDOW_DAYS = 14  # connecting a repository must not turn the owner's whole backlog into specs
SKIP = set(pf.FEEDBACK_LABELS) | {"triage:done", "triage:specced", "agent:ready", "needs:owner"}


def waiting(repo, owner, issues=None):
    out = []
    for issue in issues if issues is not None else pf.open_issues(repo):
        user = issue.get("user") or {}
        # The owner's own issues (the HQ issue among them) are skipped; anyone else's is feedback, whatever its title.
        if user.get("login") == owner or user.get("type") == "Bot" or pf.labels(issue) & SKIP:
            continue
        out.append((issue["created_at"], f"feedback repo={repo} issue={issue['number']} author={user.get('login')} "
                                         f"title={pf.title(issue)}"))
    return out


def ideas(repo, owner, now, issues=None):
    """The owner's fresh, unlabelled issues (J2b). The editor check runs only on the listed few."""
    cutoff = (now - timedelta(days=IDEA_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [(i["created_at"], repo, i) for i in (issues if issues is not None else pf.open_issues(repo))
            if (i.get("user") or {}).get("login") == owner and not i.get("labels") and i.get("title") != pf.HQ_TITLE
            and i["created_at"] >= cutoff]


def idea_line(repo, issue, owner):
    others = sorted(pf.editors(repo, issue["number"]) - {owner})
    if others:
        return f"idea-untrusted repo={repo} issue={issue['number']} edited_by={others[-1]} title={pf.title(issue)}"
    return f"idea repo={repo} issue={issue['number']} title={pf.title(issue)}"


def main(now=None):
    now = now or datetime.now(timezone.utc)
    repos, owner = pf.repos(), pf.owner()
    if not repos or not owner:
        print("FEEDBACK unavailable: DEFTFOLK_REPOS or DEFTFOLK_OWNER is not set")
        return
    try:
        items, found = [], []
        for repo in repos:
            issues = pf.open_issues(repo)
            items += waiting(repo, owner, issues)
            found += ideas(repo, owner, now, issues)
        found.sort(key=lambda t: (t[0], t[1], t[2]["number"]))
        idea_lines = [idea_line(repo, issue, owner) for _, repo, issue in found[:MAX_ITEMS]]
    except pf.READ_ERRORS as e:
        print(f"FEEDBACK unavailable: {e if isinstance(e, RuntimeError) else 'unexpected response (' + type(e).__name__ + ')'}")
        return
    items.sort()
    print(f"FEEDBACK {len(items)} waiting" if items else "FEEDBACK none")
    for _, line in items[:MAX_ITEMS]:
        print(line)
    if len(items) > MAX_ITEMS:
        print(f"and {len(items) - MAX_ITEMS} more after these are triaged")
    print(f"IDEAS {len(found)} waiting" if found else "IDEAS none")
    for line in idea_lines:
        print(line)
    if len(found) > MAX_ITEMS:
        print(f"and {len(found) - MAX_ITEMS} more ideas after these are specified")


def spend_hold():
    """D-128: a stable hold line while the pm may not spend, so this monitor wakes the job when it lifts."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
    try:
        import spend
    except ImportError:
        print("SPEND HOLD pm unavailable")
        return
    spend.print_hold("pm")


if __name__ == "__main__":
    main()
    spend_hold()
