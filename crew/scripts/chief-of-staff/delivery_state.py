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

# D-147: the spec's `## Touches` and `## Depends on` sections. The body is untrusted text (the approved spec for this
# issue; any issue's text for a peer or a dependency), so it is read with fixed patterns, ASCII only, within bounds, and
# only refs and validated paths leave this module. Ordering can only make work wait or say so; it is never authority.
MAX_BODY = 65536  # GitHub's own body limit; nothing past it is read
MAX_SECTION_LINES = 40
MAX_TOUCHES = 30
MAX_DEPENDS = 10
MAX_PATH = 200
MAX_GRAPH = 25  # issues read while following Depends on, to find a cycle through this issue
MAX_PEERS = 20  # other in-flight issues of the repository compared for overlapping paths
MAX_PR_FILES = 300
HEADING = re.compile(r"(?:#{2,3}[ \t]+(?P<h>[A-Za-z][A-Za-z ]{0,30}?)|\*\*(?P<b>[A-Za-z][A-Za-z ]{0,30}?):?\*\*)[ \t]*:?[ \t]*", re.A)
ANY_HEADING = re.compile(r"#{1,6}[ \t]", re.A)
FENCE = re.compile(r"[ \t]{0,3}(?:```|~~~)", re.A)
BULLET = re.compile(r"(?:[-*+]|\d{1,2}[.)])[ \t]+", re.A)
SEGMENT = re.compile(r"[A-Za-z0-9_.@+=-]{1,100}", re.A)
LOCAL_REF = re.compile(r"#([1-9][0-9]{0,6})", re.A)
REPO_REF = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9_.-]{1,100})#([1-9][0-9]{0,6})", re.A)
NONE_WORDS = {"none", "n/a", "nothing", "unknown"}


def spec_path(item):
    """One `## Touches` entry as a repository path, or None. A trailing `/` (or a glob below a directory) is a
    directory and covers everything under it; absolute paths, `..`, `.` segments, a glob at the top level and any
    character outside a plain path are refused."""
    item = item.strip().strip("`").strip()
    if not item or len(item) > MAX_PATH or item.startswith("/") or "\\" in item:
        return None
    item = item[2:] if item.startswith("./") else item
    parts = item.split("/")
    directory = parts[-1] == ""
    parts = parts[:-1] if directory else parts
    glob = next((i for i, p in enumerate(parts) if any(c in p for c in "*?[")), None)
    if glob is not None:  # `tests/test_*.py` covers `tests/`: wider, never narrower, than what it names
        if glob == 0:
            return None
        parts, directory = parts[:glob], True
    if not parts or any(p in ("", ".", "..") or not SEGMENT.fullmatch(p) for p in parts):
        return None
    return "/".join(parts) + ("/" if directory else "")


def spec_ref(item, repo):
    """One `## Depends on` entry as `owner/repo#N`, `none`, or None when it is neither."""
    item = item.strip().strip("`").rstrip(".,;:").strip("`")
    if item.lower() in NONE_WORDS:
        return "none"
    m = LOCAL_REF.fullmatch(item)
    if m and repo:
        return f"{repo}#{int(m[1])}"
    m = REPO_REF.fullmatch(item)
    if m and not m[2].startswith(".") and ".." not in m[2]:
        return f"{m[1]}/{m[2]}#{int(m[3])}"
    return None


def spec_sections(body, repo=""):
    """D-147: the `Touches` and `Depends on` sections of a spec, read strictly. A section starts at a `##` or `###`
    heading, or a line that is only `**Touches**` or `**Depends on**`, outside code fences; it ends at the next
    heading. Only the first section of each name counts, and only its first MAX_SECTION_LINES lines.
    - Touches: list items, each one path: the first backticked span, else the first word when it holds a `/` or a
      `.` or is the whole item; prose lines and sentences are ignored.
    - Depends on: items `#N`, `owner/repo#N` or `none`, one per line or separated by commas, optionally bulleted, each
      optionally followed by words; quoted (`>`) lines are skipped; any other item is counted in `invalid`, never guessed.
    Returns {"touches", "depends", "invalid", "has_touches", "has_depends"}; a spec without the sections gets empty
    lists and False, so it behaves as before."""
    sections, current, fenced = {}, None, False
    for line in (body or "")[:MAX_BODY].splitlines():
        if FENCE.match(line):
            fenced = not fenced
            current = None
            continue
        if fenced:
            continue
        m = HEADING.fullmatch(line.rstrip())
        if m or ANY_HEADING.match(line):
            name = " ".join(((m and (m["h"] or m["b"])) or "").lower().split())
            current = name if name in ("touches", "depends on") and name not in sections else None
            if current:
                sections[current] = []
            continue
        if current and len(sections[current]) < MAX_SECTION_LINES:
            sections[current].append(line)
    touches, depends, invalid = [], [], 0
    for line in sections.get("touches", []):
        b = BULLET.match(line.strip())
        if not b:
            continue
        rest = line.strip()[b.end():]
        tick = re.match(r"`([^`]{1,%d})`" % MAX_PATH, rest)
        words = rest.split()
        first = words[0].rstrip(":,;") if words else ""
        if not tick and len(words) > 1 and not ("/" in first or "." in first):
            continue  # a sentence, not a path: a bare word is a path only when it is the whole item (`Makefile`)
        path = spec_path(tick[1] if tick else first)
        if path and path not in touches and len(touches) < MAX_TOUCHES:
            touches.append(path)
    for line in sections.get("depends on", []):
        line = line.strip()
        if line.startswith(">"):  # quoted text is never an entry
            continue
        b = BULLET.match(line)
        line = line[b.end():] if b else line
        for item in filter(None, (x.strip() for x in line.split(","))):
            ref = spec_ref(item.split()[0], repo)
            if ref is None:
                invalid += 1
            elif ref != "none" and ref not in depends and len(depends) < MAX_DEPENDS:
                depends.append(ref)
    return {"touches": touches, "depends": depends, "invalid": min(invalid, 99),
            "has_touches": "touches" in sections, "has_depends": "depends on" in sections}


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
MAX_EVIDENCE_REFS = 10  # test references in one row, separated by commas
# One short parenthetical note after the references, e.g. "(suite: `python -m unittest ...` -> 42 tests, OK)". The
# note is dropped before the references are checked and is never quoted anywhere; it has no nested parentheses.
EVIDENCE_NOTE = re.compile(r"^(.*?\S)[ \t]+\(([^()]{1,200})\)$")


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


def test_refs(cell):
    """Does an evidence cell name one or more tests? One to MAX_EVIDENCE_REFS `file::test name` references separated
    by commas (each may be in code marks), optionally followed by one short parenthetical note, which is ignored. The
    references alone are tried first, so a test name that itself ends in parentheses still counts."""
    def refs_ok(text):
        refs = [plain(r) for r in text.split(",")]
        return 0 < len(refs) <= MAX_EVIDENCE_REFS and all(TEST_REF.match(r) for r in refs)
    cell = cell.strip()
    if refs_ok(plain(cell)):
        return True
    note = EVIDENCE_NOTE.match(cell)
    return bool(note) and refs_ok(plain(note.group(1)))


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
        seen[n] = (bool(UNTESTABLE.match(evidence)) or test_refs(row[1]), result in EVIDENCE_RESULTS)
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


def is_agent_pr(p):
    return p["user"]["login"] == ENGINEER and p["title"].startswith("[agent] ")


def agent_prs(repo, number, open_pulls=None):
    """The Engineer's `[agent]` pull requests whose body closes this issue (audit 3): every open one, plus the newest
    closed ones for merges. A pull request that does not say `Closes #N` is never a fix or supersede target."""
    pulls = (gh_pages(f"repos/{repo}/pulls?state=open&per_page=100") if open_pulls is None else open_pulls) + \
        gh_list(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100")
    return [p for p in pulls if is_agent_pr(p) and any(int(m) == int(number) for m in CLOSES.findall(p.get("body") or ""))]


def issue_or_missing(repo, number):
    """An issue, or None when GitHub says it does not exist or cannot be seen (404, 410). Any other failure (a 403 rate limit too) is an
    outage and raises (D-122): never "missing", never "closed"."""
    try:
        return gh(f"repos/{repo}/issues/{int(number)}")
    except RuntimeError as e:
        if re.search(r"\(HTTP 4(?:04|10)\)", str(e)):
            return None
        raise


def dependency_graph(repo, number, depends):
    """D-147: the issues this one depends on, and while they are open the issues they depend on in turn, breadth first
    and at most MAX_GRAPH of them, as {"owner/repo#N": {"state": "open"|"closed"|"missing", "depends": [...]}}. The
    rules find a cycle through this issue in it; this only reads. Its own issue is never read again here."""
    me, graph, queue = f"{repo}#{int(number)}", {}, list(depends)
    while queue and len(graph) < MAX_GRAPH:
        ref = queue.pop(0)
        if ref in graph or ref == me:
            continue
        r, _, n = ref.rpartition("#")
        issue = issue_or_missing(r, n)
        if issue is None:
            graph[ref] = {"state": "missing", "depends": []}
            continue
        is_open = issue.get("state") == "open"
        deps = spec_sections(issue.get("body"), r)["depends"] if is_open else []
        graph[ref] = {"state": "open" if is_open else "closed", "depends": deps}
        queue += deps
    return graph


def peers(repo, number, open_pulls, runs):
    """D-147: the other issues of this repository with work in flight, which a spec's Touches are compared with: an
    Engineer run in progress, or an open Engineer `[agent]` pull request that closes it. Each with the paths its spec
    names and, for an open pull request, the files it really changes. At most MAX_PEERS, lowest issue numbers first."""
    flight = {}
    for p in open_pulls:
        if not is_agent_pr(p):
            continue
        closes = {int(m) for m in CLOSES.findall(p.get("body") or "")}
        if int(number) in closes:
            continue  # this issue's own pull request
        for n in closes:
            flight.setdefault(n, {"pr": None, "pr_number": None, "running": False})
            if flight[n]["pr"] is None:
                flight[n].update(pr=p["html_url"], pr_number=p["number"])
    for n, rs in runs.items():
        if int(n) != int(number) and any(r["status"] in ACTIVE for r in rs):
            flight.setdefault(int(n), {"pr": None, "pr_number": None, "running": False})["running"] = True
    out = []
    for n in sorted(flight)[:MAX_PEERS]:
        issue = issue_or_missing(repo, n)
        touches = spec_sections(issue.get("body"), repo)["touches"] if issue else []
        files = []
        if flight[n]["pr_number"]:
            files = [f["filename"] for f in gh_pages(f"repos/{repo}/pulls/{int(flight[n]['pr_number'])}/files?per_page=100")][:MAX_PR_FILES]
        out.append({"issue": n, "pr": flight[n]["pr"], "running": flight[n]["running"],
                    "touches": sorted(set(touches) | {f for f in files if f.isprintable() and len(f) <= MAX_PATH})})
    return out


def issue_facts(repo, number, owner):
    """Everything the delivery workflow decides from, for one issue, read fresh. No decisions here."""
    issue = gh(f"repos/{repo}/issues/{number}")
    events = timeline(repo, number)
    who, changed_by, approved_at = approval(repo, number, owner, events)
    needs_owner_at, _ = labelled_at(events["timelineItems"]["nodes"], "needs:owner")
    open_pulls = gh_pages(f"repos/{repo}/pulls?state=open&per_page=100")
    prs = agent_prs(repo, number, open_pulls)
    open_prs = [p for p in prs if p["state"] == "open"]
    # The spec is the issue body as it stands: approval() above voids the approval when anyone but the owner edited it
    # after agent:ready, so here it is the text the owner approved (D-118).
    pr = pr_facts(repo, open_prs[0], issue.get("body") or "") if open_prs else None
    reviews = []
    if pr:  # reviewer runs for this pull request's head: dispatched ones by name, PR-event ones by commit
        reviews = [r for r in review_runs(repo) if (r["pr"] == pr["number"] and r["created"] >= pr["head_date"])
                   or (r["event"] == "pull_request" and r["sha"].startswith(pr["head"]))]
    runs = runs_by_issue(repo)
    facts = {"repo": repo, "issue": int(number), "title": quoted(issue.get("title")), "url": issue["html_url"],
             "open": issue["state"] == "open", "labels": sorted(l["name"] for l in issue.get("labels", [])),
             "approver": who, "changed_by": changed_by, "approved_at": approved_at, "needs_owner_at": needs_owner_at,
             "default_branch": gh(f"repos/{repo}")["default_branch"],
             "merged": next((p["html_url"] for p in prs if p.get("merged_at")), None),
             "pr": pr, "extra_open": [p["html_url"] for p in open_prs[1:]],
             "runs": runs.get(int(number), []), "reviews": reviews,
             "blockers": [int(b) for b in sorted(set(BLOCKED_BY.findall(issue.get("body") or "")), key=int)[:5]
                          if int(b) != int(number) and gh(f"repos/{repo}/issues/{b}")["state"] == "open"]}
    # D-147: the approved spec's ordering sections (the approval check above voids the facts' authority if anyone but
    # the owner edited the body since). Read only when the spec has them, so other specs read and behave as before.
    spec = spec_sections(issue.get("body"), repo)
    if spec["has_depends"]:
        facts.update(depends=spec["depends"], depends_invalid=spec["invalid"],
                     dep_graph=dependency_graph(repo, number, spec["depends"]))
    if spec["touches"]:
        facts.update(touches=spec["touches"], peers=peers(repo, number, open_pulls, runs))
    return facts


def labelled(repo, label):
    """Open issues (not pull requests) carrying `label`, every page."""
    return [i for i in gh_pages(f"repos/{repo}/issues?labels={label}&state=open&per_page=100") if "pull_request" not in i]
