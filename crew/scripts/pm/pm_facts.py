"""Read-only GitHub access shared by the PM's job scripts (S6, D-106).

Environment: DEFTFOLK_REPOS (space-separated owner/repo), DEFTFOLK_OWNER (the owner's GitHub login), and the
profile's read-only GH_TOKEN (Hermes strips it from script environments, so it is read from the profile's .env).
"""
import json
import os
import subprocess

HQ_TITLE = "Deftfolk HQ"
FEEDBACK_LABELS = ("feedback:bug", "feedback:idea", "feedback:question")


def profile_token():
    if os.environ.get("GH_TOKEN"):
        return os.environ["GH_TOKEN"]
    env = os.path.join(os.environ.get("HERMES_HOME", ""), ".env")
    if os.path.isfile(env):
        for line in open(env, encoding="utf-8"):
            if line.startswith("GH_TOKEN="):
                return line.split("=", 1)[1].strip()
    return ""


TOKEN = None
TIMEOUT = 60  # seconds per read; a hung read must not stall the job (S8 chaos)
READ_ERRORS = (RuntimeError, KeyError, TypeError, ValueError, AttributeError, IndexError)


def read(args, what, raw=False):
    """One read. Errors, timeouts and empty or malformed output raise RuntimeError: never an empty answer (D-122)."""
    global TOKEN
    if TOKEN is None:
        TOKEN = profile_token()
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT,
                           env={**os.environ, "GH_TOKEN": TOKEN} if TOKEN else None)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{what} timed out after {TIMEOUT}s") from None
    except OSError as e:
        raise RuntimeError(f"{what} could not run: {e.strerror or e}") from None
    if raw:
        return r
    if r.returncode != 0:
        err = r.stderr.strip().replace(TOKEN, "***") if TOKEN else r.stderr.strip()
        raise RuntimeError(f"{what}: {err[:200]}")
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


def graphql(query, **fields):
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for k, v in fields.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    body = read(args, "GitHub GraphQL read failed")
    if not isinstance(body, dict) or body.get("errors") or not body.get("data"):
        raise RuntimeError("GitHub GraphQL read failed: the response carried errors or no data")
    return body["data"]


def editors(repo, number):
    """Everyone who ever edited an issue body or renamed its title (audit A6: Apps with issues:write can rewrite the
    owner's text; D-120 update: a rename counts too)."""
    o, r = repo.split("/", 1)
    q = ("query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issue(number:$n){"
         "userContentEdits(last:100){nodes{editor{login}}} "
         "timelineItems(last:100,itemTypes:[RENAMED_TITLE_EVENT]){nodes{... on RenamedTitleEvent{actor{login}}}}}}}")
    issue = graphql(q, o=o, r=r, n=int(number))["repository"]["issue"]
    people = [n.get("editor") for n in issue["userContentEdits"]["nodes"]] + [n.get("actor") for n in issue["timelineItems"]["nodes"]]
    return {(p or {}).get("login") or "unknown" for p in people}


def merged_file(repo, path):
    """A file on the default branch, or None. On a protected branch it exists only because the owner merged it (D-115).

    Only "not found" means no file. Any other failure raises, so an outage never silently swaps the merged goals for
    the HQ issue (D-122)."""
    import base64
    r = read(["gh", "api", f"repos/{repo}/contents/{path}"], f"GitHub read failed for {path}", raw=True)
    if r.returncode != 0:
        if "HTTP 404" in r.stderr:
            gh(f"repos/{repo}")  # audit S4: a 404 means "no file" only if the repository itself is readable
            return None
        raise RuntimeError(f"GitHub read failed for {path}: {(r.stderr.replace(TOKEN, '***') if TOKEN else r.stderr).strip()[:200]}")
    try:
        return base64.b64decode(json.loads(r.stdout)["content"]).decode("utf-8", "replace")
    except (ValueError, KeyError, TypeError):
        raise RuntimeError(f"GitHub read failed for {path}: malformed response") from None


def repos():
    return os.environ.get("DEFTFOLK_REPOS", "").split()


def owner():
    return os.environ.get("DEFTFOLK_OWNER", "")


def labels(issue):
    return {l["name"] for l in issue.get("labels", [])}


def title(issue, n=70):
    """Titles are untrusted text: one line, quoted, truncated."""
    return json.dumps(" ".join(issue.get("title", "").split())[:n])


def gh_pages(path):
    """Every page of a list endpoint, so older items are never silently dropped (audit B14)."""
    what = f"GitHub read failed for {path.split('?')[0]}"
    pages = read(["gh", "api", "--paginate", "--slurp", "-H", "Accept: application/vnd.github+json", path], what)
    if not isinstance(pages, list) or not pages or not all(isinstance(page, list) for page in pages):
        raise RuntimeError(f"{what}: unexpected response")  # an error object or a cut-off page is not "no items"
    return [item for page in pages for item in page]


def open_issues(repo):
    return [i for i in gh_pages(f"repos/{repo}/issues?state=open&per_page=100") if "pull_request" not in i]
