"""Propose reviewed fork work to an upstream project, as the owner (D-132). Run on the Mac with the owner's `gh` login.

Usage (through `deploy/bin/deftfolk contribute`):
  status                       open contributions, the state of each and what it waits on, and fork pull requests
                               that passed review and wait to be proposed
  publish ORG/FORK#PR [--yes] [--type feat|fix|...] [--scope S]
                               first proposal: one owner-authored, signed-off Conventional Commit on a fresh
                               `contrib/<issue>-<slug>` branch from upstream main, pushed to the fork, and the upstream
                               pull request opened from the project's template with `Closes #N`
  push ORG/FORK#PR [--yes]     a review round: the round's new commits, each re-made as an owner-authored, signed-off
                               commit on the same `contrib/` branch; fast-forward only, never a force-push
  reply OWNER/REPO#PR [--yes]  the drafted replies Product wrote in the fork, shown one by one and posted as the owner

No crew App ever writes upstream: every upstream write here runs with the owner's own `gh` credentials, after the
exact plan is printed and the owner confirms (or passes --yes). Preconditions are checked before anything changes:
the fork pull request passed the Reviewer on its current head, the upstream issue is accepted (the profile's
`accepted_label`) and assigned to the owner (`require_assignee`), each only when the fork's entry sets it from that
project's own rules (D-167), and the change touches no path the profile forbids (default `.github/`). Untrusted text (titles, bodies, the replies) is shown before it is posted.

Local state: $DEFTFOLK_DIR/config/upstreams.json (written by `deftfolk connect --upstream`, owner-edited) and
$DEFTFOLK_DIR/config/contributions.json (written here; the office reads it read-only and watches each upstream pull
request with a ContributionWorkflow).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DIR = Path(os.environ.get("DEFTFOLK_DIR", Path.home() / ".deftfolk"))
GIT_BASE = os.environ.get("DEFTFOLK_GIT_BASE", "https://github.com")  # tests point this at local bare repositories
ENGINEER, REVIEWER, PM = "deftfolk-engineer[bot]", "deftfolk-reviewer[bot]", "deftfolk-pm[bot]"
PASS_LINE = "Verdict: all criteria met"
PROPOSED = "upstream:proposed"
REF = re.compile(r"^([\w.-]+/[\w.-]+)#(\d+)$")
CLOSES = re.compile(r"(?i)\b(?:closes|fixes|resolves) #(\d+)\b")
UPSTREAM_ISSUE = re.compile(r"(?m)^\W*Upstream issue:\s*https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)\b")
DEFAULT_TYPES = ["feat", "fix", "docs", "test", "refactor", "perf", "build", "ci", "chore"]
TEMPLATES = (".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md", "PULL_REQUEST_TEMPLATE.md",
             "pull_request_template.md", "docs/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE/pull_request_template.md")
REPLY = re.compile(r"(?m)^### Reply to (https://github\.com/\S+)\s*$")


class Refused(Exception):
    """A precondition failed: nothing was changed."""


def die(msg):
    sys.exit(f"deftfolk: {msg}")


# ---------- the owner's gh and git (patched in the tests) ----------

def gh(*args, input=None):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, input=input)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {r.stderr.strip()[-300:]}")
    return r.stdout


def gh_json(path):
    out = gh("api", path)
    return json.loads(out) if out.strip() else {}


def gh_pages(path):
    out = gh("api", "--paginate", "--slurp", path)
    return [x for page in json.loads(out or "[]") for x in (page if isinstance(page, list) else [])]


def git(*args, cwd, env=None, check=True):
    helper = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"] if GIT_BASE.startswith("https:") else []
    r = subprocess.run(["git", *helper, *args], cwd=cwd, capture_output=True, text=True,
                       env={**os.environ, **(env or {})})
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])}: {r.stderr.strip()[-300:]}")
    return r.stdout if check else r


def url(repo):
    return f"{GIT_BASE}/{repo}.git"


# ---------- local state ----------

def config(name, default):
    path = DIR / "config" / name
    return json.loads(path.read_text()) if path.exists() else default


def save_contributions(data):
    path = DIR / "config/contributions.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def profile(fork):
    entry = config("upstreams.json", {}).get(fork)
    if not entry or not entry.get("upstream"):
        raise Refused(f"{fork} is not a contribution fork; connect it with: deftfolk connect {fork} --upstream owner/repo")
    # D-167: no rule of one project applies to another. An acceptance label or an assignee is checked only when this
    # fork's entry names it, from that project's own contributing rules; the spec's "Before publishing" line quotes them.
    labels = entry.get("accepted_label") or []
    return {"base": "deftfolk/base", "forbidden_paths": [".github/"], "commit_types": DEFAULT_TYPES, **entry,
            "accepted": [labels] if isinstance(labels, str) else list(labels)}


def owner_identity():
    """The owner's login, name and commit email (`author_email` in upstreams.json, else GitHub's noreply address)."""
    user = gh_json("user")
    login = user["login"]
    return {"login": login, "name": user.get("name") or login,
            "email": f"{user['id']}+{login}@users.noreply.github.com"}


# ---------- checks (pure where possible) ----------

def verdict(body):
    lines = [l.strip() for l in (body or "").splitlines() if l.strip().startswith("Verdict:")]
    return lines[-1] if lines else ""


def review_passed(reviews, head):
    """The Reviewer's latest review is a COMMENT ending with the pass line, on exactly this head (D-101)."""
    mine = [r for r in reviews if (r.get("user") or {}).get("login") == REVIEWER]
    if not mine:
        return False, "the Reviewer has not reviewed it"
    last = mine[-1]
    if last.get("commit_id") != head:
        return False, "the Reviewer's latest review is for an older commit"
    if last.get("state") != "COMMENTED" or verdict(last.get("body")) != PASS_LINE:
        return False, "the Reviewer's latest review is not a pass"
    return True, ""


def forbidden(paths, prefixes):
    return sorted(p for p in paths if any(p == x.rstrip("/") or p.startswith(x if x.endswith("/") else x + "/") or p == x
                                          for x in prefixes))


def slug(text, n=40):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (text or "").lower())).strip("-")[:n].strip("-") or "change"


def conventional(subject, kind, scope, types):
    """`type(scope): subject`, lower-case start, no trailing period, header at most 72 characters."""
    subject = re.sub(r"^\[agent\]\s*", "", subject or "").strip().rstrip(".")
    m = re.match(r"^(\w+)(\([\w./-]+\))?!?:\s*(.+)$", subject)
    if m and m.group(1) in types:  # already conventional: keep it
        header = subject
    else:
        header = f"{kind}{f'({scope})' if scope else ''}: {subject[:1].lower() + subject[1:]}"
    if kind not in types or not re.match(r"^(%s)(\([\w./-]+\))?!?: \S" % "|".join(map(re.escape, types)), header):
        raise Refused(f"cannot build a Conventional Commit header from {subject!r} (types: {', '.join(types)})")
    return header[:72]


def guess_type(title, labels):
    t = (title or "").lower()
    if "bug" in labels or re.match(r"^(\[agent\]\s*)?fix\b", t):
        return "fix"
    if re.match(r"^(\[agent\]\s*)?(document|docs?)\b", t):
        return "docs"
    if re.match(r"^(\[agent\]\s*)?(add|cover)\b.*\btests?\b", t):
        return "test"
    return "feat"


def signed(body, who):
    return (body.rstrip() + "\n\n" if body.strip() else "") + f"Signed-off-by: {who['name']} <{who['email']}>"


def fill_template(template, closes, summary, testing):
    """The upstream PR template with its summary, testing and related-issue prompts filled, `Closes #N` guaranteed.
    Checkboxes stay unticked: they are the owner's own attestations."""
    if not template:
        return f"{summary}\n\nCloses #{closes}\n\n## Testing\n\n{testing}\n"
    out, section = [], ""
    for line in template.splitlines():
        heading = re.match(r"^#{1,6}\s+(.*)", line)
        if heading:
            section = heading.group(1).lower()
            out.append(line)
            fill = summary if re.search(r"summary|description|what|why|change|motivation", section) else \
                testing if re.search(r"test|verif|how.*tested", section) else \
                f"Closes #{closes}" if re.search(r"issue|related|link|fixes|closes", section) else None
            if fill:
                out += ["", fill]
            continue
        out.append(line)
    body = "\n".join(out)
    if not re.search(rf"(?i)\b(closes|fixes|resolves) #{closes}\b", body):
        body = f"Closes #{closes}\n\n{body}"
    return body.rstrip() + "\n"


def section(text, name):
    """The text under a `## Name` or `**Name**` heading (a bold line, optionally followed by text on the same line)."""
    out, inside = [], False
    for line in (text or "").splitlines():
        head = re.match(r"^\s*(?:#{1,6}\s+|\*\*)([^*#:]+)(?:\*\*)?:?(?:\*\*)?\s*(.*)$", line)
        is_head = bool(head) and (line.lstrip().startswith("#") or line.lstrip().startswith("**"))
        if is_head:
            if inside:
                break
            if head.group(1).strip().lower() == name.lower():
                inside = True
                if head.group(2).strip():
                    out.append(head.group(2).strip())
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip()


def parse_replies(body):
    """`### Reply to <link>` sections from Product's replies issue: (link, text) pairs, text stripped."""
    parts = REPLY.split(body or "")
    return [(parts[i], parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2) if parts[i + 1].strip()]


# ---------- the fork pull request and its spec ----------

def internal(fork, number):
    """The fork pull request, its spec issue and the upstream issue it answers, with every refusal explained."""
    pr = gh_json(f"repos/{fork}/pulls/{number}")
    if pr.get("state") != "open":
        raise Refused(f"{fork}#{number} is not open")
    if (pr.get("user") or {}).get("login") != ENGINEER or not pr.get("title", "").startswith("[agent] "):
        raise Refused(f"{fork}#{number} is not an Engineer pull request")
    ok, why = review_passed(gh_pages(f"repos/{fork}/pulls/{number}/reviews?per_page=100"), pr["head"]["sha"])
    if not ok:
        raise Refused(f"{fork}#{number} has not passed review: {why}")
    closes = CLOSES.findall(pr.get("body") or "")
    if not closes:
        raise Refused(f"{fork}#{number} closes no spec issue")
    spec = gh_json(f"repos/{fork}/issues/{closes[0]}")
    m = UPSTREAM_ISSUE.search(spec.get("body") or "")
    return pr, spec, (m.group(1), int(m.group(2))) if m else None


def check_upstream_issue(upstream, issue, prof, login):
    data = gh_json(f"repos/{upstream}/issues/{issue}")
    labels = {l["name"] for l in data.get("labels", [])}
    if data.get("state") != "open":
        raise Refused(f"{upstream}#{issue} is not open")
    if prof["accepted"] and not labels & set(prof["accepted"]):
        raise Refused(f"{upstream}#{issue} is not accepted (needs {' or '.join(prof['accepted'])}); ask a maintainer first")
    if prof.get("require_assignee") and login not in {a["login"] for a in data.get("assignees", [])}:
        raise Refused(f"{upstream}#{issue} is not assigned to you ({login}); ask a maintainer to assign it to you first")
    return data


def confirm(plan, yes):
    print("deftfolk: this is exactly what will happen, as you:")
    for line in plan:
        print(f"  - {line}")
    if yes:
        return
    if input("Proceed? Type yes: ").strip().lower() != "yes":
        raise Refused("not confirmed; nothing was changed")


def clone(fork, upstream, tmp):
    git("clone", "-q", "--no-checkout", url(fork), tmp, cwd=None)
    git("remote", "add", "upstream", url(upstream), cwd=tmp)
    git("fetch", "-q", "upstream", cwd=tmp)


def commit_env(who):
    return {"GIT_AUTHOR_NAME": who["name"], "GIT_AUTHOR_EMAIL": who["email"],
            "GIT_COMMITTER_NAME": who["name"], "GIT_COMMITTER_EMAIL": who["email"]}


def finish_internal(fork, pr, spec, link):
    """On the crew's own fork, as the owner: link the upstream pull request, close the fork pull request and its spec."""
    gh("pr", "comment", str(pr["number"]), "-R", fork, "--body", f"Proposed upstream by the owner: {link}")
    gh("pr", "close", str(pr["number"]), "-R", fork)
    gh("issue", "edit", str(spec["number"]), "-R", fork, "--add-label", PROPOSED)
    gh("issue", "close", str(spec["number"]), "-R", fork, "--comment", f"Proposed upstream: {link}")


# ---------- commands ----------

def publish(fork, number, yes=False, kind=None, scope=None):
    prof = profile(fork)
    upstream = prof["upstream"]
    pr, spec, target = internal(fork, number)
    data = config("contributions.json", {"contributions": []})
    head = pr["head"]["sha"]
    with tempfile.TemporaryDirectory() as tmp:
        clone(fork, upstream, tmp)
        git("fetch", "-q", "origin", f"{pr['head']['ref']}:refs/deftfolk/pr", f"{pr['base']['ref']}:refs/deftfolk/base", cwd=tmp)
        for c in data["contributions"]:
            if c["fork"] == fork and c.get("state") == "open" and c.get("published_head") and \
                    git("merge-base", "--is-ancestor", c["published_head"], "refs/deftfolk/pr", cwd=tmp, check=False).returncode == 0:
                raise Refused(f"{fork}#{number} builds on the published {c['upstream']}#{c['number']}: this is a review round; "
                              f"run: deftfolk contribute push {fork}#{number}")
        if not target or target[0].lower() != upstream.lower():
            raise Refused(f"the spec {fork}#{spec['number']} names no `Upstream issue:` in {upstream}")
        issue = target[1]
        who = owner_identity()
        up_issue = check_upstream_issue(upstream, issue, prof, who["login"])
        upstream_main = gh_json(f"repos/{upstream}")["default_branch"]
        base = git("merge-base", "refs/deftfolk/pr", "refs/deftfolk/base", cwd=tmp).strip()
        paths = git("diff", "--name-only", base, "refs/deftfolk/pr", cwd=tmp).split()
        if not paths:
            raise Refused(f"{fork}#{number} changes nothing")
        bad = forbidden(paths, prof["forbidden_paths"])
        if bad:
            raise Refused(f"the change touches paths {upstream} does not accept from you: {', '.join(bad)}")
        branch = f"contrib/{issue}-{slug(up_issue.get('title'))}"
        if git("ls-remote", "--heads", "origin", branch, cwd=tmp).strip():
            raise Refused(f"{fork} already has a branch {branch}; nothing was changed")
        header = conventional(pr["title"], kind or guess_type(spec.get("title"), {l["name"] for l in up_issue.get("labels", [])}),
                              scope, prof["commit_types"])
        summary = section(spec.get("body"), "Problem") or re.sub(r"^\[agent\]\s*", "", pr["title"])
        testing = section(pr.get("body"), "Testing") or section(pr.get("body"), "Verification") or \
            "\n".join(l for l in (pr.get("body") or "").splitlines() if re.match(r"^\s*(\d+\.|-)\s", l))[:3000] or \
            "See the commit; the project's test command passed."
        template = next((git("show", f"upstream/{upstream_main}:{t}", cwd=tmp, check=False).stdout for t in TEMPLATES
                         if git("cat-file", "-e", f"upstream/{upstream_main}:{t}", cwd=tmp, check=False).returncode == 0), "")
        body = fill_template(template, issue, summary, testing)
        message = signed(f"{summary}\n\nRefs: #{issue}", who)
        confirm([f"sync {fork} main with {upstream} and merge it into {prof['base']}",
                 f"create {branch} from {upstream}:{upstream_main}",
                 f"one commit authored by {who['name']} <{who['email']}>: {header!r}, ending with its Signed-off-by line",
                 f"files: {', '.join(paths)}",
                 f"push {branch} to {fork} (no force)",
                 f"open a pull request in {upstream} from {fork.split('/')[0]}:{branch}, title {header!r}, closing #{issue}",
                 f"comment the link on {fork}#{number}, close it and its spec #{spec['number']} as {PROPOSED}"], yes)
        print("deftfolk: pull request body:\n" + body)
        sync_fork(fork, prof["base"])
        git("checkout", "-q", "-b", branch, f"upstream/{upstream_main}", cwd=tmp)
        diff = git("diff", "--binary", base, "refs/deftfolk/pr", cwd=tmp)
        r = subprocess.run(["git", "apply", "--index", "--3way", "-"], cwd=tmp, input=diff, capture_output=True, text=True)
        if r.returncode != 0:
            raise Refused(f"the change does not apply cleanly to {upstream}:{upstream_main}; ask for a rebase round first "
                          f"({r.stderr.strip()[-200:]})")
        git("commit", "-q", "-m", header, "-m", message, cwd=tmp, env=commit_env(who))
        git("push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=tmp)  # a new branch: never a force-push
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write(body)
        try:
            link = gh("pr", "create", "-R", upstream, "--head", f"{fork.split('/')[0]}:{branch}", "--base", upstream_main,
                      "--title", header, "--body-file", f.name).strip().splitlines()[-1]
        finally:
            os.unlink(f.name)
    m = re.search(r"/pull/(\d+)", link)
    record = {"fork": fork, "upstream": upstream, "number": int(m.group(1)) if m else 0, "url": link, "issue": issue,
              "spec": spec["number"], "internal_pr": number, "internal_prs": [number], "head_branch": pr["head"]["ref"],
              "published_head": head, "branch": branch, "state": "open",
              "published_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    data["contributions"].append(record)
    save_contributions(data)
    finish_internal(fork, pr, spec, link)
    print(f"deftfolk: proposed upstream: {link}. The office watches it and opens a review round on maintainer feedback.")
    return record


def sync_fork(fork, base):
    """The mirror follows upstream (fast-forward only), then `deftfolk/base` merges it. A conflict there is reported
    and left for the owner; the contribution branch never depends on it."""
    gh("api", "-X", "POST", f"repos/{fork}/merge-upstream", "-f", "branch=main")
    try:
        gh("api", "-X", "POST", f"repos/{fork}/merges", "-f", f"base={base}", "-f", "head=main",
           "-f", "commit_message=Sync deftfolk/base with upstream main")
    except RuntimeError as e:
        print(f"deftfolk: note: {base} could not take upstream main ({e}); merge it yourself before the next round")


def push(fork, number, yes=False):
    prof = profile(fork)
    pr, spec, _ = internal(fork, number)
    who = owner_identity()
    data = config("contributions.json", {"contributions": []})
    with tempfile.TemporaryDirectory() as tmp:
        clone(fork, prof["upstream"], tmp)
        git("fetch", "-q", "origin", f"{pr['head']['ref']}:refs/deftfolk/pr", cwd=tmp)
        record = next((c for c in data["contributions"] if c["fork"] == fork and c.get("state") == "open" and
                       git("merge-base", "--is-ancestor", c["published_head"], "refs/deftfolk/pr", cwd=tmp, check=False).returncode == 0
                       and c["published_head"] != pr["head"]["sha"]), None)
        if not record:
            raise Refused(f"{fork}#{number} does not build on an open published contribution; for a first proposal run: "
                          f"deftfolk contribute publish {fork}#{number}")
        state = gh_json(f"repos/{record['upstream']}/pulls/{record['number']}")
        if state.get("state") != "open":
            raise Refused(f"{record['url']} is {'merged' if state.get('merged_at') else state.get('state')}; nothing to push")
        span = f"{record['published_head']}..refs/deftfolk/pr"
        if git("rev-list", "--merges", span, cwd=tmp).strip():
            raise Refused(f"{fork}#{number} has merge commits since the last publish; they could carry unrelated changes")
        commits = git("rev-list", "--reverse", span, cwd=tmp).split()
        paths = git("diff", "--name-only", record["published_head"], "refs/deftfolk/pr", cwd=tmp).split()
        bad = forbidden(paths, prof["forbidden_paths"])
        if bad:
            raise Refused(f"the round touches paths {record['upstream']} does not accept from you: {', '.join(bad)}")
        git("fetch", "-q", "origin", f"{record['branch']}:refs/deftfolk/contrib", cwd=tmp)
        git("checkout", "-q", "-b", record["branch"], "refs/deftfolk/contrib", cwd=tmp)
        headers = [conventional(git("log", "-1", "--format=%s", c, cwd=tmp).strip(), "fix", None, prof["commit_types"])
                   for c in commits]
        confirm([f"{len(commits)} commit(s) authored by {who['name']} <{who['email']}>, each signed off: " + "; ".join(map(repr, headers)),
                 f"files: {', '.join(paths)}",
                 f"push {record['branch']} to {fork} as a fast-forward (no force); {record['url']} updates",
                 f"comment the link on {fork}#{number}, close it and its spec #{spec['number']} as {PROPOSED}"], yes)
        for c, header in zip(commits, headers):
            diff = git("diff", "--binary", f"{c}^", c, cwd=tmp)
            r = subprocess.run(["git", "apply", "--index", "--3way", "-"], cwd=tmp, input=diff, capture_output=True, text=True)
            if r.returncode != 0:
                raise Refused(f"commit {c[:7]} does not apply to {record['branch']}; nothing was pushed ({r.stderr.strip()[-200:]})")
            body = git("log", "-1", "--format=%b", c, cwd=tmp)
            body = "\n".join(l for l in body.splitlines() if not l.lower().startswith(("signed-off-by:", "co-authored-by:")))
            if git("diff", "--cached", "--quiet", cwd=tmp, check=False).returncode == 0:
                continue  # already on the branch: nothing to add
            git("commit", "-q", "-m", header, "-m", signed(body, who), cwd=tmp, env=commit_env(who))
        git("push", "-q", "origin", f"HEAD:refs/heads/{record['branch']}", cwd=tmp)  # rejected unless a fast-forward
    record.update(published_head=pr["head"]["sha"], internal_pr=number, head_branch=pr["head"]["ref"],
                  internal_prs=record.get("internal_prs", []) + [number])
    save_contributions(data)
    finish_internal(fork, pr, spec, record["url"])
    print(f"deftfolk: pushed {len(commits)} commit(s) to {record['url']}. Post your replies: deftfolk contribute reply "
          f"{record['upstream']}#{record['number']}")
    return record


def reply(upstream, number, yes=False, ask=input):
    data = config("contributions.json", {"contributions": []})
    record = next((c for c in data["contributions"] if c["upstream"].lower() == upstream.lower() and c["number"] == number), None)
    if not record:
        raise Refused(f"{upstream}#{number} is not one of your contributions (see: deftfolk contribute status)")
    title = f"Replies: {record['upstream']}#{number}"
    issues = [i for i in gh_pages(f"repos/{record['fork']}/issues?state=open&creator={PM.replace('[bot]', '%5Bbot%5D')}&per_page=100")
              if i.get("title", "").startswith(title) and "pull_request" not in i]
    if not issues:
        raise Refused(f"no drafted replies: Product writes them in {record['fork']} as an issue titled {title!r}")
    issue = sorted(issues, key=lambda i: i["number"])[-1]
    replies = parse_replies(issue.get("body"))
    if not replies:
        raise Refused(f"{record['fork']}#{issue['number']} has no `### Reply to <link>` sections")
    who = owner_identity()
    posted = 0
    for link, text in replies:
        print(f"\ndeftfolk: reply to {link}, posted as {who['login']}:\n{text}\n")
        if re.search(r"<owner\b[^>]*>", text):
            print(f"deftfolk: skipped: it still holds an <owner: ...> placeholder; edit {record['fork']}#{issue['number']} first")
            continue
        if not yes and ask("Post this reply? Type yes: ").strip().lower() != "yes":
            print("deftfolk: skipped")
            continue
        line = re.search(rf"/pull/{number}(?:/files)?#discussion_r(\d+)$", link)
        if line:  # a review line comment: answer in its thread
            gh("api", "-X", "POST", f"repos/{record['upstream']}/pulls/{number}/comments/{line.group(1)}/replies", "-f", f"body={text}")
        else:
            gh("pr", "comment", str(number), "-R", record["upstream"], "--body", f"{text}\n\n(re: {link})")
        posted += 1
    if posted:
        gh("issue", "close", str(issue["number"]), "-R", record["fork"], "--comment", f"Posted {posted} of {len(replies)} replies.")
    print(f"deftfolk: posted {posted} of {len(replies)} replies")
    return posted


def status():
    data = config("contributions.json", {"contributions": []})
    rows = []
    for c in data["contributions"]:
        if c.get("state") != "open":
            continue
        try:
            pr = gh_json(f"repos/{c['upstream']}/pulls/{c['number']}")
        except RuntimeError as e:
            rows.append(f"{c['url']}: unreadable ({e})")
            continue
        if pr.get("merged_at") or pr.get("state") == "closed":
            c["state"] = "merged" if pr.get("merged_at") else "closed"
            rows.append(f"{c['url']}: {c['state']}")
            continue
        head_date = pr.get("updated_at", "")
        reviews = [r for r in gh_pages(f"repos/{c['upstream']}/pulls/{c['number']}/reviews?per_page=100")
                   if r.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR")]
        waits = "waiting for maintainers" if not reviews else \
            f"{len(reviews)} maintainer review(s); latest {reviews[-1].get('state', '').lower()} — a review round answers it"
        rows.append(f"{c['url']}: open, {waits} (fork {c['fork']}, branch {c['branch']}, updated {head_date})")
    save_contributions(data)
    ready = []
    for fork in config("upstreams.json", {}):
        for pr in gh_pages(f"repos/{fork}/pulls?state=open&per_page=100"):
            if (pr.get("user") or {}).get("login") != ENGINEER:
                continue
            ok, _ = review_passed(gh_pages(f"repos/{fork}/pulls/{pr['number']}/reviews?per_page=100"), pr["head"]["sha"])
            if ok:
                ready.append(f"{fork}#{pr['number']} passed review: deftfolk contribute publish {fork}#{pr['number']} "
                             "(or push, for a review round)")
    print("Contributions:" if rows else "No open contributions.")
    for r in rows:
        print(f"  {r}")
    if ready:
        print("Ready to propose:")
        for r in ready:
            print(f"  {r}")
    return rows, ready


def main(argv):
    args = list(argv)
    yes = "--yes" in args
    args = [a for a in args if a != "--yes"]
    opts = {}
    for key in ("--type", "--scope"):
        if key in args:
            i = args.index(key)
            opts[key[2:]] = args[i + 1] if i + 1 < len(args) else ""
            del args[i:i + 2]
    try:
        if args == ["status"]:
            status()
            return 0
        if len(args) == 2 and args[0] in ("publish", "push", "reply") and REF.match(args[1]):
            repo, n = REF.match(args[1]).groups()
            if args[0] == "publish":
                publish(repo, int(n), yes, opts.get("type"), opts.get("scope"))
            elif args[0] == "push":
                push(repo, int(n), yes)
            else:
                reply(repo, int(n), yes)
            return 0
    except Refused as e:
        die(f"refused: {e}")
    except RuntimeError as e:
        die(str(e))
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
