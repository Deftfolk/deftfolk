"""Answers to what the owner asked, posted to #decisions once Product finished the card (D-145).

A script-only job (no model): it reads the board and prints one post per card Product finished:
- `Review research: <question>`: Product's own answer (the card's result) and the brief's `[draft]` pull request.
  No scores or ranked facts are added (D-167): judging a project is a persona's work. Every read is a GitHub GET, a GraphQL read query or `hermes kanban list|show`: it never writes
to GitHub or the board. Product's answer is model text that rests on web pages: it is posted as Product's reply,
with @-mentions broken, control characters dropped and its length capped.

Each card is answered once: the ids are kept in $HERMES_HOME/answers_posted.json. The first run records the cards
already done and posts nothing. A card waits up to PR_WAIT for the brief's pull request (the draft outbox opens it a
few minutes after the brief); after that it is posted without the link, and the office reports a failed draft on its
own. A board read failure prints nothing and records nothing; a failed GitHub read is named in the post.
"""
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, "..", "common"))
import pm_facts as pf  # noqa: E402
from draft_path import MAX_TITLE, one_line  # noqa: E402

REVIEW_PREFIX = "Review research: "
RESEARCH_PREFIX = "Research: "
STATE = "answers_posted.json"
PR_WAIT = 30 * 60  # seconds after the review a card waits for the brief's pull request
MAX_AGE = 2 * 24 * 3600  # older finished reviews are never posted (an upgrade must not replay history)
MAX_POSTS = 3  # per run; the rest follow on the next run
MAX_ANSWER = 2500
MAX_LINES = 30


def clean(text):
    """Product's answer as posted: printable lines, @-mentions broken (no @channel), at most MAX_LINES and MAX_ANSWER."""
    lines = ["".join(c for c in line if c.isprintable() or c == "\t").rstrip() for line in (text or "").strip().splitlines()]
    out = "\n".join(lines[:MAX_LINES]).replace("@", "@\u200b")
    if len(out) > MAX_ANSWER:
        out = out[:MAX_ANSWER].rstrip() + " …"
    if len(lines) > MAX_LINES:
        out += "\n…"
    return out


def brief_pr(hq, card_title, persona="researcher"):
    """(url, state) of the newest `[draft] <card title>` pull request the draft outbox opened for this card, or None."""
    want = "[draft] " + one_line(card_title, MAX_TITLE)
    for p in pf.gh_list(f"repos/{hq}/pulls?state=all&sort=created&direction=desc&per_page=50"):
        if p.get("title") == want and str((p.get("head") or {}).get("ref", "")).startswith(f"draft/{persona}/"):
            state = "merged" if p.get("merged_at") else p.get("state", "?")
            return p["html_url"], state
    return None


def post(card, shown, research, hq, now):
    """The post for one finished review, or None while it should still wait for the brief's pull request. `shown` is
    the card as `hermes kanban show --json` returns it: a worker that left its answer in the summary is still heard."""
    answer = (card.get("result") or "").strip() or str((shown or {}).get("latest_summary") or "").strip()
    question = one_line(card["title"][len(REVIEW_PREFIX):], 200).replace("@", "@\u200b")
    pr, link_error = None, ""
    if research:
        try:
            pr = brief_pr(hq, research["title"])
        except pf.READ_ERRORS as e:
            link_error = f" (GitHub read failed: {e if isinstance(e, RuntimeError) else type(e).__name__})"
    waited = now.timestamp() - float(card.get("completed_at") or 0)
    if research and not pr and waited < PR_WAIT:  # the outbox opens it a few minutes after the brief
        return None
    lines = [f"**Research answered:** {question}", "", clean(answer) or "Product finished the review without an answer; "
             f"read card {card['id']} on the board.", ""]
    if pr:
        lines.append(f"The brief: {pr[0]} ({pr[1]}). Merging it files the brief in hq/research/; it starts nothing.")
    else:
        lines.append("The brief's draft pull request was not found" + (link_error or "; if proposing it failed, you are "
                     "told separately") + ".")
    return "\n".join(lines)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return set(json.load(f)), False
    except (OSError, ValueError, TypeError):
        return set(), True


def save(path, ids):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(ids), f)


def main(now=None):
    now = now or datetime.now(timezone.utc)
    repos = pf.repos()
    if not repos:
        return  # nothing connected yet: no HQ repository to link
    try:
        board = pf.read(["hermes", "kanban", "list", "--json"], "board read failed")
        if not isinstance(board, list):
            raise ValueError
    except pf.READ_ERRORS:
        return  # the board is unreadable: post nothing, record nothing, try again next run
    cards = {str(c.get("id")): c for c in board if isinstance(c, dict)}
    done = sorted((c for c in cards.values() if c.get("assignee") == "pm" and c.get("status") == "done"
                   and str(c.get("title", "")).startswith(REVIEW_PREFIX)
                   and now.timestamp() - float(c.get("completed_at") or 0) < MAX_AGE),
                  key=lambda c: (float(c.get("completed_at") or 0), str(c["id"])))
    path = os.path.join(os.environ.get("HERMES_HOME") or "/tmp", STATE)
    seen, first = load(path)
    if first:  # baseline: the reviews finished before this job existed are not news
        save(path, {str(c["id"]) for c in done})
        return
    posts = []
    for card in [c for c in done if str(c["id"]) not in seen][:MAX_POSTS]:
        try:
            shown = pf.read(["hermes", "kanban", "show", "--json", str(card["id"])], "board read failed")
            parents = shown.get("parents") or []
            research = next((cards[p] for p in parents if p in cards and cards[p].get("assignee") == "researcher"
                             and str(cards[p].get("title", "")).startswith(RESEARCH_PREFIX)), None)
            text = post(card, shown, research, repos[0], now)
        except pf.READ_ERRORS:
            continue  # tried again next run
        if text:
            posts.append(text)
            seen.add(str(card["id"]))
    save(path, seen & {str(c["id"]) for c in done})  # older ones age out
    print("\n\n---\n\n".join(posts), end="\n" if posts else "")


if __name__ == "__main__":
    main()
