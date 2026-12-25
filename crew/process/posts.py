"""Owner posts (D-114, D-120): one shape, fixed options. Pure; the activities send what `render` returns."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/chief-of-staff"))
import activity_feed  # noqa: E402
from rules import COMMAND  # noqa: E402

# J7, D-120: what the owner can do about stuck work, recommended first, each with its one GitHub step.
OPTIONS = {
    "stuck conflict": ("retry", "take-over", "close"),
    "stuck test-failed": ("retry", "take-over", "split"),
    "stuck changes-requested": ("edit-spec", "take-over", "retry"),
    "failed": ("split", "retry", "close"),
    "review-failed": ("review-yourself", "retry", "close"),
    "review-insufficient": ("review-yourself", "retry", "close"),  # D-137
    "review-unavailable": ("retry", "check-actions", "review-yourself"),
    "review-no-spec": ("reapprove", "fix-spec"),
    "needs-owner": ("edit-spec", "split", "close"),
    "stalled": ("check-actions", "check-app", "pause"),
    "card-stuck": ("retry-card", "check-endpoint", "drop-card"),
    "draft-failed": ("check-propose", "propose-yourself"),
    "dependency-cycle": ("fix-depends", "keep-order"),  # D-147
    "dependency-missing": ("fix-depends", "keep-order"),
    "dependency-unreadable": ("fix-depends", "keep-order"),
}
SAY = {
    "retry": "Try again with fresh attempts: remove `agent:ready` from the issue and add it again.",
    "edit-spec": "Make the criteria clearer or smaller: edit the acceptance criteria in the issue, then remove and add `agent:ready` again.",
    "split": "Build it in smaller parts: close the issue and ask me to spec it as two or three smaller issues.",
    "take-over": "Finish it yourself: push a fix to the pull request branch; I pick up the new commit.",
    "review-yourself": "Check it yourself: read the pull request against the criteria and merge it if they are met.",
    "close": "Drop it: close the issue (and the pull request, if there is one).",
    "check-actions": "Open the repository's Actions tab and check that the Engineer and Reviewer workflows are enabled and runs start.",
    "check-app": "Check that the crew's GitHub Apps are still installed on the repository with their permissions.",
    "retry-card": "Try again: unblock the card on the board, or ask me to.",
    "check-endpoint": "Check that the model endpoint answers and the persona's spend cap allows work, then unblock the card.",
    "drop-card": "Drop it: archive the card on the board.",
    "check-propose": "Open the run's log, and check that the Propose draft workflow is enabled and the Release App is installed.",
    "propose-yourself": "Propose it yourself: open a pull request adding the card's result as the file named above.",
    "reapprove": "If the issue is as you want it: remove `agent:ready` and add it again yourself; the review runs again.",
    "fix-spec": "If the issue changed or is not what you approved: correct it, then remove and add `agent:ready` again.",
    "pause": "Pause delivery: remove `agent:ready` from the waiting issues until this is fixed.",
    "fix-depends": "Correct the order: edit the issue's `## Depends on` section to list only `#N`, `owner/repo#N` or `none`; "
                   "the next poll reads it.",
    "keep-order": "Leave it: delivery goes on as described above, and issues that change the same files still run one at a time.",
}
WAITS = "Nothing retries until you choose."
# One shape (D-114): why it needs the owner, which link, what happens if they do nothing.
WHY = {
    "ready-to-merge": ("ready to merge: the tests and the review passed.", "pr_url", "It waits for your merge."),
    # D-152: the earlier ready-to-merge post is stale; nothing to choose, so no options and no reminder
    "ready-withdrawn": ("no longer ready to merge: the pull request changed after the review (from {old_head} to {head}), "
                        "so the earlier ready-to-merge post no longer applies and the new commit is reviewed again.",
                        "pr_url", "Wait for a new ready-to-merge post before merging."),
    "spec-ready": ("spec ready for your approval. Add `agent:ready` to build.", "url", "Nothing starts until you do."),
    "unapproved": ("`agent:ready` was added by {labelled_by}, not you, so nothing was started.", "url",
                   "Nothing starts until you add the label yourself."),
    "edited-after-approval": ("{edited_by} changed the issue after you approved it. Check it and add `agent:ready` again.",
                              "url", "Nothing starts until you do."),
    "needs-owner": ("the Engineer marked the criteria unclear.", "url", WAITS),
    "stuck conflict": ("the pull request still conflicts after {fix_runs} fix rounds.", "pr_url", WAITS),
    "stuck test-failed": ("{fix_runs} fix rounds did not make the tests pass.", "pr_url", WAITS),
    "stuck changes-requested": ("{fix_runs} fix rounds did not satisfy the Reviewer.", "pr_url", WAITS),
    "failed": ("the Engineer ran {runs} times without opening a pull request.", "last_run", WAITS),
    "review-failed": ("the review run failed {attempts} times.", "last_run", WAITS),
    # D-137: why a review did not decide, told apart; the reason is the Reviewer's own words, quoted and short
    "review-insufficient": ("the Reviewer could not verify the change, also after one retry: \"{stated}\".", "last_run", WAITS),
    "review-unavailable": ("the Reviewer ran {attempts} times on this commit without posting a review.", "last_run", WAITS),
    "review-no-spec": ("the Reviewer could not confirm the spec you approved: \"{stated}\". This is usually an edit "
                       "after approval or a missing `agent:ready`.", "pr_url", WAITS),
    "stalled": ("a {pending} dispatch started no run for 2 hours.", "url", WAITS),
    "close-superseded": ("an old pull request could not be closed after it was replaced. Close it.", "prs", "Both stay open."),
    "state-unavailable": ("GitHub cannot be read right now, so delivery is paused.", None, "It resumes on its own when GitHub answers."),
    "budget": ("the {persona} spend cap is reached, or its spend is unavailable, so nothing was dispatched.", "url",
               "It waits until the budget allows it; raise the cap to continue sooner."),
    "draft-pr": ("a draft is waiting for your review.", "pr_url", "Nothing is published until you merge it."),
    "card-stuck": ("the {persona} card {card} failed {attempts} more times after being re-queued.", None,
                   "It stays blocked until you choose."),
    "ready-to-propose": ("passed review, and Product explained it on the pull request: read that first. Then propose it "
                         "upstream from your Mac, as you:", "pr_url", "Nothing reaches the upstream project until you run it."),
    "upstream-feedback": ("maintainers left feedback on your upstream pull request. Product is turning it into a fix spec "
                          "for you to approve and draft replies for you to post.", "pr_url",
                          "The maintainers wait on you; nothing is posted upstream unless you run the commands."),
    "contribution-closed": ("your upstream pull request was {outcome}.", "pr_url", "The crew's part is finished."),
    "draft-rejected": ("this card's draft was not proposed: {reason}.", None,
                       "No draft pull request is opened; ask the persona to redo the card."),
    "draft-failed": ("the draft for {path} was not proposed: the propose-draft run {why}.",
                     "last_run", "No draft pull request is open, and nothing retries until you choose."),
    # D-147: ordering never waits forever; what it cannot follow is said once and not waited for
    "dependency-cycle": ("the Depends on sections form a cycle ({cycle}), so {first} goes first and the others wait for it.",
                         "url", "Delivery goes on in that order."),
    "dependency-missing": ("the dependency {missing} was not found or cannot be read, so it is not waited for.", "url",
                           "Delivery goes on without it."),
    "dependency-unreadable": ("{count} entries under Depends on are not `#N`, `owner/repo#N` or `none`, so they are ignored.",
                              "url", "Delivery goes on without them."),
}


SHORT = 40  # titles, refs and states: one short quoted line each
# Free text the crew or a review wrote gets more room, still one quoted line: a review's stated reason (D-137), dependency cycles and missing references (D-147), and a
# draft's rejection reason (D-150; at 40 characters the owner read "use one of posit"). Cut text ends in "…".
LONG = {"stated": 120, "reason": 120, "cycle": 120, "missing": 120}  # D-137, D-147, D-150


def field(value, limit):
    """One field as shown: whitespace folded, cut at `limit` characters with "…" when longer, then quoted and
    escaped by `activity_feed.shown` (D-122), without its quotes."""
    text = " ".join(str(value).split())
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return activity_feed.shown(text, limit)[1:-1]


def render(m):
    """One owner post. Titles are untrusted: quoted, Markdown escaped, mentions broken (D-122)."""
    why, link, then = WHY[m["situation"]]
    title = m.get("title") or ""
    try:
        title = json.loads(title) if title.startswith('"') else title
    except ValueError:
        pass
    what = activity_feed.shown(title) if title else f"{m.get('repo', 'delivery')}#{m.get('issue', '')}".rstrip("#")
    fields = {k: field(v, LONG.get(k, SHORT)) for k, v in m.items() if isinstance(v, (str, int))}
    url = m.get(link) if link else None
    url = ", ".join(url) if isinstance(url, list) else url
    command = m.get("command") or ""
    if command and COMMAND.match(command):  # D-132: built from config and validated refs only, so shown as code
        url = f"{url} `{command}`" if url else f"`{command}`"
    reminder = f"{m['reminder']}, waiting {m['waited']}: " if m.get("reminder") else ""  # V2; same post, no new options
    lines = [reminder + " ".join(x for x in (f"{what}:", why.format_map(Default(fields)), url, then) if x)]
    for i, option in enumerate(OPTIONS.get(m["situation"], ()), 1):
        lines.append(f"{i}. {'(recommended) ' if i == 1 else ''}{SAY[option]}")
    return "\n".join(lines)


class Default(dict):
    def __missing__(self, key):
        return "?"
