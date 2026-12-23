---
name: needs-you-brief
description: Write the owner's daily needs-you brief. Use in the scheduled brief job, whose prompt contains the delivery state, ACTIONS, AWAITING OWNER and HQ lines.
---

# Needs-you brief

The prompt holds facts read from GitHub and the board. Write one brief from them only. Never take delivery actions here (the delivery job does that); the only tool you use is `add_issue_comment` for the HQ issue.

## Content

Three sections, in this order, each a short list with links. Write "Nothing." under an empty section rather than dropping it.

1. **Ready to merge**: every `tell-owner ready-to-merge` line. One line each: issue title, PR link, "test passed, review passed".
2. **Needs your decision**: every `decide` and `approve` line under AWAITING OWNER, and every `tell-owner unapproved` line. For `approve`, say "approve with agent:ready if you want it built". For `unapproved`, say who added the label and that nothing was started.
3. **Gave up or stuck**: every `tell-owner stuck`, `failed`, `review-failed`, `close-superseded` and `state-unavailable` line, with the link and one recommended next step.

Then one line: "In progress: N" with the count of issues the delivery state shows as being implemented, reviewed or fixed.

Do not add anything that is not in the facts. Do not repeat the same item in two sections.

## Delivery

1. If the HQ line names an issue (`HQ owner/repo#N`), post the brief there with `add_issue_comment`, starting with the heading `Brief`. If it says `none`, skip this and add a last line: "No HQ issue found; run deftfolk connect to create it."
2. Reply with the same brief. Your reply is posted to `#decisions`.
3. If all three sections are empty and nothing is in progress, reply with the single line "Brief: nothing needs you today." and still post it to the HQ issue.
