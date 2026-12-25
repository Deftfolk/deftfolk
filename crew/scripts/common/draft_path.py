"""The draft outbox contract (D-123): where a finished board card's result goes, or why it does not go anywhere.

Pure: no I/O, no clock. The process layer (a Temporal workflow, D-112) reads completed cards, calls `route` for each,
dispatches `propose-draft.yml` for every `Draft` with the Chief of staff's App in the HQ repository (the first
connected repository, D-115), uses the card id as the idempotency key so nothing is proposed twice, and reports
every `Rejected` in #activity. It never marks a card done; on a GitHub outage it reports unavailable and retries.

The path comes only from the card's assignee and title, never from its result. The result is content, nothing else.
"""
import re
import unicodedata
from typing import NamedTuple

MAX_CHARS = 50_000  # workflow_dispatch inputs share a 65,535-character limit
MAX_SLUG = 60
MAX_TITLE = 120  # propose-draft refuses longer titles
GOALS = "hq/goals.md"
# assignee: (card title prefix, directory, propose-draft persona)
OUTBOX = {"pm": ("Draft: ", "hq/product", "product"),
          "researcher": ("Research: ", "hq/research", "researcher"),
          "marketing": ("Marketing: ", "hq/marketing", "marketing")}
MARKETING_KINDS = ("positioning", "launch", "announce")
# Upstream contribution mode (D-131): Product's `Upstream: owner/repo` card becomes that project's contribution profile.
UPSTREAM_PREFIX = "Upstream: "
UPSTREAM_DIR = "hq/upstreams"
# Design discovery (D-139): Product's `Design: <title>` card becomes a design document the owner accepts by merging. A
# result starting `Continued:` means the work went on elsewhere (a spec card, or a design card waiting for research):
# there is nothing to propose and nothing to report. It can only withhold a draft, never choose a path.
DESIGN_PREFIX = "Design: "
DESIGN_DIR = "hq/designs"
CONTINUED = "Continued:"
# Repository practices (D-149): Product's `Practices: owner/repo` card becomes a proposed AGENTS.md for that connected
# repository, filed in the HQ repository. The outbox writes only hq/*.md in the HQ repository, so the owner copies it to
# the repository's root; it never writes into the repository it describes.
PRACTICES_PREFIX = "Practices: "
PRACTICES_DIR = "hq/practices"
REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}/[A-Za-z0-9._-]{1,100}")
SAFE_PATH = re.compile(r"hq/(?:[a-z]+/)?[a-z0-9]+(?:-[a-z0-9]+)*\.md")


class Draft(NamedTuple):
    path: str
    persona: str
    title: str
    content: str


class Rejected(NamedTuple):
    reason: str


def slug(text):
    """Lowercase ASCII letters, digits and single hyphens, at most 60 characters; empty when nothing is left."""
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")[:MAX_SLUG].strip("-")


def one_line(text, n):
    return " ".join("".join(c if c.isprintable() else " " for c in text or "").split())[:n]


def upstream_repo(text):
    """`owner/repo` when the text is exactly a GitHub repository name (GitHub's own character rules), else ""."""
    name = text.strip() if isinstance(text, str) else ""
    if not REPO.fullmatch(name) or name.split("/")[1] in (".", "..") or name.endswith(".git"):
        return ""
    return name


def upstream_path(repo, folder=UPSTREAM_DIR):
    """<folder>/<owner>-<repo>.md (hq/upstreams by default) for a valid `owner/repo`, else ""."""
    name = slug(repo.replace("/", "-")) if upstream_repo(repo) else ""
    return f"{folder}/{name}.md" if name else ""


def route(assignee, title, result):
    """A `Draft` to propose, a `Rejected` to report, or None for a card that is not an outbox card."""
    if assignee not in OUTBOX or not isinstance(title, str):
        return None
    prefix, folder, persona = OUTBOX[assignee]
    upstream = assignee == "pm" and title.startswith(UPSTREAM_PREFIX)
    design = assignee == "pm" and title.startswith(DESIGN_PREFIX)
    practices = assignee == "pm" and title.startswith(PRACTICES_PREFIX)
    if upstream:
        prefix = UPSTREAM_PREFIX
    elif practices:
        prefix = PRACTICES_PREFIX
    elif design:
        prefix, folder = DESIGN_PREFIX, DESIGN_DIR
        if isinstance(result, str) and result.strip().startswith(CONTINUED):
            return None  # the card's own summary says where the work went
    elif not title.startswith(prefix):
        return None  # for example a pm `Spec:` card, whose result is issue links
    # Notes in parentheses or after a dash are commentary, not the name: "positioning (redo)" is still positioning.
    name = re.split(r"\s+[\u2013\u2014-]\s+", re.sub(r"\([^)]*\)", " ", title[len(prefix):]))[0].strip()
    words = name.split()
    if assignee == "marketing" and words and words[0].lower().strip(",.;:!") == "positioning":
        name = "positioning"  # one positioning document; launch and announce keep their name or tag
    if upstream:
        path = upstream_path(name)  # strict: an exact owner/repo or nothing, never a free-form slug
    elif practices:
        path = upstream_path(name, PRACTICES_DIR)  # the same strict owner/repo rule
    elif assignee == "pm" and name == GOALS:
        path = GOALS
    elif assignee == "marketing" and (name.split() or [""])[0].lower() not in MARKETING_KINDS:
        return Rejected(f"unknown marketing kind; use one of {', '.join(MARKETING_KINDS)}")
    else:
        path = f"{folder}/{slug(name)}.md" if slug(name) else ""
    if not SAFE_PATH.fullmatch(path):
        return Rejected("no usable name in the card title")
    content = result.strip() if isinstance(result, str) else ""
    if not content:
        return Rejected("empty result")
    if content.startswith("Blocked:"):
        return Rejected("the persona blocked it; the card says what is missing")  # never quote the content
    if len(content) > MAX_CHARS:
        return Rejected(f"result longer than {MAX_CHARS} characters")
    return Draft(path, persona, one_line(title, MAX_TITLE), content)  # propose-draft adds the final newline
