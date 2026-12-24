"""Feedback and owner ideas waiting for the PM (S6, F12, D-106, J2b D-120).

Hermes runs this as the feedback job's pre-run script. It lists two things, oldest first, at most MAX_ITEMS each:

- FEEDBACK: open issues that people other than the owner and the crew opened and that nobody has triaged yet;
- IDEAS: open issues the owner opened in the last IDEA_WINDOW_DAYS with no label at all, which Product turns into a
  new, linked spec issue (J2b) and then labels `triage:specced`, so they are not listed again. Older or labelled owner
  issues are the owner's own backlog and are left alone. An idea whose body someone other than the owner edited, or
  whose title someone else renamed, is listed as `idea-untrusted`: the text may not be the owner's.

It is the job's pre-run script, not a Hermes monitor (D-151). A monitor commits its hash when the run is admitted,
not when it succeeds, so an idea offered to a run that then failed (a model endpoint 401, live S-040) was never
offered again. Both lists empty themselves (Product labels what it handles), so the job wakes only while something is
listed; otherwise the last line is the closed wake gate and Hermes skips the agent. A listed item is offered again,
with backoff, until it leaves the list (RETRY: after 30 minutes, then 1, 2, 4, 8 and at most 12 hours), so a failed
run is retried and an item Product cannot finish costs at most two runs a day. Offers are kept in
$HERMES_HOME/feedback_offers.json. The last line is the spend gate (D-128): while the pm is held nothing is offered.

It never changes anything on GitHub. Titles are untrusted text and are JSON-quoted.
"""
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pm_facts as pf  # noqa: E402

MAX_ITEMS = 5  # bounds one run's work and model spend; the rest wait for the next change
IDEA_WINDOW_DAYS = 14  # connecting a repository must not turn the owner's whole backlog into specs
SKIP = set(pf.FEEDBACK_LABELS) | {"triage:done", "triage:specced", "agent:ready", "needs:owner"}
STATE = "feedback_offers.json"
RETRY, RETRY_MAX = timedelta(minutes=30), timedelta(hours=12)  # the first retry is the next 30-minute run
SLACK = timedelta(minutes=5)  # a run that starts a little early still counts as due
GATE_CLOSED = '{"wakeAgent": false}'


def waiting(repo, owner, issues=None):
    """[(created, key, line)] for the feedback issues nobody has triaged yet."""
    out = []
    for issue in issues if issues is not None else pf.open_issues(repo):
        user = issue.get("user") or {}
        # The owner's own issues (the HQ issue among them) are skipped; anyone else's is feedback, whatever its title.
        if user.get("login") == owner or user.get("type") == "Bot" or pf.labels(issue) & SKIP:
            continue
        out.append((issue["created_at"], f"feedback {repo}#{issue['number']}",
                    f"feedback repo={repo} issue={issue['number']} author={user.get('login')} title={pf.title(issue)}"))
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


def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def load_offers(path):
    """{key: {"at": iso, "n": offers}}; a missing or unreadable file is no offers yet (every item is offered)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if isinstance(v, dict) and isinstance(v.get("n"), int)
                and isinstance(v.get("at"), str)} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_offers(path, offers):
    """Atomic, so a crash never leaves a half-written file. A failed write only means items are offered sooner."""
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".feedback_offers.")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(offers, f, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        pass


def due(offer, now):
    """Offered never, or long enough ago: 30 minutes after the first offer, doubling up to 12 hours."""
    if not offer:
        return True
    wait = min(RETRY * 2 ** max(offer["n"] - 1, 0), RETRY_MAX)
    try:
        at = datetime.strptime(offer["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return now >= at + wait - SLACK


def spend_allowed():
    """D-128: may the pm spend now? Without the meter the job holds, never opens."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
    try:
        import spend
    except ImportError:
        return False
    return spend.allowed(spend.check_budget("pm"))


def main(now=None, state=None, allowed=spend_allowed):
    """Print the lists for one run and return whether to wake the agent. When it returns False it has printed the
    reason, if any (nothing when nothing is listed), and spend_gate closes the run."""
    now = now or datetime.now(timezone.utc)
    repos, owner = pf.repos(), pf.owner()
    if not repos or not owner:
        print("FEEDBACK unavailable: DEFTFOLK_REPOS or DEFTFOLK_OWNER is not set")
        return False
    try:
        items, found = [], []
        for repo in repos:
            issues = pf.open_issues(repo)
            items += waiting(repo, owner, issues)
            found += ideas(repo, owner, now, issues)
    except pf.READ_ERRORS as e:  # nothing to work from: an outage never wakes the model or counts as an offer
        print(f"FEEDBACK unavailable: {e if isinstance(e, RuntimeError) else 'unexpected response (' + type(e).__name__ + ')'}")
        return False
    path = state or os.path.join(os.environ.get("HERMES_HOME") or "/tmp", STATE)
    if not items and not found:  # nothing listed: only the closed gate is printed, and Hermes skips the agent
        if load_offers(path):
            save_offers(path, {})  # everything offered was handled
        return False
    if not allowed():
        print(f"FEEDBACK {len(items)} waiting, IDEAS {len(found)} waiting: held, the pm may not spend now")
        return False
    offers = load_offers(path)
    listed = {key for _, key, _ in items} | {f"idea {repo}#{i['number']}" for _, repo, i in found}
    offers = {k: v for k, v in offers.items() if k in listed}  # handled (labelled) items leave the file too
    items.sort()
    found.sort(key=lambda t: (t[0], t[1], t[2]["number"]))
    fresh = [t for t in items if due(offers.get(t[1]), now)]
    fresh_ideas = [t for t in found if due(offers.get(f"idea {t[1]}#{t[2]['number']}"), now)]
    if not fresh and not fresh_ideas:
        save_offers(path, offers)
        print(f"FEEDBACK {len(items)} waiting, IDEAS {len(found)} waiting: all offered recently, retried later")
        return False
    try:
        idea_lines = [idea_line(repo, issue, owner) for _, repo, issue in fresh_ideas[:MAX_ITEMS]]
    except pf.READ_ERRORS as e:
        print(f"FEEDBACK unavailable: {e if isinstance(e, RuntimeError) else 'unexpected response (' + type(e).__name__ + ')'}")
        return False
    for key in [k for _, k, _ in fresh[:MAX_ITEMS]] + [f"idea {r}#{i['number']}" for _, r, i in fresh_ideas[:MAX_ITEMS]]:
        offers[key] = {"at": stamp(now), "n": offers.get(key, {}).get("n", 0) + 1}
    save_offers(path, offers)
    print(f"FEEDBACK {len(fresh)} waiting" if fresh else "FEEDBACK none")
    for _, _, line in fresh[:MAX_ITEMS]:
        print(line)
    if len(fresh) > MAX_ITEMS:
        print(f"and {len(fresh) - MAX_ITEMS} more after these are triaged")
    print(f"IDEAS {len(fresh_ideas)} waiting" if fresh_ideas else "IDEAS none")
    for line in idea_lines:
        print(line)
    if len(fresh_ideas) > MAX_ITEMS:
        print(f"and {len(fresh_ideas) - MAX_ITEMS} more ideas after these are specified")
    return True


def spend_gate(wake):
    """The last line (D-128): closed when there is nothing to offer, else the pm's own spend gate."""
    if not wake:
        print(GATE_CLOSED)
        return
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
    try:
        import spend
    except ImportError:
        print(GATE_CLOSED)
        return
    spend.print_gate("pm")


if __name__ == "__main__":
    spend_gate(main())
