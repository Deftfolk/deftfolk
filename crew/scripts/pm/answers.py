"""Answers to what the owner asked, posted to #decisions once Product finished the card (D-145).

A script-only job (no model): it reads the board and prints one post per card Product finished:
- `Review research: <question>`: Product's own answer (the card's result), the brief's `[draft]` pull request and,
  for every public project Product named on its `Candidates:` line, the project's contribution facts read from GitHub
  just now (license, contribution files, sign-off files, outsider merge rate, first-review time, landable issues;
  upstream_facts.py);
- `Upstream: owner/repo`: the profile's recommendation and its `[draft]` pull request, and the owner's next step;
- `Scout: upstream issues`: Product's shortlist (the card's result). Every read is a GitHub GET, a GraphQL read query or `hermes kanban list|show`: it never writes
to GitHub or the board. Product's answer is model text that rests on web pages: it is posted as Product's reply,
with @-mentions broken, control characters dropped and its length capped.

Each card is answered once: the ids are kept in $HERMES_HOME/answers_posted.json. The first run records the cards
already done and posts nothing. A card waits up to PR_WAIT for the brief's pull request (the draft outbox opens it a
few minutes after the brief); after that it is posted without the link, and the office reports a failed draft on its
own. A board read failure prints nothing and records nothing; a failed GitHub read is named in the post.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, "..", "common"))
import pm_facts as pf  # noqa: E402
import upstream_facts as uf  # noqa: E402
from draft_path import MAX_TITLE, one_line, upstream_repo  # noqa: E402

REVIEW_PREFIX = "Review research: "
UPSTREAM_PREFIX = "Upstream: "
RESEARCH_PREFIX = "Research: "
STATE = "answers_posted.json"
PR_WAIT = 30 * 60  # seconds after the review a card waits for the brief's pull request
MAX_AGE = 2 * 24 * 3600  # older finished reviews are never posted (an upgrade must not replay history)
MAX_POSTS = 3  # per run; the rest follow on the next run
MAX_CANDIDATES = 5
MAX_ANSWER = 2500
MAX_LINES = 30
CANDIDATES = re.compile(r"(?mi)^\W*Candidates:\s*(.+)$")


def clean(text):
    """Product's answer as posted: printable lines, @-mentions broken (no @channel), at most MAX_LINES and MAX_ANSWER."""
    lines = ["".join(c for c in line if c.isprintable() or c == "\t").rstrip() for line in (text or "").strip().splitlines()]
    out = "\n".join(lines[:MAX_LINES]).replace("@", "@\u200b")
    if len(out) > MAX_ANSWER:
        out = out[:MAX_ANSWER].rstrip() + " …"
    if len(lines) > MAX_LINES:
        out += "\n…"
    return out


def candidates(answer):
    """The public projects Product named on its `Candidates: owner/repo, owner/repo` line, exact names only."""
    m = CANDIDATES.search(answer or "")
    if not m:
        return []
    names = []
    for part in re.split(r"[,;\s]+", m.group(1)):
        name = upstream_repo(part.strip("`*()[]<>.").removeprefix("https://github.com/"))
        if name and name.lower() not in {n.lower() for n in names}:
            names.append(name)
    return names[:MAX_CANDIDATES]


def facts_line(repo, now):
    """One line of contribution facts for a public project, from upstream_facts.project. Never raises."""
    try:
        lines = uf.project(repo, now)
    except pf.READ_ERRORS as e:
        return f"- {repo}: GitHub facts unavailable ({e if isinstance(e, RuntimeError) else type(e).__name__})"
    kv = {}
    for line in lines[:4]:
        kv.update(dict(re.findall(r"(\w+)=(\S+)", line)))
    issues = [line for line in lines if line.startswith("issue=")]
    good_first = sum(1 for line in issues if "good_first+" in line)
    sign = ", ".join(f"{k.upper()} file {kv[k]}" for k in ("dco", "cla") if kv.get(k, "none") != "none") or "no DCO or CLA file"
    review = kv.get("median_first_review_h", "n/a")
    review = f"{review} h" if review != "n/a" else "n/a (no outside pull requests decided)"
    moved = f" (now {kv['renamed_to']}; GitHub redirects the old name)" if kv.get("renamed_to") else ""
    resolved = int(kv.get("merged", "0")) + int(kv.get("closed_unmerged", "0"))
    return (f"- {repo}{moved}: license {kv.get('license', '?')}, last push {kv.get('pushed', '?')}"
            f"{', archived' if kv.get('archived') == 'yes' else ''}; contributing guide {kv.get('contributing', 'none')}; "
            f"{sign}; outsider pull requests in {uf.WINDOW_DAYS} days: {kv.get('merged', '?')} merged of {resolved} decided "
            f"({kv.get('merge_rate', 'n/a')}), median first maintainer review {review}; "
            f"landable open issues {kv.get('ranked', '?')} (of the top {len(issues)}, {good_first} labelled good first "
            f"issue)")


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
    names = candidates(answer)
    if names:
        lines += ["", "Read from GitHub just now (read-only; DCO and CLA count files only, a CLA checked by a bot shows "
                                 "only in the project's guide):"] + [facts_line(n, now) for n in names]
    return "\n".join(lines)


def profile_post(card, hq, now):
    """An `Upstream:` card's profile: its recommendation line, the draft pull request and the next step."""
    result = (card.get("result") or "").strip()
    name = one_line(card["title"][len(UPSTREAM_PREFIX):], 100).replace("@", "@\u200b")
    if result.startswith("Blocked:"):
        return f"**Contribution profile for {name}:** not written. {clean(one_line(result, 300))}"
    pr = brief_pr(hq, card["title"], "product")
    if not pr and now.timestamp() - float(card.get("completed_at") or 0) < PR_WAIT:
        return None
    m = re.search(r"(?mi)^\**Recommendation:?\**:?\s*(.+)$", result)
    why = result[m.end():].strip().splitlines()[:1] if m else []
    lines = [f"**Contribution profile for {name}:** " + (clean(f"{m.group(1).strip()}. {why[0] if why else ''}").strip()
                                                          if m else "no recommendation line; read the profile."),
             (f"The profile: {pr[0]} ({pr[1]})." if pr else "Its draft pull request was not found; if proposing it "
                                                            "failed, you are told separately."),
             "Your next step, if you want to contribute: merge it, then add the project's section to hq/upstreams.md with "
             "your fork and, in your own words, why you use it. Nothing is written upstream."]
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
                   and (str(c.get("title", "")).startswith((REVIEW_PREFIX, UPSTREAM_PREFIX)) or c.get("title") == uf.SCOUT_TITLE)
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
            if str(card["title"]).startswith(UPSTREAM_PREFIX):
                text = profile_post(card, repos[0], now)
            elif card["title"] == uf.SCOUT_TITLE:
                text = "**Upstream issues you asked for:**\n\n" + (clean(card.get("result")) or "Product found none.")
            else:
                text = None
            if text is not None or not str(card["title"]).startswith(REVIEW_PREFIX):
                if text:
                    posts.append(text)
                    seen.add(str(card["id"]))
                continue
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
