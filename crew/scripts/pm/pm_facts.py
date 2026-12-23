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


def gh(path):
    global TOKEN
    if TOKEN is None:
        TOKEN = profile_token()
    r = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github+json", path], capture_output=True, text=True,
                       env={**os.environ, "GH_TOKEN": TOKEN} if TOKEN else None)
    if r.returncode != 0:
        raise RuntimeError(f"GitHub read failed for {path.split('?')[0]}: {r.stderr.strip()[:200]}")
    return json.loads(r.stdout or "null")


def repos():
    return os.environ.get("DEFTFOLK_REPOS", "").split()


def owner():
    return os.environ.get("DEFTFOLK_OWNER", "")


def labels(issue):
    return {l["name"] for l in issue.get("labels", [])}


def title(issue, n=70):
    """Titles are untrusted text: one line, quoted, truncated."""
    return json.dumps(" ".join(issue.get("title", "").split())[:n])


def open_issues(repo):
    return [i for i in gh(f"repos/{repo}/issues?state=open&per_page=100") if "pull_request" not in i]
