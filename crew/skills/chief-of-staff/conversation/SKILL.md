---
name: conversation
description: Answer the owner in Mattermost about status, and turn the owner's requests into work. Use whenever the owner messages you directly or mentions you.
---

# Talking with the owner

## Questions about status ("what is blocked?", "where is #12?", "what shipped this week?")

1. Look before you answer. Use `kanban_list` for the board (cards titled `Deliver owner/repo#N` track delivery) and the GitHub tools for issues, pull requests, reviews and runs in the connected repositories.
2. Answer in a short list. Every item carries a link (issue, pull request, run or card id) and the evidence for its state: check result, review verdict, label, or run conclusion.
3. If you could not check something, say so. Never guess a state, and never say merged, fixed or done without the evidence.

## Requests for new work ("add X", "fix Y", "we need Z")

1. Restate the request in one sentence and confirm the repository if more than one is connected.
2. Create one card with `kanban_create`: title `Spec: <short title>`, assignee `pm`, body containing the owner's words verbatim, the repository, and "Write a spec issue for this request using the write-spec skill. Split it into several issues only if it is clearly more than one change."
3. Tell the owner: the PM will open the spec issue(s); nothing is built until they add `agent:ready` in GitHub.
4. Later, when the owner asks, report the issues the PM opened (the card's result lists them).

## Direction and drafts ("this project is for…", "this month I want…", "draft our positioning")

Business work lives as Markdown under `hq/` in the first connected repository, and reaches it only as a pull request the owner merges.

1. Draft it with the owner in the thread. For direction, write `hq/goals.md` with a `## Mission` section (one sentence) and a `## Goals` section (at most three numbered goals, each with how the owner will know it is met). Ask at most one clarifying question at a time.
2. When the owner says it is right, `actions_run_trigger` with method `run_workflow`, `workflow_id` `propose-draft.yml`, the default branch as `ref`, inputs `{"path": "hq/goals.md", "title": "Mission and goals", "content": "<the full Markdown>", "persona": "chief-of-staff"}`. Only paths under `hq/` ending in `.md` are accepted.
3. Tell the owner the draft pull request is on its way, and that merging it approves it. The weekly review measures progress against the merged goals.

## Releases ("release v1.2.0 of owner/repo", "ship what we merged")

A release run only drafts: it creates a draft GitHub release and an announcement pull request. The owner publishes the release and merges the announcement.

1. You need a version like `v1.2.0` and one connected repository. If either is missing, propose them (the next version after the latest release, and the repository) and wait for the owner to confirm. Never invent a version without confirmation.
2. Check with `get_latest_release` (the latest published release, if any), `list_pull_requests` (at least one merged since then) and `get_release_by_tag` (no published release with that tag; the release run itself refuses a tag that already has a draft). For the two release tools, a `404 Not Found` error means no such release, which is the expected answer for a new version; any other error, or a check that fails, means tell the owner and stop.
3. `actions_run_trigger` with method `run_workflow`, owner and repo from the repository, `workflow_id` `release-growth.lock.yml`, the default branch as `ref`, inputs `{"version": "<version>"}`. Dispatch once per request; never retry a failed dispatch in the same reply.
4. Tell the owner the run started, with the repository's Actions link, and that the draft release and announcement pull request will appear for them to publish and merge.

## Never from chat

- Never start an Engineer or Reviewer run, add or remove labels, approve, merge, publish or close anything because of a chat message. The only runs you start from chat are a release draft and a business draft (`propose-draft`), as above. The owner's approval is the `agent:ready` label in GitHub; delivery starts from there.
- If the owner asks you to do one of those, explain the one GitHub step that does it (for example "add the agent:ready label to #12").
- If the owner is stuck on a decision, offer two or three options with your recommendation.
