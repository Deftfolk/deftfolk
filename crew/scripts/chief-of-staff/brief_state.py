"""Facts for the Chief of staff's daily needs-you brief (S4, F6, D-104, D-142).

Prints what the crew finished in the last 24 hours across the connected repositories, every delivery in progress with
its situation, read from the Temporal delivery workflows (D-124), the upstream contributions the office watches and
which wait on the owner (D-132), then what awaits the owner's decision on GitHub, the crew's other pull requests
waiting for the owner's merge (drafts, write-ups, releases), the HQ issue to comment on, and spend per persona against
the owner's caps (D-128, F14). Read-only, no model. A section that cannot be read says so and prints
`tell-owner state-unavailable`, never "none". As the brief job's pre-run script it ends with the spend gate: a held
Chief of staff writes no brief (the script-only spend job still tells the owner).
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "common"))
import delivery_state as ds  # noqa: E402
import process_status  # noqa: E402

try:
    import spend  # noqa: E402  (crew/scripts/common, mounted beside this folder)
except ImportError:  # the shared meter is missing: spend is unavailable, and the gate holds
    spend = None

HQ_TITLE = "Deftfolk HQ"
DONE_WINDOW = 86400  # seconds: "since yesterday" is the last 24 hours, whatever the job's schedule
MAX_LINKS = 10  # per repository and kind; the counts stay exact
DRAFT_BRANCH = re.compile(r"draft/([a-z][a-z-]{0,30})/\d+")  # propose-draft's `draft/<persona>/<run id>` head branch


def apps_file():
    """crew/apps.json: beside the profile in the pod (mounted read-only), two levels up in the crew pack."""
    for path in (os.path.join(HERE, "..", "apps.json"),
                 os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "apps.json")):
        if os.path.isfile(path):
            return path
    raise RuntimeError("crew/apps.json is not mounted")


def crew_bots():
    """The crew's GitHub App bot logins, one per persona App in crew/apps.json (D-32)."""
    try:
        with open(apps_file(), encoding="utf-8") as f:
            apps = json.load(f)
    except OSError as e:
        raise RuntimeError(f"crew/apps.json unreadable: {e.strerror or e}") from None
    bots = {f"deftfolk-{name}[bot]" for name in apps if not name.startswith("_")}
    if not bots:
        raise RuntimeError("crew/apps.json names no App")
    return bots


def links(urls):
    return " ".join(urls[:MAX_LINKS]) + (f" (+{len(urls) - MAX_LINKS} more)" if len(urls) > MAX_LINKS else "")


def done(repos, bots, now=None):
    """Crew pull requests merged and issues closed as completed in the last 24 hours, per repository: a summary line
    with the counts, then one line of links for each repository that has any. Titles are not printed."""
    start = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((now or time.time()) - DONE_WINDOW))
    rows, merged_n, closed_n = [], 0, 0
    for repo in repos:
        merged, closed = [], []
        for item in ds.gh_pages(f"repos/{repo}/issues?state=closed&since={start}&per_page=100"):  # updated since, every page
            if (item.get("closed_at") or "") < start:
                continue
            if "pull_request" in item:
                if (item["pull_request"].get("merged_at") or "") >= start and (item.get("user") or {}).get("login") in bots:
                    merged.append(item["html_url"])
            elif item.get("state_reason") == "completed":
                closed.append(item["html_url"])
        if merged or closed:
            rows.append(f"  {repo} merged={len(merged)} closed={len(closed)} {links(merged + closed)}")
        merged_n, closed_n = merged_n + len(merged), closed_n + len(closed)
    return [f"DONE SINCE {start} merged={merged_n} closed={closed_n} repos={len(rows)}"] + rows


def drafts(repos, bots):
    """Open pull requests by the crew's Apps other than the Engineer (whose pull requests DELIVERY covers): outbox
    drafts (research briefs, write-ups, marketing, upstream profiles, designs) and release drafts the owner merges."""
    out = []
    for repo in repos:
        for pr in ds.gh_pages(f"repos/{repo}/pulls?state=open&per_page=100"):
            author = (pr.get("user") or {}).get("login")
            if author not in bots or author == ds.ENGINEER:
                continue
            m = DRAFT_BRANCH.fullmatch((pr.get("head") or {}).get("ref") or "")
            persona = f" persona={m[1]}" if m else ""
            out.append(f"  review {pr['html_url']} {ds.quoted(pr.get('title'))} (by {author}{persona}, "
                       f"opened {(pr.get('created_at') or '')[:10]})")
    return out


def upstream():
    """D-132: each watched upstream contribution, and the review round that waits on the owner's push, if any."""
    out = []
    for ref, url, situation, waiting in process_status.contributions():
        state = f"waits-on-owner round={waiting}" if waiting else "with-maintainers"
        out.append(f"  {state} {ref} {url} situation={ds.quoted(situation, 120)}")
    return out


def unreadable(e):
    print(f"  cannot read: {e if isinstance(e, RuntimeError) else 'unexpected response (' + type(e).__name__ + ')'}")
    print("tell-owner state-unavailable")


def awaiting(repo):
    out = []
    for issue in ds.gh_pages(f"repos/{repo}/issues?state=open&per_page=100"):  # page two must not look like "none"
        if "pull_request" in issue:
            continue
        labels = {l["name"] for l in issue.get("labels", [])}
        if "needs:owner" in labels:
            out.append(f"  decide {issue['html_url']} {ds.quoted(issue['title'])} (needs:owner)")
        elif "triage:done" in labels and "agent:ready" not in labels:
            out.append(f"  approve {issue['html_url']} {ds.quoted(issue['title'])} (specified by the PM; add agent:ready to start)")
    return out


def hq_issue(repo):
    for issue in ds.gh_pages(f"repos/{repo}/issues?state=open&per_page=100&creator={os.environ.get('DEFTFOLK_OWNER', '')}"):
        if issue["title"] == HQ_TITLE and "pull_request" not in issue:
            return f"{repo}#{issue['number']}"
    return "none"


def spend_lines(now=None):
    if spend is None:
        return ["SPEND unavailable: the spend meter is not mounted; every persona is held until it is"]
    return spend.section(now)


def main(now=None):
    ds.TOKEN = ds.profile_token()
    repos = os.environ.get("DEFTFOLK_REPOS", "").split()
    bots = None
    if repos:
        try:
            bots = crew_bots()
            print("\n".join(done(repos, bots, now)))
        except ds.READ_ERRORS as e:
            print("DONE SINCE unavailable")
            unreadable(e)
    print("DELIVERY")
    try:
        lines = [f"  {issue}: {situation}" for issue, situation in process_status.deliveries()]
        print("\n".join(lines) if lines else "  none in progress")
    except RuntimeError as e:
        print(f"  {e}\ntell-owner state-unavailable")
    print("UPSTREAM")
    try:
        lines = upstream()
        print("\n".join(lines) if lines else "  no contributions open")
    except ds.READ_ERRORS as e:
        unreadable(e)
    if not repos:
        print("\n".join(spend_lines()))
        return
    print("AWAITING OWNER")
    try:
        lines = [line for repo in repos for line in awaiting(repo)]
        print("\n".join(lines) if lines else "  none")
        print(f"HQ {hq_issue(repos[0])}")
    except ds.READ_ERRORS as e:
        unreadable(e)
    print("DRAFTS WAITING")
    try:
        if bots is None:
            raise RuntimeError("the crew's Apps are unknown (crew/apps.json)")
        lines = drafts(repos, bots)
        print("\n".join(lines) if lines else "  none")
    except ds.READ_ERRORS as e:
        unreadable(e)
    print("\n".join(spend_lines()))


def gate():
    """The last line for Hermes: {"wakeAgent": false} when the Chief of staff may not spend (D-128)."""
    if spend is None:
        print('{"wakeAgent": false}')
    else:
        spend.print_gate("chief-of-staff", quiet_when_allowed=True)


if __name__ == "__main__":
    main()
    gate()
