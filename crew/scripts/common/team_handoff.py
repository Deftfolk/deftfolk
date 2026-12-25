"""The direct-message hand-off (D-159): a question that needs teammates moves from a direct message to a #team thread.

In a direct message between the owner and one bot, no other bot can see the conversation or be notified. When the
persona needs another role's judgment there, it ends its reply with one plain line:

    Team thread: pm, product-engineer | What does export do today in owner/repo?

This script-only job (no model), in that persona's own profile, then opens a root post in #team from the persona's own
bot with the profile's own token: the teammates mentioned (crew bots only, at most three), the persona's question and
the owner's words, both escaped with mentions broken. The root's props name the owner's direct-message post it came
from (thread_binding.ORIGIN), which is what lets the request's results and delivery updates bind to the thread (D-158),
after the binder has read that post back. It then replies in the direct message with the thread's link, and the
conversation continues in #team.

The origin is never taken from the persona's text: it is the owner's latest post before the reply in the same
direct-message thread, as Mattermost returns it. Each reply is handled once: handled ids are kept in
$HERMES_HOME/team_handoff.json, and every post is read back by its key before posting (a lost response). The first run
records what is already there and posts nothing. Prints nothing; a failed read or post is tried again next run.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thread_binding as tb  # noqa: E402

LINE = re.compile(r"^[ \t>*_`]*Team thread:[*_`]*[ \t]*([^|\n]+?)[ \t]*\|[ \t]*(\S[^\n]*?)[ \t*_`]*$", re.M)
NAME = re.compile(r"[*_`]*@?([a-z0-9][a-z0-9._-]{0,63}?)[*_`]*")
WINDOW = 15 * 60  # seconds of the direct message read on each run
MAX_TEAMMATES = 3
MAX_POSTS = 3  # hand-offs per run
STATE = "team_handoff.json"
KEY = "deftfolk_key"


def profile_env():
    path = os.path.join(os.environ.get("HERMES_HOME", ""), ".env")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        pairs = [line.split("=", 1) for line in f.read().splitlines() if "=" in line]
    return {k.strip(): v.strip() for k, v in pairs}


class Chat:
    def __init__(self, url, token):
        self.url, self.token = url.rstrip("/"), token

    def call(self, method, path, body=None):
        req = urllib.request.Request(f"{self.url}/api/v4/{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
        return json.loads(data) if data else {}


def parse(message):
    """(teammate usernames, question) from the last `Team thread:` line of a message, or None."""
    found = LINE.findall(message or "")
    if not found:
        return None
    names, question = found[-1]
    picked = [m.group(1) for m in (NAME.fullmatch(n.strip()) for n in names.split(",")) if m]
    return list(dict.fromkeys(picked)), question


def asked(mine, posts, owner):
    """The owner's post a reply answers: the owner's latest live post before it in the same direct-message thread."""
    thread = mine.get("root_id") or ""
    before = [p for p in posts.values() if p.get("user_id") == owner and not p.get("delete_at") and not p.get("type")
              and int(p.get("create_at") or 0) < int(mine.get("create_at") or 0)
              and ((p.get("id") == thread or p.get("root_id") == thread) if thread else not p.get("root_id"))]
    return max(before, key=lambda p: int(p.get("create_at") or 0), default=None)


def root_text(names, question, owner_words):
    """The #team root: the mentions first, as plain text so they notify (D-158), then only escaped words."""
    return (" ".join(f"@{n}" for n in names) + " " + tb.shown(question, 400)
            + "\n\nThe owner asked me in a direct message: " + tb.shown(owner_words)
            + "\n\nPlease answer in this thread; the owner continues here.")


def post_once(chat, me, channel, text, key, since_ms, root="", props=None):
    """One post by key: an earlier post by this bot with the key (in the channel, and thread `root`) is returned."""
    data = chat.call("GET", f"channels/{channel}/posts?since={since_ms}")
    for p in (data.get("posts") or {}).values():
        if p.get("user_id") == me and (p.get("props") or {}).get(KEY) == key and (p.get("root_id") or "") == root:
            return p["id"]
    body = {"channel_id": channel, "message": text, "props": {KEY: key, **(props or {})}}
    if root:
        body["root_id"] = root
    return chat.call("POST", "posts", body)["id"]


def permalink(chat, team_channel):
    """A function from a post id to its link, from the server's site URL and the team of #team."""
    site = (chat.call("GET", "config/client?format=old").get("SiteURL") or "").rstrip("/")
    team = chat.call("GET", f"teams/{chat.call('GET', f'channels/{team_channel}')['team_id']}")["name"]
    return lambda post_id: f"{site}/{team}/pl/{post_id}" if site else f"the new thread in #team ({post_id})"


def handoff(chat, me, owner, dm, team, crew, mine, posts, link):
    """Open the #team thread for one reply and link it in the direct message; or say once why it could not."""
    names, question = parse(mine.get("message"))
    names = [n for n in names if n in crew and n != me["username"]][:MAX_TEAMMATES]
    origin = asked(mine, posts, owner)
    reply_root = mine.get("root_id") or (origin or {}).get("id") or mine["id"]
    since = int(mine.get("create_at") or 0) - 60_000
    if not names or not origin:
        why = "it names no teammate who is a crew bot" if not names else "I could not find the message of yours it answers"
        post_once(chat, me["id"], dm, f"I could not open a team thread: {why}.", f"handoff-no-{mine['id']}", since, reply_root)
        return
    root = post_once(chat, me["id"], team, root_text(names, question, origin.get("message") or ""), f"handoff-{mine['id']}",
                     since, props={tb.ORIGIN: origin["id"]})
    post_once(chat, me["id"], dm, f"I asked {', '.join(names)} in #team: {link(root)}\nLet's continue there; mention me in "
              "that thread.", f"handoff-link-{mine['id']}", since, reply_root)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return set(json.load(f)), False
    except (OSError, ValueError, TypeError):
        return set(), True


def main(now=None, chat=None):
    env = profile_env()
    owner = env.get("MATTERMOST_ALLOWED_USERS", "").split(",")[0].strip()
    team, crew = env.get("DEFTFOLK_TEAM_CHANNEL", ""), set(env.get("DEFTFOLK_CREW_BOTS", "").split())
    if not (env.get("MATTERMOST_TOKEN") and owner and team and crew):
        return  # no bot, or configured before D-159: nothing to hand off
    chat = chat or Chat(env.get("MATTERMOST_URL", "http://127.0.0.1:8065"), env["MATTERMOST_TOKEN"])
    now = time.time() if now is None else now
    try:
        me = chat.call("GET", "users/me")
        dm = chat.call("POST", "channels/direct", [me["id"], owner])["id"]
        posts = chat.call("GET", f"channels/{dm}/posts?since={int((now - WINDOW) * 1000)}").get("posts") or {}
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return  # tried again next run
    mine = sorted((p for p in posts.values() if p.get("user_id") == me["id"] and not p.get("delete_at")
                   and not p.get("type") and parse(p.get("message"))), key=lambda p: int(p.get("create_at") or 0))
    path = os.path.join(os.environ.get("HERMES_HOME") or "/tmp", STATE)
    seen, first = load(path)
    if first:  # baseline: replies written before this job existed are not hand-offs
        seen = {p["id"] for p in mine}
    else:
        link = None
        for reply in [p for p in mine if p["id"] not in seen][:MAX_POSTS]:
            try:
                link = link or permalink(chat, team)
                handoff(chat, me, owner, dm, team, crew, reply, posts, link)
            except urllib.error.HTTPError as e:
                if e.code not in (400, 403, 404):
                    continue  # tried again next run
            except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
                continue  # tried again next run
            seen.add(reply["id"])  # done, or refused by the server: never retried
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(seen & {p["id"] for p in mine}), f)


if __name__ == "__main__":
    main()
