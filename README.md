# Deftfolk

**A self-hosted AI team for builders managing multiple products or projects.**

[![check](https://github.com/Deftfolk/deftfolk/actions/workflows/check.yml/badge.svg)](https://github.com/Deftfolk/deftfolk/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

In team chat, you can ask a question, request a research brief, plan a launch or delegate a software change. The Chief of staff coordinates the work. You can read the discussion, challenge a recommendation and decide what ships.

While you investigate a support report for one project, another is waiting on a design decision and a third needs release notes. Deftfolk keeps each request in its own thread, assigns work to named teammates and brings the decisions that need you into `#decisions`.

[See a real conversation](#a-real-team-conversation) · [Compare with a coding agent](#already-using-claude-code-or-codex) · [Check the limits](#status-and-known-limits) · [Get started](#get-started)

## What can I delegate?

These are example requests. Replace `owner/tool` with a connected repository.

| What you need | What to ask | What comes back |
|---|---|---|
| Product judgment | “Ask Product and UX whether the import screen in owner/tool needs a preview. Views only.” | A discussion in your thread. You can stop there. |
| Market research | “How do comparable tools handle failed imports? Show the sources and gaps.” | A research brief for review in your knowledge repository. |
| Product discovery | “Should owner/tool offer a preview or a way to undo an import? Include the cost of doing nothing.” | A design proposal with trade-offs. Accepting the design leaves implementation a separate decision. |
| Support and field work | “This import fails for one customer. What evidence would distinguish a configuration problem from a defect?” | With cases enabled, the team can ask for evidence, suggest a workaround or scope a change. |
| Engineering | “Make owner/tool report the row number when an import fails.” | A spec for approval, then a pull request with tests and a separate review if delivery succeeds. |
| Marketing | “Draft a launch plan for the import improvements in owner/tool v1.4.” | An audience, message, channels and dated checklist in a draft. You decide what to publish. |

### From a customer report to a decision

Suppose one customer's import fails after an upgrade. In `#cases`, the Support engineer can ask for a redacted example. If the team finds a configuration difference, a workaround may resolve the case. If the evidence points to the parser, Product can scope a fix. If the evidence is inconclusive, the next useful result is a specific question for the customer.

You can then ask Marketing for a release announcement once a fix ships. That is a separate request. The team does not automatically contact the customer or publish the announcement. The [case tests](tests/test_cases.py) exercise the different outcomes with fixtures.

## Already using Claude Code or Codex?

Keep using your coding agent for a change you want to drive directly. Claude Code already supports [agent teams](https://code.claude.com/docs/en/agent-teams), [background workflows](https://code.claude.com/docs/en/workflows) and [automated review](https://code.claude.com/docs/en/code-review). You can assemble many of these processes yourself with skills, hooks and integrations.

Deftfolk is useful when you repeatedly have to coordinate work between roles and repositories. Here is what comes configured with the project.

| Question | How Deftfolk handles it |
|---|---|
| Who owns the next step? | The Chief of staff assigns a board card to a teammate. You can follow questions and replies in the request thread. |
| What if I leave for the weekend? | Temporal stores workflow progress in PostgreSQL, waits for decisions and retries eligible failures. The host must be running for work to advance. |
| Who checks the implementation? | A separate GitHub App runs a different agent and model family to check the current commit against the approved criteria. The Reviewer can request changes but cannot approve or merge. |
| What needs my attention? | The morning brief and `#decisions` bring together pending decisions, failed work and changes ready to review. |
| Can I change models? | Choose a compatible endpoint and assign models by role. The supplied setup uses Hermes for the team, pi for engineering and Codex for review. Claude Code is not a built-in worker. |

**When it fits.** You switch between products, open-source projects or side projects across GitHub repositories. You want to see who is working on each request and what needs your input without checking every repository. You are comfortable operating a Mac, GitHub Apps and a model endpoint.

**When to skip it.** A single coding agent is simpler for a one-off change. A hosted service may suit you better if you want someone else to run the infrastructure. The current alpha assumes one human owner and uses GitHub-hosted runners for engineering.

## A real team conversation

On 25 December 2026, the owner asked for opinions in `#team` on Deftfolk's sandbox repository. Here is the shortened thread.

> **You:** @chief-of-staff please ask @pm and @product-engineer whether `greet()` in Deftfolk/deftfolk-sandbox should reject an empty name the way `farewell()` and `shout()` do. Views only for now: no card, no issue.
>
> **Chief of staff** (+17 s): I checked `src/greet.py` first. `greet("")` returns `"Hello, !"`; `farewell` and `shout` raise `ValueError("name must not be empty")`. @pm, is this a behaviour call? @product-engineer, what breaks if `greet()` starts raising?
>
> **PM** (+61 s): Yes, reject it, with the same plain check as `farewell()` and `shout()`. It is the one outlier in the README, and its tests cover only the happy path.
>
> **Product engineer** (+77 s): Nothing in the repository breaks. The only caller is the test that passes `"Ada"`; no hidden callers.
>
> **Chief of staff** (+85 s): Both agree, and it matches what I verified: add the plain empty-name check; don't copy `whisper()`'s strip-then-reject. Whether to spec it is your call.

Later that day the same request, asked as a change, became spec #62, an Engineer pull request (#64) and an independent review that passed every criterion.

### What has been measured

- In an internal trial, **14 of 14 merged pull requests** needed no owner edits. This measures edits among merged changes. It does not give the success rate across all requests.
- One small, single-file change took **about 37 minutes** from request to merge. The owner asked, approved the spec and merged. Larger changes, CI and extra review rounds can take longer.

These observations come from Deftfolk's own repositories. They tell us little about time saved on research, support or marketing. Run `deftfolk outcomes` to see delivery times, owner interventions and review results for your own repositories.

## What stays with you

| Work | What the team can do | Your decision |
|---|---|---|
| Advice and cases | Discuss, investigate and propose next steps | Decide whether to act or ask for more evidence |
| Research, design and marketing | Propose a draft pull request in your knowledge repository | Merge to accept the draft and decide where to share it |
| Software changes | Write a spec, implement approved work and review the pull request | Apply `agent:ready` to approve the spec, then review and merge the change |
| Open-source contributions | Assess an upstream project and prepare changes in a fork | Decide whether to submit the upstream pull request under your login |

A chat message cannot approve a software change. GitHub permissions, branch protection and the workflow's approval checks define what the builders can do.

## The team

You can reach 31 named AI teammates in chat. Each has a role, a set of tools and a persona file. Ask the Chief of staff to coordinate a request, or mention a specialist directly for a second opinion. The three GitHub roles below run separately from the chat team.

| Group | Teammates | What they do |
|---|---|---|
| **Front door** | Chief of staff | Takes your requests, assigns work through board cards, follows work through, sends the morning brief and escalates with options |
| **Product, engineering and marketing** | PM, Product engineer, CTO, Researcher, Marketing, CMO | Specs, product judgement, technical answers grounded in the code, sourced research and write-ups of what shipped |
| **Advisors** (21) | Solution architect, Security engineer, UX designer, Platform engineer, Data and AI engineer, Engineering manager, Technical writer, Product analyst, FinOps analyst, Open-source maintainer, Privacy and Legal specialists, and others | Answer questions in their field when a teammate or you mention them |
| **Case workers** (3) | Forward deployed engineer, Support engineer, Solutions engineer | Handle optional field and support cases in `#cases` |
| **Builders on GitHub** | Engineer, Reviewer, Release | Build approved specs as pull requests, review them independently, draft releases. Each runs in a fresh GitHub-hosted VM under its own GitHub App |

The Chief of staff and the PM keep their own memory and run scheduled jobs (the brief, the weekly review, feedback triage). The other personas hold fewer tools by design: most have no GitHub credentials, and the Researcher can only search and read the web. The full list is in [crew/hermes/profiles.json](crew/hermes/profiles.json).

### How teammates work together

- **Conversation.** In `#team`, mentions invite a reply. Set `DEFTFOLK_PEER_CHAT=1` for teammates to ask each other questions in the thread.
- **Assignment.** The Chief of staff creates a board card and names the teammate responsible in the thread. The card starts the work.
- **Research.** Product can ask the Researcher to search through SearXNG. The brief distinguishes material read on a page from information found only in a search snippet.
- **Drafts.** Completed research, design and marketing drafts go through a workflow that proposes a `[draft]` pull request for your review.
- **Cases.** Set `DEFTFOLK_CASES=1` to enable field and support work in `#cases`.
- **Skills.** The [crew pack](crew/README.md) keeps personas, skills and schedules in version control. Persona instructions and skills are mounted read-only. Changes go through pull requests.

### How an approved change reaches you

1. Product writes a GitHub issue with acceptance criteria. You review it and add `agent:ready` when satisfied.
2. The workflow checks dependencies, overlapping paths and approval before dispatch. The Engineer checks approval again and can refuse a spec edited after approval.
3. The Engineer opens a pull request with tests and a table mapping criteria to evidence. A deterministic check can hold back a review when evidence is missing or malformed.
4. The Reviewer checks the exact commit using a different model family. This gives you a second assessment. Both models can still miss the same defect.
5. The workflow distinguishes missing evidence, requested changes and unavailable reviews. It retries eligible failures within limits and reports decisions in `#decisions`. You decide whether to merge.

For an **upstream contribution**, name the public project. The Open-source Maintainer is instructed to check contribution rules, the current default branch and changes since the report before recommending an issue. The crew builds in a fork. You run `deftfolk contribute publish` to open the upstream pull request with your login.

### Controls and spending

- **Least privilege.** The Temporal worker holds only the Chief of staff's key. Low-trust personas such as the Researcher hold no GitHub credentials.
- **Stop switch.** `deftfolk stop` disables the crew's workflows, cancels queued runs and stops the personas and the worker. Chat stays readable. `deftfolk resume` brings them back.
- **Spend caps.** Day and month caps per persona, metered from token counts at prices you set, are checked before each dispatch and scheduled job. They are estimates checked before work starts, not limits enforced by your provider.

## Why Temporal?

A review can arrive hours after the Engineer finishes. An approval may take days. [Temporal](https://temporal.io) records progress in PostgreSQL so the worker can resume after a restart. It coordinates delivery, requests, drafts, cases, reminders and upstream contributions. Model calls happen outside workflow code.

| Situation | How the workflow responds |
|---|---|
| A worker restarts | Replays recorded history and resumes pending work |
| A dispatch result is uncertain | Checks GitHub for existing runs before deciding whether to retry |
| A decision waits | Schedules a reminder after a day and an escalation after three for eligible decisions |
| A notification is retried | Checks for a matching post to reduce duplicates |
| Workflow code changes | Uses versioned behavior and [replay tests](tests/test_process.py) against recorded histories |

An early delivery survived 13 code upgrades. An earlier model-driven poller used about 2.4 million tokens in 28 hours. Replacing polling with deterministic code reduced that overhead. Temporal provides recovery and timers.

The [PostgreSQL guide](docs/temporal.md) covers backups, rollback and migration from the old SQLite development server. Migration reconstructs open work and loses some state, including timer positions and retry counts.

### Operating the team

- **Recovery.** A supervisor can requeue work after transient persona failures. The Engineer and Reviewer have separate fallback models.
- **Backups.** Nightly restic backups include Hermes, team chat and the Temporal databases. The PostgreSQL backup uses database dumps.
- **Upgrades.** `deftfolk upgrade` runs the release's conformance tests before switching and can roll back on failure.
- **Measurement.** `deftfolk outcomes` reports what happened to delegated work from GitHub: merges without owner edits, owner interventions, time to merge, recoveries and review results.
- **Self-checks.** `deftfolk doctor` checks tools, configuration and credentials, and prints the fix for each problem. `deftfolk heartbeat` pings an off-machine URL while the stack is healthy.

## How it works

```mermaid
flowchart LR
    Owner((Owner))
    subgraph Mac["Your Mac: Podman pod"]
        Chat["Team chat #team, #decisions, #activity"]
        H["Hermes gateway 31 persona bots + work board"]
        T["Temporal server + worker delivery, office, drafts, contributions, reminders"]
        S["SearXNG"]
    end
    subgraph GH["GitHub: your organization"]
        G["Issues, labels, pull requests branch protection, CODEOWNERS"]
        W["gh-aw on GitHub-hosted runners Engineer, Reviewer, Release"]
    end
    EP["Your OpenAI-compatible model endpoint"]
    Owner -->|asks, reads| Chat
    Owner -->|"agent:ready, merge"| G
    Chat <--> H
    H --> S
    T <-->|cards| H
    T -->|posts decisions| Chat
    T -->|reads state, re-checks approval| G
    T -->|dispatches| W
    W -->|PRs and reviews via safe outputs| G
    H --> EP
    W --> EP
```

### Where work runs

| Component | Responsible for |
|---|---|
| **GitHub** | The record (issues, pull requests, reviews, runs) and the authority (who may approve, push and merge) |
| **Temporal** | The process: dispatch, retries, caps, timers, reminders and per-issue delivery state across restarts |
| **Hermes Agent** | The personas, their chat bots, the work board, scheduled jobs and persona memory |
| **gh-aw** | Sandboxed Engineer, Reviewer and Release runs in fresh VMs, writing only through validated safe outputs |
| **Team chat** | Shared channels, request threads, direct messages and decision alerts |

Engineering runs on GitHub-hosted runners, and model calls go to the endpoint you configure. The Mac runs chat, the personas, Temporal, search and backups.

### Team chat channels

| Channel | What it is for |
|---|---|
| `#team` | Ask the team and watch it work, one thread per request |
| `#decisions` | Decisions, reminders and escalations for the owner |
| `#activity` | The automatic feed of what started, opened and shipped. Muted when created |
| `#cases` | Field and support cases (turned on with `DEFTFOLK_CASES=1`) |
| `#ops` | Alerts and approval cards from the optional SRE agent ([docs/SRE.md](docs/SRE.md)) |

You can also message any persona directly. More detail: [architecture](docs/architecture.md) and [experience design](docs/experience.md).

### Agents, harnesses and models

| Agent | Harness | Runs on | Model (example) | Writes through |
|---|---|---|---|---|
| The 31 personas in team chat (Chief of staff, PM, Product engineer, advisors, case workers) | [Hermes Agent](https://github.com/NousResearch/hermes-agent), one gateway process hosting every profile | Your Mac, in the Podman pod | GLM | Chat replies and board cards; the Chief of staff and PM through their own GitHub Apps |
| **Engineer**: implements an approved spec, fixes review findings, replaces a conflicting PR | `pi` coding agent in [GitHub Agentic Workflows](https://github.com/github/gh-aw) | A fresh, sandboxed GitHub-hosted runner per run | GLM, fallback Nemotron | Validated safe outputs under the Engineer's GitHub App: it opens a pull request, never merges |
| **Reviewer**: checks every criterion against the exact head | `codex` (OpenAI Codex CLI) in GitHub Agentic Workflows | A separate GitHub-hosted runner | Qwen, fallback Gemma | A review comment or a change request under the Reviewer's App: it can never approve |
| **Release & Growth**: release notes and announcement drafts | `pi` in GitHub Agentic Workflows | A GitHub-hosted runner | GLM | A draft release and a draft pull request |

**Model choice.** Configure an OpenAI-compatible endpoint and select models by role. This can be a hosted API or your own vLLM or Ollama deployment. Engineering runners need access to their configured endpoint. Use separate model families for implementation and review, including their fallback choices. See the [model configuration](crew/models.example.json) and [install guide](docs/install.md).

**Permissions.** Coding jobs run on GitHub-hosted runners with a read-only token and network restrictions. A separate job validates proposed writes and uses the agent's GitHub App. The owner retains merge authority.

### Cost and data flow

- **GitHub Actions.** Budget for runner minutes according to your GitHub plan and repository visibility.
- **Models.** Hosted providers charge according to your agreement. Self-hosting adds hardware and operating costs. Replace the example prices in `config/models.json` before relying on spend estimates.
- **Data.** Code and prompts can reach GitHub runners and configured model endpoints. Web research sends queries outside the pod. Backups and health checks can also use external services. See the [threat model](docs/threat-model.md).

## Status and known limits

**Alpha for one owner.** The team has exercised software delivery on its own repositories. A fresh installation on an independent user's machine remains unverified.

- **Deployment.** The supported setup uses Podman on one Apple Silicon Mac. Kubernetes and OpenShift deployments are outside this release. Connected repositories need branch protection.
- **Availability.** The chat service and Temporal share a PostgreSQL instance. A host or database outage can interrupt both. The workflows poll GitHub at five-minute intervals.
- **Chat and review.** Fixes for thread updates, direct-message handoffs and evidence rows with multiple tests have offline coverage. Check GitHub and `#decisions` if a thread update is missing. Duplicate specs remain possible.
- **Upstream feedback.** Large reviews can exceed the card size or feedback history limits. Check the original PR for omitted comments and failed checks before submitting a revision.
- **Personas.** Advisors give recommendations. Sales and Customer Success workflows are deferred. Hermes profiles share one process and model key. The configuration declares a fallback for Hermes, but you should only rely on fallback for the Engineer and Reviewer.
- **Spend.** Caps apply before eligible work starts. They do not cover chat conversations or interrupt work already running.

See the [decision record](docs/decisions.md) for implementation history and [acceptance tests](docs/acceptance.md) for evidence by workflow.

## Get started

### Prerequisites

- an Apple Silicon Mac (32 GB memory, 512 GB storage, ideally always on) with Homebrew, Podman, git, the GitHub CLI and Tailscale;
- a GitHub organization you own, where you create one GitHub App per agent identity;
- an OpenAI-compatible model endpoint with at least two model families, so the review is independent.

**Install.** Follow the [install guide](docs/install.md). It stops at every step that needs you: GitHub Apps, credentials, the backup bucket and connecting a repository. Run `deploy/bin/deftfolk doctor` at any point; it changes nothing, prints the fix for each missing piece and names the next command. You can also give the [bring-up guide](.claude/skills/deftfolk-bringup/SKILL.md) to a coding agent and ask it to install Deftfolk; it stops at the same checkpoints.

**First outcome.** Connect a public repository that has an `AGENTS.md` and a passing CI job named `test`:

```sh
deploy/bin/deftfolk plan OWNER/REPO      # preview labels, workflows and protection; changes nothing
deploy/bin/deftfolk connect OWNER/REPO   # apply
deploy/bin/deftfolk check OWNER/REPO     # must exit 0
```

Then ask for a small change in `#team`. Step 10 of the install guide walks through it with what you should see at each step.

### Day-to-day commands

```sh
deploy/bin/deftfolk doctor               # preflight: tools, config, credentials and the next step
deploy/bin/deftfolk status               # crew release, pod, containers, chat, board
deploy/bin/deftfolk stop                 # pause the crew\ndeploy/bin/deftfolk resume               # resume the crew
deploy/bin/deftfolk upgrade --latest     # test, switch to the latest release, roll back on failure
deploy/bin/deftfolk outcomes             # what happened to delegated work in the last 30 days
deploy/bin/deftfolk spend report         # estimated spend per persona against its caps
deploy/bin/deftfolk backup               # encrypted backup (restic)
deploy/bin/deftfolk contribute status    # upstream contributions and what each waits on
```

`deploy/bin/deftfolk help` lists every command. The office view (`127.0.0.1:8233`, read-only) shows every workflow and what it waits on. The Hermes dashboard (`127.0.0.1:9119`, password-protected) shows the board and sessions. Both listen only on the Mac's loopback.

## Documentation

| Topic | Guide |
|---|---|
| What it is and why | [Product definition](docs/product.md) |
| What using it is like | [Experience design](docs/experience.md) |
| How it works | [Architecture](docs/architecture.md) · [Crew pack](crew/README.md) |
| Install and recover | [Install guide](docs/install.md) · [Bring-up guide](.claude/skills/deftfolk-bringup/SKILL.md) |
| How it stays safe | [Threat model](docs/threat-model.md) · [Security policy](SECURITY.md) |
| What "proven" means | [Acceptance tests](docs/acceptance.md) · [Validation kit](docs/validation.md) |
| Optional operations agent | [SRE agent on sre-core](docs/SRE.md), [OpenShell for a sandboxed Hermes](docs/OPENSHELL.md) |
| Every decision and why | [Decision record](docs/decisions.md) |
| Prior art | [Landscape](docs/landscape.md) |

## Contributing and license

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [engineering guide](AGENTS.md) first. Changes to `crew/` or `deploy/` must keep `make check` passing. Report security issues through [SECURITY.md](SECURITY.md).

Deftfolk is a personal open-source project released under the [MIT license](LICENSE).
