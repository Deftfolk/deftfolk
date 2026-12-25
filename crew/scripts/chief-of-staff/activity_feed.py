"""The #activity feed (V2, D-114; #crew until D-159): what the crew started, opened, merged and released.

Runs as a script-only scheduled job (no model): its output is posted to #activity as is (never to #team, D-159), and empty output posts nothing.
It remembers what it already announced in the profile's own home, and on its first run records the current state
silently so a new install does not flood the channel. Read-only towards GitHub.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import delivery_state as ds  # noqa: E402

MAX_LINES = 15
AUTHORS = {"[agent] ": ds.ENGINEER, "[release] ": "deftfolk-release-growth[bot]"}  # a title prefix alone proves nothing
MARKDOWN = re.compile(r'([\\"`*_{}\[\]()<>#+!|~])')


def shown(text, n=70):
    """Untrusted text posted verbatim to Mattermost with no model in between (D-122): one line, quoted, truncated,
    Markdown escaped, and @-mentions broken with a zero-width space so a title cannot ping @channel or @all."""
    text = " ".join((text or "").split())[:n]
    return '"' + MARKDOWN.sub(r"\\\1", text).replace("@", "@\u200b") + '"'


def events(repo):
    """Stable (key, line) pairs for everything worth a line in the feed."""
    out = []
    for run in ds.gh_pages(f"repos/{repo}/actions/workflows/{ds.WORKFLOW}/runs?per_page=100&created=>={ds.since(7)}",
                           "workflow_runs"):
        title = shown(run.get("display_title") or run.get("name") or "Engineer run")
        out.append((f"run-start-{run['id']}", f"Started: {title} ({repo}) {run['html_url']}"))
        if run.get("status") == "completed" and run.get("conclusion") not in ("success", "skipped", None):
            out.append((f"run-end-{run['id']}", f"Run ended ({shown(run['conclusion'], 20)}): {title} {run['html_url']}"))
    for pr in ds.gh_list(f"repos/{repo}/pulls?state=all&sort=updated&direction=desc&per_page=50"):
        prefix = next((p for p in AUTHORS if pr["title"].startswith(p)), None)
        if not prefix or (pr.get("user") or {}).get("login") != AUTHORS[prefix]:
            continue  # anyone can open a pull request titled "[agent] …"; only the crew's own are news
        out.append((f"pr-open-{pr['number']}", f"Opened: {shown(pr['title'])} {pr['html_url']}"))
        if pr.get("merged_at"):
            out.append((f"pr-merged-{pr['number']}", f"Shipped: {shown(pr['title'])} merged {pr['html_url']}"))
    for rel in ds.gh_list(f"repos/{repo}/releases?per_page=10"):
        state = "draft ready" if rel.get("draft") else "published"
        out.append((f"release-{rel['id']}-{state}", f"Release {shown(rel['tag_name'], 40)} {state} {rel['html_url']}"))
    return out


def main():
    ds.TOKEN = ds.profile_token()
    repos = os.environ.get("DEFTFOLK_REPOS", "").split()
    if not repos:
        return  # nothing connected yet: an empty seen-set as baseline would make the first connected repo's history "new"
    path = os.path.join(os.environ.get("HERMES_HOME") or "/tmp", "activity_seen.json")
    try:
        seen = set(json.load(open(path, encoding="utf-8")))
        first = False
    except (OSError, ValueError):
        seen, first = set(), True
    try:
        current = [e for repo in repos for e in events(repo)]
    except ds.READ_ERRORS:
        return  # the delivery job reports outages; the feed stays quiet and records nothing
    new = [line for key, line in current if key not in seen]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(seen | {key for key, _ in current}), f)
    if first or not new:
        return
    print("\n".join(new[:MAX_LINES]))
    if len(new) > MAX_LINES:
        print(f"…and {len(new) - MAX_LINES} more")


if __name__ == "__main__":
    main()
