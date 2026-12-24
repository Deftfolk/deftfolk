---
name: needs-you-brief
description: Write the owner's daily needs-you brief. Use in the scheduled brief job, whose prompt contains DELIVERY, AWAITING OWNER, HQ and SPEND lines.
---

# Needs-you brief

The prompt holds facts: under DELIVERY, each issue the delivery workflows are working on and its situation; under AWAITING OWNER, what waits for the owner in GitHub. Write one brief from them only. Never take delivery actions here (the delivery workflows do that); the only tool you use is `add_issue_comment` for the HQ issue.

## Content

Four sections, in this order, each a short list with links. Write "Nothing." under an empty section rather than dropping it.

1. **Ready to merge**: every DELIVERY line whose situation is `needs the owner: ready-to-merge`. One line each: the issue and "test passed, review passed".
2. **Needs your decision**: every `decide` and `approve` line under AWAITING OWNER, every DELIVERY line with `needs the owner: unapproved` or `edited-after-approval`, and every `spend-over` line under SPEND. For `approve`, say "approve with agent:ready if you want it built". For `unapproved`, say who added the label and that nothing was started. For `spend-over`, say which persona is held, the window, spent against cap, and when it resets, then offer its options in order: `raise-cap` (raise the cap in `config/spend.json`; it takes effect at the next spend check), `wait-reset` (it resumes by itself at the reset time), `stop` (`deftfolk stop`).
3. **Gave up or stuck**: every other `needs the owner:` DELIVERY line (`stuck`, `failed`, `review-failed`, `review-insufficient`, `review-unavailable`, `review-no-spec`, `stalled`, `needs-owner`, `close-superseded`, `state-unavailable`) and any `tell-owner state-unavailable` line. The options for each were posted to #decisions when it happened; say so instead of repeating them. Name the review situations as they are, never as a failed review: `review-insufficient` "the Reviewer could not verify it, also after a retry", `review-unavailable` "the Reviewer ran but posted no review", `review-no-spec` "the Reviewer could not confirm the approved spec; re-approve or fix the spec".
4. **Spend**: one line per `spend` line under SPEND: persona, today and this month against their caps in USD. Mark `state=warn` as "near its cap" and `state=unavailable` as "held: spend unavailable" with the reason (usually a model with no price in `config/models.json`). If the SPEND line itself says `unavailable`, write that one line: every persona is held until it is fixed. Never turn `unavailable` into zero.

Then one line: "In progress: N" with the count of the remaining DELIVERY lines (work in progress or waiting for tests or a review).

Do not add anything that is not in the facts. Do not repeat the same item in two sections.

## Delivery

1. If the HQ line names an issue (`HQ owner/repo#N`), post the brief there with `add_issue_comment`, starting with the heading `Brief`. If it says `none`, skip this and add a last line: "No HQ issue found; run deftfolk connect to create it."
2. Reply with the same brief. Your reply is posted to `#decisions`.
3. If the first three sections are empty, nothing is in progress and every spend line is `state=ok`, reply with the single line "Brief: nothing needs you today." and still post it to the HQ issue.

## Decide, don't report

Before anything reaches the owner, keep it only if both are true: the owner would act differently knowing it, or would ask for it if it were left out. Make the call yourself where you can (with your recommendation first) instead of handing over everything you found. Links and evidence stay one click away; they are not the message.
