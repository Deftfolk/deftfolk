"""Facts for upstream contribution mode, Phase A (D-131): read-only, about public projects Deftfolk does not own.

Three modes:

- `upstream_facts.py` (the weekly `upstream-scout` job): every project in the merged `hq/upstreams.md` whose
  owner-written user story is filled in and whose merged profile recommends `contribute`, at most MAX_PROJECTS;
- `upstream_facts.py --assess`: a read-only preview of the `Upstream: owner/repo` cards waiting in triage, at most
  MAX_ASSESS, each with its project's facts, and the scout's facts when a `Scout: upstream issues` card waits. The
  `upstream-assess` job itself runs upstream_assess.py, which hands each such card to Product with these facts (D-145);
- `upstream_facts.py owner/repo`: one project, for the owner.

For each project it prints the project facts (license, contribution files, outsider merge rate and median time to a
first maintainer review over the last WINDOW_DAYS, open pull requests, last push) and up to MAX_CANDIDATES open issues
ranked by `score`. Issue titles are untrusted and JSON-quoted; issue bodies are read only for paths that raise a risk
flag, and are never printed. No comment text is read. In the weekly job it is the pre-run script, not a Hermes monitor
(D-151: a monitor commits its hash when a run is admitted, so a failed run's facts were never offered again): the job
wakes the model each week that something needs Product (a project's facts, an unreadable read, a missing user story),
and the last line is the spend gate (D-128). Every read is a GitHub GET, a GraphQL read query or `hermes kanban list`:
this script never posts, comments, labels, assigns or claims anything. A failed read prints `unavailable`, never
`none`.

Score (a pure function of one issue's signals, so the ranking is reproducible and explained on every line):
  maintainer signals  accepted +30, help wanted +20, good first issue +15, priority +10, milestone +10,
                      waiting on triage or information -20
  demand              +1 per reaction (at most 20), +1 per comment (at most 10), +5 per issue closed as its duplicate
                      (at most 3), opened more than a year ago -10
  landability         small +10, large -15
  risk                -15 for each of security, ci, workflows, design (labels; workflow paths named in the body)
Issues that cannot land now are not ranked, whatever their score: someone is assigned, an open pull request
references the issue, a label says it is in progress, or a label declines it (won't fix, invalid, duplicate).
Label names are matched by the LABEL patterns below; maintainers set labels, outsiders cannot.
"""
import json
import os
import re
import statistics
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, "..", "common"))
import pm_facts as pf  # noqa: E402
from draft_path import UPSTREAM_PREFIX, upstream_path, upstream_repo  # noqa: E402

WATCHLIST = "hq/upstreams.md"
SCOUT_TITLE = "Scout: upstream issues"
WINDOW_DAYS = 90
MAX_PROJECTS = 5
MAX_ASSESS = 2
MAX_CANDIDATES = 8
PR_PAGES = 3  # at most 300 pull requests sampled per project
MAINTAINER = {"OWNER", "MEMBER", "COLLABORATOR"}  # GitHub hides private org membership: those count as outsiders
LABEL = {"accepted": r"accepted|approved|confirmed",
         "help_wanted": r"help[ -]?wanted|contributions?[ -]welcome|up[ -]for[ -]grabs",
         "good_first": r"good[ -]first|beginner|starter|first[ -]timers?",
         "priority": r"priority|(^|[:/ ])p[0-2]$|critical",
         "needs_triage": r"triage|needs[ -:]?info|untriaged|waiting|stale",
         "in_progress": r"in[ -]progress|pr[ -]opened|claimed|wip",
         "declined": r"wont[ -]?fix|won't[ -]fix|invalid|duplicate|not[ -]planned",
         "small": r"(size|effort)[:/ -]*(xs|s|small)$|trivial",
         "large": r"(size|effort)[:/ -]*(l|xl|large)$|epic",
         "security": r"secur|vuln|cve",
         "ci": r"(^|[:/ ])ci$|github[ _-]actions|pipeline",
         "workflows": r"workflow",
         "design": r"rfc|design|proposal|spike|architecture|breaking"}
RISK_PATHS = re.compile(r"\.github/(workflows|actions)/|CODEOWNERS|MAINTAINERS")
SIGNAL_LABELS = re.compile("|".join(LABEL[k] for k in ("accepted", "help_wanted", "good_first", "priority")), re.I)
FILES = {"contributing": r"contributing(\.md|\.rst|\.txt)?", "agents": r"agents\.md", "dco": r"dco(\.md|\.txt)?|dco\.yml",
         "cla": r"cla(\.md|\.txt)?|cla\.yml", "code_of_conduct": r"code[_-]of[_-]conduct(\.md)?",
         "pr_template": r"pull_request_template(\.md)?"}
RISKS = ("security", "ci", "workflows", "design")

ISSUE_FIELDS = """number title body createdAt comments{totalCount} reactions{totalCount} assignees{totalCount}
 milestone{title} labels(first:30){nodes{name}}
 timelineItems(last:50,itemTypes:[CROSS_REFERENCED_EVENT,CONNECTED_EVENT,MARKED_AS_DUPLICATE_EVENT]){nodes{__typename
  ... on CrossReferencedEvent{source{__typename ... on PullRequest{number state}}}
  ... on ConnectedEvent{subject{__typename ... on PullRequest{number state}}}
  ... on MarkedAsDuplicateEvent{canonical{... on Issue{number}} duplicate{... on Issue{number}}}}}"""
PROJECT_QUERY = ("query($o:String!,$r:String!){repository(owner:$o,name:$r){nameWithOwner isArchived pushedAt "
                 "licenseInfo{spdxId} pullRequests(states:OPEN){totalCount} labels(first:100){nodes{name}} "
                 "root:object(expression:\"HEAD:\"){... on Tree{entries{name}}} "
                 "dotgithub:object(expression:\"HEAD:.github\"){... on Tree{entries{name}}} "
                 "docs:object(expression:\"HEAD:docs\"){... on Tree{entries{name}}} "
                 "recent:issues(first:50,states:OPEN,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{" + ISSUE_FIELDS + "}}}}")
LABELLED_QUERY = ("query($o:String!,$r:String!){repository(owner:$o,name:$r){"
                  "issues(first:100,states:OPEN,labels:%s,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{" + ISSUE_FIELDS + "}}}}")
PR_QUERY = ("query($q:String!,$c:String){search(query:$q,type:ISSUE,first:100,after:$c){pageInfo{hasNextPage endCursor} "
            "nodes{... on PullRequest{number createdAt state merged authorAssociation author{__typename login} "
            "reviews(first:20){nodes{authorAssociation submittedAt author{login}}}}}}}")


def matches(kind, names):
    return any(re.search(LABEL[kind], n, re.I) for n in names)


def signals(issue, now):
    """The scoring inputs for one GraphQL issue node. Only labels, counts, dates and body paths; never title text."""
    names = [n["name"] for n in issue["labels"]["nodes"]]
    open_prs, dupes = set(), set()
    for node in issue["timelineItems"]["nodes"]:
        pr = (node.get("source") or node.get("subject") or {}) if node["__typename"] != "MarkedAsDuplicateEvent" else {}
        if pr.get("__typename") == "PullRequest" and pr.get("state") == "OPEN":
            open_prs.add(pr["number"])
        if node["__typename"] == "MarkedAsDuplicateEvent" and (node.get("canonical") or {}).get("number") == issue["number"]:
            dupes.add((node.get("duplicate") or {}).get("number"))
    created = datetime.strptime(issue["createdAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    risk = {k for k in RISKS if matches(k, names)}
    if RISK_PATHS.search(issue.get("body") or ""):
        risk.add("workflows")
    return {**{k: matches(k, names) for k in ("accepted", "help_wanted", "good_first", "priority", "needs_triage",
                                               "in_progress", "declined")},
            "milestone": bool(issue.get("milestone")), "reactions": issue["reactions"]["totalCount"],
            "comments": issue["comments"]["totalCount"], "duplicates": len(dupes), "old": created < now - timedelta(days=365),
            "assignees": issue["assignees"]["totalCount"], "open_prs": len(open_prs),
            "size": "small" if matches("small", names) else "large" if matches("large", names) else "unknown",
            "risk": sorted(risk)}


def score(s):
    """(points, parts): the documented score of one issue's signals. Pure and deterministic."""
    parts = [(k, v) for k, v in (("accepted", 30), ("help_wanted", 20), ("good_first", 15), ("priority", 10),
                                 ("milestone", 10), ("needs_triage", -20)) if s[k]]
    parts += [(k, n) for k, n in (("reactions", min(s["reactions"], 20)), ("comments", min(s["comments"], 10)),
                                  ("duplicates", 5 * min(s["duplicates"], 3))) if n]
    parts += [("old", -10)] if s["old"] else []
    parts += {"small": [("small", 10)], "large": [("large", -15)]}.get(s["size"], [])
    parts += [(r, -15) for r in s["risk"]]
    return sum(v for _, v in parts), parts


def blocked(s):
    """Why an issue cannot land now, or None."""
    for reason, hit in (("assigned", s["assignees"]), ("open-pr", s["open_prs"]), ("in-progress", s["in_progress"]),
                        ("declined", s["declined"])):
        if hit:
            return reason
    return None


def outsider_stats(prs):
    """Outsider merge rate (merged / resolved) and median hours to a first maintainer review, from PR nodes."""
    out = [p for p in prs if p and p.get("authorAssociation") not in MAINTAINER and (p.get("author") or {}).get("__typename") == "User"]
    merged = sum(1 for p in out if p["merged"])
    closed = sum(1 for p in out if p["state"] == "CLOSED")
    waits = []
    for p in out:
        author = p["author"]["login"]
        times = sorted(r["submittedAt"] for r in p["reviews"]["nodes"] if r.get("submittedAt")
                       and r.get("authorAssociation") in MAINTAINER and (r.get("author") or {}).get("login") != author)
        if times:
            waits.append((iso(times[0]) - iso(p["createdAt"])).total_seconds() / 3600)
    rate = f"{round(100 * merged / (merged + closed))}%" if merged + closed else "n/a"
    median = f"{round(statistics.median(waits))}" if waits else "n/a"
    return {"outsider_prs": len(out), "merged": merged, "closed_unmerged": closed, "merge_rate": rate,
            "reviewed": len(waits), "median_first_review_h": median}


def iso(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def found(trees, kind):
    for folder, entries in trees:
        for e in entries:
            if re.fullmatch(FILES[kind], e["name"], re.I):
                return folder + e["name"]
    return "none"


def project(repo, now):
    """Every line for one project. Raises pf.READ_ERRORS on any failed read."""
    o, r = repo.split("/", 1)
    data = pf.graphql(PROJECT_QUERY, o=o, r=r)["repository"]
    # GitHub follows a renamed or transferred repository for repository() but not for search: count pull requests under
    # its current name, and say it was renamed, so a moved project never looks like it has no outside contributors.
    current = data.get("nameWithOwner") or repo
    trees = [(prefix, (data[key] or {}).get("entries") or []) for key, prefix in (("root", ""), ("dotgithub", ".github/"), ("docs", "docs/"))]
    since = (now - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%d")
    prs, cursor = [], None
    for _ in range(PR_PAGES):
        fields = {"q": f"repo:{current} is:pr created:>={since} sort:created-desc", **({"c": cursor} if cursor else {})}
        page = pf.graphql(PR_QUERY, **fields)["search"]
        prs += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    issues = {i["number"]: i for i in data["recent"]["nodes"]}
    wanted = sorted(n["name"] for n in data["labels"]["nodes"] if SIGNAL_LABELS.search(n["name"]))
    if wanted:
        labelled = pf.graphql(LABELLED_QUERY % json.dumps(wanted), o=o, r=r)["repository"]["issues"]["nodes"]
        issues.update({i["number"]: i for i in labelled})
    stats = outsider_stats(prs)
    renamed = f" renamed_to={current}" if current.lower() != repo.lower() else ""
    lines = [f"project{renamed} license={(data.get('licenseInfo') or {}).get('spdxId') or 'none'} archived={'yes' if data['isArchived'] else 'no'} "
             f"pushed={(data.get('pushedAt') or 'unknown')[:10]} open_prs={data['pullRequests']['totalCount']}",
             "files " + " ".join(f"{k}={found(trees, k)}" for k in FILES),
             f"outsiders window={WINDOW_DAYS}d sampled_prs={len(prs)} " + " ".join(f"{k}={v}" for k, v in stats.items())]
    ranked, held = [], {}
    for issue in issues.values():
        s = signals(issue, now)
        why = blocked(s)
        if why:
            held[why] = held.get(why, 0) + 1
            continue
        points, parts = score(s)
        ranked.append((-points, issue["number"], points, parts, s, issue))
    ranked.sort(key=lambda t: t[:2])
    lines.append(f"candidates read={len(issues)} ranked={len(ranked)} not_landable=" +
                 (",".join(f"{k}:{v}" for k, v in sorted(held.items())) or "0"))
    for _, number, points, parts, s, issue in ranked[:MAX_CANDIDATES]:
        lines.append(f"issue={number} score={points} why={','.join(f'{k}{v:+d}' for k, v in parts) or 'none'} "
                     f"created={issue['createdAt'][:10]} reactions={s['reactions']} comments={s['comments']} "
                     f"size={s['size']} risk={','.join(s['risk']) or 'none'} title={pf.title(issue)}")
    return lines


def report(repo, now, head):
    try:
        lines = project(repo, now)
    except pf.READ_ERRORS as e:
        print(f"{head} unavailable: {e if isinstance(e, RuntimeError) else 'unexpected response (' + type(e).__name__ + ')'}")
        return
    print(head)
    for line in lines:
        print(line)


def watchlist(text):
    """[(repo, fork, story, profile)] from the merged hq/upstreams.md, one `## owner/repo` section each."""
    out = []
    for m in re.finditer(r"^## +(\S+) *$(.*?)(?=^## |\Z)", text or "", re.M | re.S):
        fields = dict((k.lower(), v.strip()) for k, v in re.findall(r"^\s*[-*]\s*(Fork|Profile|Why I use it):\s*(.*)$", m.group(2), re.M | re.I))
        out.append((m.group(1), fields.get("fork", ""), fields.get("why i use it", ""), fields.get("profile", "")))
    return out


def recommendation(profile):
    m = re.search(r"^\**Recommendation:?\**:?\s*\**\s*(contribute|not now|no)\b", profile or "", re.M | re.I)
    return m.group(1).lower() if m else "missing"


def scout(now):
    """Print the weekly facts. Returns whether anything needs Product: a project to scout, an unreadable read or a
    missing user story (the scout-issues skill says each); `SCOUT none` and other skips need nobody."""
    repos = pf.repos()
    if not repos:
        print("SCOUT unavailable: DEFTFOLK_REPOS is not set")
        return True
    hq = repos[0]  # where hq/ lives (D-115)
    try:
        text = pf.merged_file(hq, WATCHLIST)
    except pf.READ_ERRORS as e:
        print(f"SCOUT unavailable: {e if isinstance(e, RuntimeError) else type(e).__name__}")
        return True
    entries = watchlist(text)
    print(f"SCOUT {len(entries)} watched hq={hq}" if entries else f"SCOUT none: no project in a merged {WATCHLIST}")
    needed = False
    for repo, fork, story, profile in entries[:MAX_PROJECTS]:
        name = upstream_repo(repo)
        if not name:
            print(f"skip {json.dumps(repo[:100])}: not owner/repo")
            continue
        if not story or re.fullmatch(r"<.*>", story):
            print(f"skip {name}: the owner has not written why they use it")
            needed = True
            continue
        if profile != upstream_path(name):
            print(f"skip {name}: profile must be {upstream_path(name)}")
            continue
        try:
            verdict = recommendation(pf.merged_file(hq, profile))
        except pf.READ_ERRORS as e:
            print(f"UPSTREAM {name} unavailable: {e if isinstance(e, RuntimeError) else type(e).__name__}")
            needed = True
            continue
        if verdict != "contribute":
            print(f"skip {name}: profile recommendation is {verdict}")
            continue
        report(name, now, f"UPSTREAM {name} fork={json.dumps(fork[:100])} profile={profile} why_i_use_it={json.dumps(' '.join(story.split())[:300])}")
        needed = True
    if len(entries) > MAX_PROJECTS:
        print(f"and {len(entries) - MAX_PROJECTS} more projects; trim {WATCHLIST}")
    return needed


def assess(now):
    """Upstream cards waiting in triage for Product. The board is read, never changed."""
    try:
        cards = pf.read(["hermes", "kanban", "list", "--json"], "board read failed")
        if not isinstance(cards, list):
            raise ValueError
    except pf.READ_ERRORS as e:
        print(f"ASSESS unavailable: {e if isinstance(e, RuntimeError) else 'board read failed'}")
        return
    mine = [c for c in cards if isinstance(c, dict) and c.get("assignee") == "pm" and c.get("status") == "triage"]
    waiting = sorted((str(c.get("id")), c.get("title")) for c in mine if str(c.get("title", "")).startswith(UPSTREAM_PREFIX))
    asked = sorted(str(c.get("id")) for c in mine if c.get("title") == SCOUT_TITLE)
    if asked:  # the owner asked for a shortlist now instead of waiting for Monday: one card per run
        print(f"SCOUT card={asked[0]}")
        scout(now)
    print(f"ASSESS {len(waiting)} waiting" if waiting else "ASSESS none")
    for card, title in waiting[:MAX_ASSESS]:
        name = upstream_repo(title[len(UPSTREAM_PREFIX):])
        if not name:
            print(f"card={card} invalid: the title is not `Upstream: owner/repo`")
            continue
        report(name, now, f"UPSTREAM {name} card={card} profile={upstream_path(name)}")


def main(argv=None, now=None):
    """Returns, for the weekly job (no arguments), whether to wake the model; None for the other modes."""
    argv = sys.argv[1:] if argv is None else argv
    now = now or datetime.now(timezone.utc)
    if argv == ["--assess"]:
        assess(now)
    elif argv and upstream_repo(argv[0]):
        report(upstream_repo(argv[0]), now, f"UPSTREAM {upstream_repo(argv[0])}")
    else:
        return scout(now)
    return None


def spend_gate(wake):
    """The weekly job's last line (D-128): closed when nothing needs Product, else the pm's own spend gate."""
    if wake is None:
        return  # run by hand for one project or the assess preview: no job to gate
    if not wake:
        print('{"wakeAgent": false}')
        return
    try:
        import spend
    except ImportError:
        print('{"wakeAgent": false}')
        return
    spend.print_gate("pm")


if __name__ == "__main__":
    spend_gate(main())
