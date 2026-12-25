"""The thread-first team (D-158): one owner request, one Mattermost thread, the whole team visible in it.

When the Chief of staff routes a request the owner posted in a team channel, it writes `Thread: <root post id>` on the
card it creates. That line is the binding. It is never trusted as written: before anything is posted, the root is read
back from Mattermost and must be a live thread root, in an allowed team channel, started by the owner. A request from a
direct message has no allowed binding, so it keeps today's behaviour.

Pure helpers shared by the Temporal worker (delivery notices, as the Chief of staff) and the PM's script-only
`thread-results` job (the PM's own results, as the PM). No I/O here.
"""
import re

# Mattermost post ids: 26 lowercase letters and digits. Anything else is not a binding (and never reaches a URL).
THREAD_LINE = re.compile(r"^Thread:\s*([a-z0-9]{26})\s*$", re.M)
ISSUE = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/issues/\d+")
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


def refused(post: dict, channels, owner: str) -> str:
    """Why a root post cannot carry the team's replies, or "" when it can: it must be a live root (not a reply, not
    deleted, not a system message), in one of the allowed team channels, and written by the owner."""
    if not owner or not channels:
        return "thread replies are not configured"
    if post.get("root_id") or post.get("delete_at") or post.get("type"):
        return "the post is not a live thread root"
    if post.get("channel_id") not in set(channels):
        return "the thread is not in a team channel"
    if post.get("user_id") != owner:
        return "the thread was not started by the owner"
    return ""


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
    owner's one step. The result's own words are untrusted data, so they are shown escaped and mention no one."""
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
    else:
        head = "Done."
    return head + (f"\n\n{said}" if said else "") + (("\n\n" + " ".join(links)) if links else "")
