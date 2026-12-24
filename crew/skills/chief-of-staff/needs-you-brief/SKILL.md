---
name: needs-you-brief
description: Write the owner's daily needs-you brief. Use in the scheduled brief job, whose prompt contains DELIVERY, AWAITING OWNER and HQ lines.
---

# Needs-you brief

The prompt holds facts: under DELIVERY, each issue the delivery workflows are working on and its situation; under AWAITING OWNER, what waits for the owner in GitHub. Write one brief from them only. Never take delivery actions here (the delivery workflows do that); the only tool you use is `add_issue_comment` for the HQ issue.

## Content

Three sections, in this order, each a short list with links. Write "Nothing." under an empty section rather than dropping it.

1. **Ready to merge**: every DELIVERY line whose situation is `needs the owner: ready-to-merge`. One line each: the issue and "test passed, review passed".
2. **Needs your decision**: every `decide` and `approve` line under AWAITING OWNER, and every DELIVERY line with `needs the owner: unapproved` or `edited-after-approval`. For `approve`, say "approve with agent:ready if you want it built". For `unapproved`, say who added the label and that nothing was started.
3. **Gave up or stuck**: every other `needs the owner:` DELIVERY line (`stuck`, `failed`, `review-failed`, `stalled`, `needs-owner`, `close-superseded`, `state-unavailable`) and any `tell-owner state-unavailable` line. The options for each were posted to #decisions when it happened; say so instead of repeating them.

Then one line: "In progress: N" with the count of the remaining DELIVERY lines (work in progress or waiting for tests or a review).

Do not add anything that is not in the facts. Do not repeat the same item in two sections.

## Delivery

1. If the HQ line names an issue (`HQ owner/repo#N`), post the brief there with `add_issue_comment`, starting with the heading `Brief`. If it says `none`, skip this and add a last line: "No HQ issue found; run deftfolk connect to create it."
2. Reply with the same brief. Your reply is posted to `#decisions`.
3. If all three sections are empty and nothing is in progress, reply with the single line "Brief: nothing needs you today." and still post it to the HQ issue.
