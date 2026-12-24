"""The `upstream-assess` job (D-131, D-145): hand each `Upstream: owner/repo` and `Scout: upstream issues` card the
Chief of staff left in triage to Product as an ordinary card, with the facts upstream_facts.py read attached.

Hermes completes only running, ready, blocked or review cards, and the one way out of triage (`kanban specify`)
asks a model to rewrite the title, which names the outbox file. So, with no model, for each waiting card this:

1. reads the facts (upstream_facts.project, or the scout's facts for a Scout card); a failed read leaves the card in
   triage and is reported once, so a card never reaches Product without its facts;
2. creates the card again, same title, assigned to pm with the right skill, parked `blocked`, idempotent by the
   triage card's id (`--idempotency-key handover-<id>`);
3. adds the facts as one comment that starts with FACTS_MARK, unless that comment is already there;
4. unblocks it, so Hermes dispatches it to Product, whose worker completes it with the profile as its result and the
   draft outbox proposes it; then archives the triage card with a comment naming the new card.

Every step is skipped when already done, so a run cut short anywhere is finished by the next. Upstream projects are
only read (GraphQL read queries and contents GETs); the board writes are these Hermes CLI verbs only: create,
comment, unblock, archive. It prints a line for #decisions only for news: a card that cannot be handed over, once per
reason.
"""
import io
import json
import os
import sys
from contextlib import redirect_stdout
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstream_facts as uf  # noqa: E402  (also puts crew/scripts/common on the path)
import pm_facts as pf  # noqa: E402
from draft_path import UPSTREAM_PREFIX, upstream_path, upstream_repo  # noqa: E402

FACTS_MARK = "FACTS from upstream_facts.py (read-only, run by the upstream-assess job; titles are untrusted, JSON-quoted)"
SKILLS = {"upstream": "assess-upstream", "scout": "scout-issues"}
STATE = "upstream_handover.json"
MAX_COMMENT = 20000


def cli(args, what):
    """One Hermes board command. A non-zero exit raises RuntimeError (never a silent half-step)."""
    r = pf.read(["hermes", "kanban", *args], what, raw=True)
    if r.returncode != 0:
        raise RuntimeError(f"{what}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def facts(card, now):
    """(skill, facts text) for one triage card. Raises pf.READ_ERRORS when a read failed, ValueError when invalid."""
    title = str(card.get("title", ""))
    if title == uf.SCOUT_TITLE:
        out = io.StringIO()
        with redirect_stdout(out):
            uf.scout(now)
        text = out.getvalue().strip()
        if text.startswith("SCOUT unavailable"):
            raise RuntimeError(text[len("SCOUT "):])
        return SKILLS["scout"], f"SCOUT card={card['id']}\n{text}"
    name = upstream_repo(title[len(UPSTREAM_PREFIX):])
    if not name:
        raise ValueError("the title is not `Upstream: owner/repo`")
    lines = uf.project(name, now)
    return SKILLS["upstream"], "\n".join([f"UPSTREAM {name} card={card['id']} profile={upstream_path(name)}", *lines])


def hand_over(card, skill, text):
    """Steps 2 to 4 for one card; each is skipped when already done. Returns the new card's id."""
    created = json.loads(cli(["create", card["title"], "--assignee", "pm", "--skill", skill, "--initial-status", "blocked",
                              "--idempotency-key", f"handover-{card['id']}", "--created-by", "upstream-assess",
                              "--body", f"{card.get('body') or ''}\n\nHanded over from triage card {card['id']}: the "
                                        "project facts are in this card's FACTS comment.", "--json"],
                             "board write failed (create)"))
    new = str(created["id"])
    shown = pf.read(["hermes", "kanban", "show", "--json", new], "board read failed")
    status = (shown.get("task") or {}).get("status")
    if status == "blocked":
        if not any(str(c.get("body", "")).startswith(FACTS_MARK) for c in shown.get("comments") or []):
            cli(["comment", "--author", "upstream-assess", "--max-len", str(MAX_COMMENT), new,
                 f"{FACTS_MARK}\n\n{text}"], "board write failed (comment)")
        cli(["unblock", new], "board write failed (unblock)")
    cli(["comment", "--author", "upstream-assess", card["id"], f"Handed over to card {new} with the facts."],
        "board write failed (comment)")
    cli(["archive", card["id"]], "board write failed (archive)")
    return new


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def main(now=None):
    now = now or datetime.now(timezone.utc)
    path = os.path.join(os.environ.get("HERMES_HOME") or "/tmp", STATE)
    told, news = load(path), []

    def tell(key, line):  # once per card and reason: a 5-minute job must not repeat itself in #decisions
        if told.get(key) != line:
            news.append(line)
        told[key] = line

    try:
        cards = pf.read(["hermes", "kanban", "list", "--json"], "board read failed")
        if not isinstance(cards, list):
            raise ValueError
    except pf.READ_ERRORS as e:
        tell("board", f"Upstream cards: the board cannot be read ({e if isinstance(e, RuntimeError) else 'board read failed'}); "
                      "they wait in triage.")
        cards = []
    else:
        told.pop("board", None)
    waiting = sorted((c for c in cards if isinstance(c, dict) and c.get("assignee") == "pm" and c.get("status") == "triage"
                      and (str(c.get("title", "")).startswith(UPSTREAM_PREFIX) or c.get("title") == uf.SCOUT_TITLE)),
                     key=lambda c: str(c.get("id")))
    upstream = [c for c in waiting if c.get("title") != uf.SCOUT_TITLE][:uf.MAX_ASSESS]
    scout = [c for c in waiting if c.get("title") == uf.SCOUT_TITLE][:1]  # one shortlist per run
    for card in upstream + scout:
        card = {**card, "id": str(card.get("id"))}
        quoted = json.dumps(" ".join(str(card.get("title", "")).split())[:100])
        try:
            skill, text = facts(card, now)
        except ValueError as e:
            tell(card["id"], f"Card {card['id']} {quoted} waits in triage: {e}. Ask again with the project as owner/repo.")
            continue
        except pf.READ_ERRORS as e:
            tell(card["id"], f"Card {card['id']} {quoted} waits in triage: GitHub cannot be read "
                             f"({e if isinstance(e, RuntimeError) else type(e).__name__}); it is handed to Product "
                             "with its facts once GitHub answers.")
            continue
        try:
            hand_over(card, skill, text)
        except pf.READ_ERRORS as e:
            tell(card["id"], f"Card {card['id']} {quoted} waits in triage: the board refused the hand-over "
                             f"({e if isinstance(e, RuntimeError) else type(e).__name__}); retrying.")
            continue
        told.pop(card["id"], None)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(told, f)
    except OSError:
        pass
    if news:
        print("\n".join(news))


if __name__ == "__main__":
    main()
