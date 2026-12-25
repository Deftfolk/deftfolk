"""The PM's finished work, posted by the PM in the owner's request thread (D-158).

A script-only job (no model) in the PM's own profile, so each post comes from the PM's own Mattermost bot with the PM's
own token (from the profile's .env); no other profile's credential is involved. For each `Spec:`, `Design:` or
`Research:` card the PM finished whose body carries the `Thread: <root post id>` line the Chief of staff wrote when it
routed the owner's request from a team channel, it posts one reply in that thread: what came back, its links and, for a
spec, that it needs the owner's `agent:ready` (thread_binding.result_post). The result's own words are untrusted: shown
escaped, with mentions broken, so the post wakes no teammate.

The binding is checked before posting: the root must be a live root in the PM's team channel, written by the owner, or
a hand-off root the PM opened from its own direct message with the owner (D-159, thread_binding.check).
A card without the line (a request from a direct message) or with a refused binding is skipped: today's behaviour.
Each card is posted once: the posted ids are kept in $HERMES_HOME/thread_results.json, and the thread is read back for
an earlier post with the same key before posting (a lost response). The first run records what is already done and
posts nothing. Prints nothing; a failed read or post is tried again next run.
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "common"))
import thread_binding as tb  # noqa: E402

PREFIXES = ("Spec:", "Design:", "Research:")
STATE = "thread_results.json"
MAX_AGE = 2 * 24 * 3600  # older finished cards are never posted (an upgrade must not replay history)
MAX_POSTS = 5  # per run
KEY = "deftfolk_key"
READ = {"post": "posts", "channel": "channels", "user": "users"}  # D-159: what thread_binding.check reads


def profile_env():
    path = os.path.join(os.environ.get("HERMES_HOME", ""), ".env")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        pairs = [line.split("=", 1) for line in f.read().splitlines() if "=" in line]
    return {k.strip(): v.strip() for k, v in pairs}


def board(*args):
    r = subprocess.run(["hermes", "kanban", *args], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"board: {r.stderr.strip()[:200]}")
    return json.loads(r.stdout)


class Chat:
    def __init__(self, url, token):
        self.url, self.token, self.me = url.rstrip("/"), token, None

    def call(self, method, path, body=None):
        req = urllib.request.Request(f"{self.url}/api/v4/{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
        return json.loads(data) if data else {}

    def read(self, kind, oid):
        """D-159: a "post", "channel" or "user" for thread_binding.check, or None when it cannot be read (403, 404)."""
        try:
            return self.call("GET", f"{READ[kind]}/{oid}")
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            raise

    def post_once(self, channel, root, key, text):
        if self.me is None:
            self.me = self.call("GET", "users/me")["id"]
        thread = self.call("GET", f"posts/{root}/thread").get("posts") or {}
        if any(p.get("user_id") == self.me and (p.get("props") or {}).get(KEY) == key for p in thread.values()):
            return  # an earlier run posted it; its response was lost
        self.call("POST", "posts", {"channel_id": channel, "message": text, "root_id": root, "props": {KEY: key}})


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return set(json.load(f)), False
    except (OSError, ValueError, TypeError):
        return set(), True


def card_result(shown, card):
    """What a finished card returned, as `show --json` gives it. `kanban_complete` with a summary and metadata leaves
    the task's `result` empty: the summary is the top-level `latest_summary` (and each run's `summary`), and the
    issues are the runs' `{"issues": [...]}` metadata, appended as links so a spec's issue is always named."""
    task = shown.get("task", shown) if isinstance(shown, dict) else {}
    text = task.get("result") or task.get("summary") or shown.get("latest_summary") or card.get("result") or ""
    runs = [r for r in shown.get("runs") or [] if isinstance(r, dict)]
    if not text:
        text = next((r.get("summary") for r in reversed(runs) if r.get("summary")), "") or ""
    issues = []
    for r in runs:
        meta = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
        issues += [i for i in (meta.get("issues") or [])[:20] if isinstance(i, str) and tb.ISSUE.fullmatch(i)]
    missing = [i for i in dict.fromkeys(issues) if i not in tb.ISSUE.findall(str(text))]
    return str(text) + ("\n\n" + " ".join(missing) if missing else "")


def main(now=None, chat=None):
    now = now or datetime.now(timezone.utc)
    env = profile_env()
    owner, channel = env.get("MATTERMOST_ALLOWED_USERS", "").split(",")[0].strip(), env.get("MATTERMOST_HOME_CHANNEL", "")
    crew = env.get("DEFTFOLK_CREW_BOTS", "").split()  # D-159: who may open a hand-off thread
    if not (env.get("MATTERMOST_TOKEN") and owner and channel):
        return  # no bot for this profile: nothing to say in threads
    chat = chat or Chat(env.get("MATTERMOST_URL", "http://127.0.0.1:8065"), env["MATTERMOST_TOKEN"])
    try:
        cards = board("list", "--json")
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
        return
    done = sorted((c for c in cards if isinstance(c, dict) and c.get("assignee") == "pm" and c.get("status") == "done"
                   and str(c.get("title", "")).startswith(PREFIXES)
                   and now.timestamp() - float(c.get("completed_at") or 0) < MAX_AGE),
                  key=lambda c: (float(c.get("completed_at") or 0), str(c["id"])))
    path = os.path.join(os.environ.get("HERMES_HOME") or "/tmp", STATE)
    seen, first = load(path)
    if first:  # baseline: cards finished before this job existed are not news
        seen = {str(c["id"]) for c in done}
    else:
        for card in [c for c in done if str(c["id"]) not in seen][:MAX_POSTS]:
            try:
                shown = board("show", str(card["id"]), "--json")
                task = shown.get("task", shown)
                root = tb.root_of(task.get("body") or "")
                if root:
                    post = chat.call("GET", f"posts/{root}")
                    if not tb.check(post, [channel], owner, crew, chat.read):  # D-159: or the PM's own hand-off
                        text = tb.result_post(str(card["title"]), card_result(shown, card))
                        if text:  # nothing came back: no bare "Done." in the owner's thread (live 2026-12-25)
                            chat.post_once(channel, root, f"result-{card['id']}", text)
            except urllib.error.HTTPError as e:
                if e.code not in (403, 404):
                    continue  # tried again next run
            except (RuntimeError, ValueError, OSError, KeyError, subprocess.TimeoutExpired):
                continue  # tried again next run
            seen.add(str(card["id"]))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(seen & {str(c["id"]) for c in done}), f)


if __name__ == "__main__":
    main()
