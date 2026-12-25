"""The thread-first team (D-158): one owner request, one Mattermost thread, the whole team visible in it.

When the Chief of staff routes a request the owner posted in a team channel, it writes `Thread: <root post id>` on the
card it creates. That line is the binding. It is never trusted as written: before anything is posted, the root is read
back from Mattermost and must be a live thread root, in an allowed team channel, started by the owner. A request from a
direct message has no allowed binding, so it keeps today's behaviour.

D-159, the hand-off: in a direct message no other bot can see or be notified, so a persona that needs a teammate opens
a root in #team itself (`team_handoff.py`), and the conversation continues there. Such a root binds too, but only when
it can be verified from Mattermost, never from text: its props name the owner's direct-message post it came from
(ORIGIN); that post must be live and the owner's, in the direct channel between the owner and the root's author; and
the author must be a crew bot (a bot account whose username is a crew profile). A direct channel is readable only by its
two members, so only the bot that opened a hand-off can verify it: the worker (as the Chief of staff) binds the Chief's
hand-offs, the PM's job binds the PM's.

Pure helpers shared by the Temporal worker (delivery notices, as the Chief of staff) and the PM's script-only
`thread-results` job (the PM's own results, as the PM). No I/O here.
"""
import re

# Mattermost post ids: 26 lowercase letters and digits. Anything else is not a binding (and never reaches a URL).
THREAD_LINE = re.compile(r"^Thread:\s*([a-z0-9]{26})\s*$", re.M)
ISSUE = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/issues/\d+")
POST_ID = re.compile(r"[a-z0-9]{26}")
ORIGIN = "deftfolk_origin_dm"  # D-159: the props key of a hand-off root, naming the owner's direct-message post
LINK = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(?:issues|pull)/\d+")
MARKDOWN = re.compile(r'([\\"`*_{}\[\]()<>#+!|~])')
# Turn budget: posts the crew's automation makes in one thread, at most. Conversation between personas is bounded by
# Hermes's loop guard (D-155); this bounds the notices. Decisions are not counted: they always reach the thread.
BUDGET = 12
SHOWN = 600  # characters of a persona's result shown in the thread


def root_of(body: str) -> str:
    """The thread root a card is bound to, or "" when it has none (a request from a direct message). The last such
    line counts: the Chief of staff writes it after the owner's quoted words."""
    found = THREAD_LINE.findall(body or "")
    return found[-1] if found else ""


def refused(post: dict, channels, owner: str, origin=None, crew=()) -> str:
    """Why a root post cannot carry the team's replies, or "" when it can: it must be a live root (not a reply, not
    deleted, not a system message), in one of the allowed team channels, and written by the owner, or be a verified
    hand-off root (D-159; `origin` and `crew` as in handoff_refused)."""
    if not owner or not channels:
        return "thread replies are not configured"
    if post.get("root_id") or post.get("delete_at") or post.get("type"):
        return "the post is not a live thread root"
    if post.get("channel_id") not in set(channels):
        return "the thread is not in a team channel"
    if post.get("user_id") != owner:
        return handoff_refused(post, owner, origin, crew)
    return ""


def origin_of(post: dict) -> str:
    """The owner's direct-message post a hand-off root names in its props, or "" (D-159). Only the props count."""
    value = (post.get("props") or {}).get(ORIGIN)
    return value if isinstance(value, str) and POST_ID.fullmatch(value) else ""


def direct_name(a: str, b: str) -> str:
    """The name Mattermost gives the direct channel between two users: their ids, sorted, joined by two underscores."""
    return "__".join(sorted((a, b)))


def handoff_refused(post: dict, owner: str, origin, crew) -> str:
    """Why a root someone other than the owner wrote is not a hand-off root, or "" when it is (D-159). `crew` holds the
    user ids known to be crew bots; `origin` is (the post the root's ORIGIN names, that post's channel) exactly as
    Mattermost returned them, or None when they could not be read."""
    dm_id = origin_of(post)
    if not dm_id:
        return "the thread was not started by the owner"
    if not post.get("user_id") or post.get("user_id") not in set(crew):
        return "the thread was not opened by a crew bot"
    if not origin:
        return "the owner's direct message cannot be read"
    dm, channel = origin
    if dm.get("id") != dm_id or dm.get("user_id") != owner or dm.get("delete_at") or dm.get("type"):
        return "the origin is not a live post by the owner"
    if channel.get("id") != dm.get("channel_id") or channel.get("type") != "D" \
            or channel.get("name") != direct_name(owner, post["user_id"]):
        return "the origin is not the owner's direct message with the bot that opened the thread"
    if int(dm.get("create_at") or 0) > int(post.get("create_at") or 0):
        return "the origin is newer than the thread"
    return ""


def check(post: dict, channels, owner: str, crew_names, read) -> str:
    """refused() with the hand-off evidence read from Mattermost (D-159). `read(kind, id)` returns the "post",
    "channel" or "user" object, or None when it cannot be read; `crew_names` are the crew bots' usernames. An owner root
    reads nothing more."""
    origin, crew, dm_id = None, (), origin_of(post)
    if post.get("user_id") != owner and dm_id and POST_ID.fullmatch(post.get("user_id") or ""):
        user = read("user", post["user_id"]) or {}
        if user.get("is_bot") and user.get("username") in set(crew_names):
            crew = (post["user_id"],)
            dm = read("post", dm_id)
            channel = read("channel", dm["channel_id"]) if dm and POST_ID.fullmatch(dm.get("channel_id") or "") else None
            origin = (dm, channel) if dm and channel else None
    return refused(post, channels, owner, origin, crew)


def shown(text: str, limit: int = SHOWN) -> str:
    """Untrusted text as posted in a thread (D-122): printable, one paragraph, Markdown escaped, @-mentions broken with
    a zero-width space so it can neither ping @channel nor wake a teammate, cut at `limit` with "…"."""
    text = " ".join("".join(c for c in (text or "") if c.isprintable() or c in "\n\t").split())
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return MARKDOWN.sub(r"\\\1", text).replace("@", "@\u200b")


def summary(result: str) -> str:
    """The first paragraph of a result, the part a teammate reads first."""
    paragraphs = [p for p in re.split(r"\n\s*\n", (result or "").strip()) if p.strip()]
    return paragraphs[0] if paragraphs else ""


def result_post(title: str, result: str) -> str:
    """The PM's reply for one finished card, built without a model: what came back, its links and, for a spec, the
    owner's one step. The result's own words are untrusted data, so they are shown escaped and mention no one. When
    a card that is neither a spec with its issue, a design nor research returned no words and no links, it is "": a
    bare "Done." tells the owner nothing (live 2026-12-25, a Spec card whose summary the job did not read)."""
    links = list(dict.fromkeys(LINK.findall(result or "")))[:5]
    issues = [u for u in links if "/issues/" in u]
    said = shown(summary(result))
    if title.startswith("Spec:") and issues:
        head = ("Spec ready for your approval: " + ", ".join(issues) + ". Add `agent:ready` to build it; nothing starts "
                "until you do, and delivery updates follow in this thread.")
        return head + (f"\n\n{said}" if said else "")
    if title.startswith("Design:"):
        head = "Design written. The draft pull request comes from the outbox; merging it accepts the design and builds nothing."
    elif title.startswith("Research:"):
        head = "Research done. The brief's draft pull request comes from the outbox."
    elif not said and not links:
        return ""
    else:
        head = "Done."
    return head + (f"\n\n{said}" if said else "") + (("\n\n" + " ".join(links)) if links else "")
