"""GitHub facts for the delivery workflow (D-100, D-124).

Read-only. The Temporal delivery workflow (`crew/process`) calls `issue_facts` and `approval` from its activities, and
the brief and the activity feed reuse the reads. Every read fails loudly: an outage raises RuntimeError and is never
reported as "no items" or "approved" (D-122). Untrusted titles leave this module only JSON-quoted.

Environment: GH_TOKEN, or the read-only token in the profile's .env under HERMES_HOME (D-87).
"""
import json
import os
import re
import subprocess
import time

ENGINEER = "deftfolk-engineer[bot]"
REVIEWER = "deftfolk-reviewer[bot]"
WORKFLOW = "engineer.lock.yml"
REVIEW_WORKFLOW = "reviewer.lock.yml"
RUN_WINDOW_DAYS = 60  # runs older than this are not read
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
RUN_NAME = re.compile(r"^Engineer #(\d+) (implement|fix|supersede) ?(\d*)$")
PASS_LINE = "Verdict: all criteria met"  # the reviewer's explicit pass; a COMMENT without it is not a pass
CLOSES = re.compile(r"(?i)\b(?:closes|fixes|resolves) #(\d+)\b")
BLOCKED_BY = re.compile(r"(?im)^\W*(?:depends on|blocked by):? #(\d+)\b")  # a dependency can only make work wait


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


def runs_by_issue(repo):
    out = {}
    for run in gh_pages(f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?per_page=100&created=>={since(RUN_WINDOW_DAYS)}",
                        "workflow_runs"):
        m = RUN_NAME.fullmatch(run.get("display_title") or run.get("name") or "")
        if m:
            out.setdefault(int(m[1]), []).append({"id": run.get("id"), "mode": m[2], "pr": int(m[3]) if m[3] else None, "status": run["status"],
                                                  "conclusion": run.get("conclusion"), "created": run["created_at"],
                                                  "url": run["html_url"]})
    return out


def review_runs(repo):
    """Reviewer runs, keyed by pull request number where known (dispatch runs) and by head sha (PR-event runs)."""
    out = []
    for run in gh_pages(f"repos/{repo}/actions/workflows/{REVIEW_WORKFLOW}/runs?per_page=100&created=>={since(RUN_WINDOW_DAYS)}",
                        "workflow_runs"):
        m = re.fullmatch(r"Reviewer #(\d+)", run.get("display_title") or "")
        out.append({"id": run.get("id"), "pr": int(m[1]) if m else None, "sha": run.get("head_sha", ""), "event": run.get("event"),
                    "status": run["status"], "conclusion": run.get("conclusion"), "created": run["created_at"],
                    "url": run["html_url"]})
    return out


# Comment authors and times only, never comment text (D-122).
APPROVAL_QUERY = """query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issue(number:$n){
 timelineItems(last:100,itemTypes:[LABELED_EVENT,RENAMED_TITLE_EVENT,ISSUE_COMMENT]){nodes{__typename
  ... on LabeledEvent{createdAt actor{login} label{name}} ... on RenamedTitleEvent{createdAt actor{login}}
  ... on IssueComment{createdAt author{login}}}}
 userContentEdits(last:50){nodes{editedAt editor{login}}}}}}"""
# Who may comment on an approved issue without voiding the approval (audit 2): the owner and the two Apps whose
# comments are part of the work. Anyone else's text, the PM's included, could steer the Engineer.
COMMENTERS = {"deftfolk-engineer", "deftfolk-reviewer"}


def gh_graphql(query, **fields):
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for k, v in fields.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    body = read(args, "GitHub GraphQL read failed")
    if not isinstance(body, dict) or body.get("errors") or not body.get("data"):
        raise RuntimeError("GitHub GraphQL read failed: the response carried errors or no data")
    return body["data"]


def timeline(repo, number):
    o, r = repo.split("/", 1)
    issue = (gh_graphql(APPROVAL_QUERY, o=o, r=r, n=int(number)).get("repository") or {}).get("issue")
    if not issue:  # an unreadable issue is an outage, never "no approval needed"
        raise RuntimeError(f"GitHub GraphQL read failed: issue {repo}#{number} not returned")
    return issue


def labelled_at(events, name):
    """When the newest `name` label was added, and by whom: ("", None) if never."""
    labels = sorted((e for e in events if e["__typename"] == "LabeledEvent" and (e.get("label") or {}).get("name") == name),
                    key=lambda e: e["createdAt"])
    return (labels[-1]["createdAt"], (labels[-1].get("actor") or {}).get("login")) if labels else ("", None)


def approval(repo, number, owner, issue=None):
    """Who approved, and whether anyone else changed the issue since (S8 audit A1, A3).

    Reads the newest timeline events, so long issues cannot hide a later label. The approval covers the text the
    owner saw: a title or body edit by anyone but the owner at or after the label (the same second counts, audit 1),
    or a comment by anyone but the owner, the Engineer or the Reviewer (audit 2), voids it until the owner labels
    again. Returns (approver_login, changed_by_or_None, approved_at). Attempts count only from approved_at, so the
    owner retries stuck work by removing and re-adding agent:ready (J7, D-120)."""
    issue = issue or timeline(repo, number)
    events = issue["timelineItems"]["nodes"]
    since, who = labelled_at(events, "agent:ready")
    if not since:
        return None, None, ""
    changes = [(e["createdAt"], (e.get("actor") or {}).get("login")) for e in events if e["__typename"] == "RenamedTitleEvent"]
    changes += [(e["editedAt"], (e.get("editor") or {}).get("login")) for e in issue["userContentEdits"]["nodes"]]
    changes += [(e["createdAt"], (e.get("author") or {}).get("login")) for e in events if e["__typename"] == "IssueComment"
                and ((e.get("author") or {}).get("login") or "").removesuffix("[bot]") not in COMMENTERS]
    later = sorted(login or "unknown" for at, login in changes if at >= since and login != owner)
    return who, (later[-1] if later else None), since


def verdict(body):
    """The review's last `Verdict:` line (D-101). Quoting the pass line mid-sentence, or ending with another verdict,
    is not a pass; a footer gh-aw appends after the verdict does not hide it."""
    lines = [line.strip().strip("*_`> ").strip() for line in (body or "").splitlines()]
    verdicts = [line for line in lines if line.startswith("Verdict:")]
    return verdicts[-1] if verdicts else ""


NOT_VERIFIED = "Verdict: not verified"
NO_SPEC = re.compile(r"(?i)\bno approved spec\b")
STATED = re.compile(r"(?:NO REVIEW PACKAGE|NO APPROVED SPEC)\s*:\s*(.+)$")


def review_outcome(state, body):
    """D-137: what one Reviewer review says about its head, from its state and its last `Verdict:` line (D-101).
    Returns (outcome, stated): `passed`, `changes-requested`, `no-spec` (the spec could not be confirmed: `NO APPROVED
    SPEC`, usually an edit after approval or a missing label), or `insufficient-evidence` (`Verdict: not verified`,
    the review package missing, or no verdict at all). `stated` is the review's own short reason, still untrusted
    text: the owner post quotes and truncates it (D-122)."""
    if state == "CHANGES_REQUESTED":
        return "changes-requested", ""
    line = verdict(body)
    if state == "COMMENTED" and line == PASS_LINE:
        return "passed", ""
    lines = [x.strip().strip("*_`> ").strip() for x in (body or "").splitlines()]
    named = next((m.group(1) for m in map(STATED.search, lines) if m), "")
    detail = line[len(NOT_VERIFIED):].strip(" .:()") if line.startswith(NOT_VERIFIED) else ""
    first = next((x for x in lines if x and not x.startswith("Verdict:")), "")
    stated = " ".join((named or detail or first or line or "no verdict line").split())[:160]
    if NO_SPEC.search(body or ""):
        return "no-spec", stated
    return "insufficient-evidence", stated


# D-148: the engineering evidence contract. The Engineer's pull request body carries one table row per numbered
# acceptance criterion of the approved spec; this check reads the spec's numbers and the table's rows, with no model,
# and a missing or unknown row makes the review `insufficient-evidence` with a stated reason. The pull request body is
# untrusted: parsing is strict and bounded, only the rendered (visible) text counts, and the reason is built from fixed
# phrases and integers only, never from the body. A complete table only lets the Reviewer's verdict through; whether a
# criterion is met stays the Reviewer's call (D-101).
EVIDENCE_HEADING = "## Acceptance criteria evidence"
EVIDENCE_HEADER = ("criterion", "evidence", "result")
EVIDENCE_RESULTS = ("pass", "fail", "not run")
MAX_EVIDENCE_TEXT = 65536  # GitHub's own limit for an issue or pull request body
MAX_EVIDENCE_ROWS = 50
MAX_EVIDENCE_CELL = 400
MAX_CRITERION = 99
SPEC_CRITERIA = re.compile(r"(?i)^ {0,3}(?:#{1,6}[ \t]+)?(?:\*\*|__)?acceptance criteria(?:\*\*|__)?[ \t]*:?[ \t]*(?:\*\*|__)?[ \t]*$")
SPEC_ITEM = re.compile(r"^ {0,3}(\d{1,3})[.)][ \t]+\S")
SECTION_END = re.compile(r"^ {0,3}(?:#{1,6}(?:[ \t]|$)|\*\*|__)")  # the next heading or bold label (**Out of scope**)
EVIDENCE_TITLE = re.compile(r"(?i)^ {0,3}#{2,3}[ \t]+acceptance criteria evidence[ \t]*#*[ \t]*$")
TABLE_ROW = re.compile(r"^ {0,3}\|.*\|[ \t]*$")
SEPARATOR = re.compile(r"^:?-{3,}:?$")
CRITERION_CELL = re.compile(r"^#?(\d{1,3})$")
TEST_REF = re.compile(r"^[\w./@+-]{1,200}::[\w .\[\]():/=+#-]{1,200}$")  # file::test name
UNTESTABLE = re.compile(r"(?i)^not testable:[ \t]*(\S.{9,})$")  # a stated reason of at least ten characters


def visible_lines(text):
    """The lines GitHub renders as text: HTML comments (even unterminated) and fenced code blocks are dropped, so a
    table hidden from the owner, or shown only as code, cannot count as evidence."""
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text.replace("\r\n", "\n").replace("\r", "\n"), flags=re.S)
    out, fence = [], None
    for line in text.split("\n"):
        m = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip(" `~"):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        out.append(line)
    return out


def spec_criteria(spec):
    """The numbers of the spec's acceptance criteria: the top-level numbered items under its `Acceptance criteria`
    heading or bold label, up to the next heading or bold label. Empty when the spec has none (D-148 then does not
    apply and the Reviewer alone decides)."""
    lines = visible_lines((spec or "")[:MAX_EVIDENCE_TEXT])
    start = next((i for i, line in enumerate(lines) if SPEC_CRITERIA.match(line)), None)
    if start is None:
        return []
    numbers = []
    for line in lines[start + 1:]:
        item = SPEC_ITEM.match(line)
        if item:
            if 0 < int(item.group(1)) <= MAX_CRITERION and int(item.group(1)) not in numbers:
                numbers.append(int(item.group(1)))
        elif SECTION_END.match(line):
            break
    return numbers


def cells(line):
    """A table row's cells, or None when the row is malformed: an escaped pipe, or anything but three cells."""
    inner = line.strip()[1:-1]
    if "\\|" in inner:
        return None
    parts = [c.strip() for c in inner.split("|")]
    return parts if len(parts) == 3 and all(len(c) <= MAX_EVIDENCE_CELL for c in parts) else None


def plain(cell):
    """A cell without the emphasis or code marks a writer may wrap around a whole value."""
    return cell.strip().strip("*_`").strip()


def evidence_check(spec, body):
    """D-148: does the pull request body carry one evidence row for each numbered criterion of the approved spec?
    Returns (status, reason): `ok`, `n/a` (the spec has no numbered criteria) or `insufficient` with a reason made of
    fixed text and criterion numbers only, at most 160 characters."""
    wanted = spec_criteria(spec)
    if not wanted:
        return "n/a", "the approved spec has no numbered acceptance criteria"
    if len(body or "") > MAX_EVIDENCE_TEXT:
        return "insufficient", f"the pull request body is longer than {MAX_EVIDENCE_TEXT} characters"
    lines = visible_lines(body or "")
    titles = [i for i, line in enumerate(lines) if EVIDENCE_TITLE.match(line)]
    if not titles:
        return "insufficient", "the pull request has no acceptance criteria evidence table"
    if len(titles) > 1:
        return "insufficient", "the pull request has more than one evidence table"
    rows = lines[titles[0] + 1:]
    while rows and not rows[0].strip():
        rows = rows[1:]
    table = []
    for line in rows:
        if not TABLE_ROW.match(line):
            break  # a blank line or any other text ends the table; rows after it are not part of it
        table.append(line)
    header = cells(table[0]) if table else None
    if not header or tuple(plain(c).lower() for c in header) != EVIDENCE_HEADER or len(table) < 2 \
            or not all(SEPARATOR.match(c.replace(" ", "")) for c in (cells(table[1]) or ["x"])):
        return "insufficient", "the evidence table must start with | Criterion | Evidence | Result | and a separator row"
    if len(table) - 2 > MAX_EVIDENCE_ROWS:
        return "insufficient", f"the evidence table has more than {MAX_EVIDENCE_ROWS} rows"
    seen, problems, malformed = {}, [], []
    for index, line in enumerate(table[2:], 1):
        row = cells(line)
        number = CRITERION_CELL.match(plain(row[0])) if row else None
        if not number:
            malformed.append(index)
            continue
        n = int(number.group(1))
        if n in seen:
            problems.append(f"criterion {n} has more than one evidence row")
            continue
        evidence, result = plain(row[1]), plain(row[2]).lower()
        refs = [plain(r) for r in evidence.split(",")]
        seen[n] = (bool(UNTESTABLE.match(evidence)) or all(TEST_REF.match(r) for r in refs), result in EVIDENCE_RESULTS)
    missing = [n for n in wanted if n not in seen]
    unknown = sorted(n for n in seen if n not in wanted)
    if missing:
        problems.insert(0, f"criterion {missing[0]} has no evidence row" if len(missing) == 1 else
                        "criteria " + ", ".join(map(str, missing)) + " have no evidence row")
    if unknown:
        problems.append("the evidence table names criterion " + ", ".join(map(str, unknown)) + ", which the spec does not have")
    problems += [f"criterion {n} names no test and gives no reason it cannot be tested"
                 for n in wanted if n in seen and not seen[n][0]]
    problems += [f"criterion {n} has no result (pass, fail or not run)" for n in wanted if n in seen and not seen[n][1]]
    if malformed:
        problems.append("evidence table row " + ", ".join(map(str, malformed[:5])) + " is malformed")
    if problems:
        return "insufficient", "; ".join(problems)[:160]
    return "ok", ""


def pr_facts(repo, pr, spec=""):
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
    # D-137: the outcome of the newest review on this head ("none" when this head has none), its stated reason, and
    # every review of this head with its time, so the rules count only those since the owner's latest approval.
    on_head = [r for r in reviews if r["commit_id"] == head]
    outcome, stated = review_outcome(latest["state"], latest.get("body")) if latest and latest in on_head else ("none", "")
    verdicts = [{"outcome": review_outcome(r["state"], r.get("body"))[0], "at": r["submitted_at"]} for r in on_head]
    # D-148: the evidence contract, checked without a model. It can only hold a review back, never pass one: a pass or
    # a not-verified review of this head becomes insufficient evidence with the check's own reason; changes requested
    # and no approved spec stand (the Engineer's fix, or the owner's approval, comes first). The check's judgement is
    # one more verdict on the head, so the D-137 rules tell the owner at once instead of re-running the Reviewer on
    # a pull request body that a retry cannot change.
    evidence, missing = evidence_check(spec, full.get("body") or "")
    if evidence == "insufficient" and outcome in ("passed", "insufficient-evidence"):
        outcome, stated = "insufficient-evidence", missing
        review = "unverified" if review == "passed" else review
        verdicts = [{**v, "outcome": "insufficient-evidence"} if v["outcome"] == "passed" else v for v in verdicts]
        verdicts.append({"outcome": "insufficient-evidence", "at": latest["submitted_at"], "by": "evidence-check"})
    return {"number": pr["number"], "url": pr["html_url"], "head": head[:7], "head_date": head_date,
            "conflict": full.get("mergeable_state") == "dirty", "test": test, "review": review,
            "outcome": outcome, "stated": stated, "verdicts": verdicts,
            "evidence": evidence, "evidence_reason": missing,
            "review_date": latest["submitted_at"] if latest else "", "merged": bool(full.get("merged_at")),
            "state": full["state"]}


TOKEN = ""


def agent_prs(repo, number):
    """The Engineer's `[agent]` pull requests whose body closes this issue (audit 3): every open one, plus the newest
    closed ones for merges. A pull request that does not say `Closes #N` is never a fix or supersede target."""
    pulls = gh_pages(f"repos/{repo}/pulls?state=open&per_page=100") + \
        gh_list(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100")
    return [p for p in pulls if p["user"]["login"] == ENGINEER and p["title"].startswith("[agent] ")
            and any(int(m) == int(number) for m in CLOSES.findall(p.get("body") or ""))]


def issue_facts(repo, number, owner):
    """Everything the delivery workflow decides from, for one issue, read fresh. No decisions here."""
    issue = gh(f"repos/{repo}/issues/{number}")
    events = timeline(repo, number)
    who, changed_by, approved_at = approval(repo, number, owner, events)
    needs_owner_at, _ = labelled_at(events["timelineItems"]["nodes"], "needs:owner")
    prs = agent_prs(repo, number)
    open_prs = [p for p in prs if p["state"] == "open"]
    # The spec is the issue body as it stands: approval() above voids the approval when anyone but the owner edited it
    # after agent:ready, so here it is the text the owner approved (D-118).
    pr = pr_facts(repo, open_prs[0], issue.get("body") or "") if open_prs else None
    reviews = []
    if pr:  # reviewer runs for this pull request's head: dispatched ones by name, PR-event ones by commit
        reviews = [r for r in review_runs(repo) if (r["pr"] == pr["number"] and r["created"] >= pr["head_date"])
                   or (r["event"] == "pull_request" and r["sha"].startswith(pr["head"]))]
    return {"repo": repo, "issue": int(number), "title": quoted(issue.get("title")), "url": issue["html_url"],
            "open": issue["state"] == "open", "labels": sorted(l["name"] for l in issue.get("labels", [])),
            "approver": who, "changed_by": changed_by, "approved_at": approved_at, "needs_owner_at": needs_owner_at,
            "default_branch": gh(f"repos/{repo}")["default_branch"],
            "merged": next((p["html_url"] for p in prs if p.get("merged_at")), None),
            "pr": pr, "extra_open": [p["html_url"] for p in open_prs[1:]],
            "runs": runs_by_issue(repo).get(int(number), []), "reviews": reviews,
            "blockers": [int(b) for b in sorted(set(BLOCKED_BY.findall(issue.get("body") or "")), key=int)[:5]
                         if int(b) != int(number) and gh(f"repos/{repo}/issues/{b}")["state"] == "open"]}


def labelled(repo, label):
    """Open issues (not pull requests) carrying `label`, every page."""
    return [i for i in gh_pages(f"repos/{repo}/issues?labels={label}&state=open&per_page=100") if "pull_request" not in i]
