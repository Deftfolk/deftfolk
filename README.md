# Deftfolk

**A self-hosted AI team that builds your software while you are away. You set the direction. The team talks it through in front of you, builds it, checks it, and brings back only the decisions that need you.**

[![check](https://github.com/Deftfolk/deftfolk/actions/workflows/check.yml/badge.svg)](https://github.com/Deftfolk/deftfolk/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

Most AI coding tools are one agent you drive. Deftfolk is a team you manage. Thirty-one named teammates live in your Mattermost and talk to each other where you can see it. GitHub, not the model, decides what they may touch. A second harness on a different model family checks every change. Durable workflows keep the work moving while you are offline. And it all runs on your Mac, with the models you choose.

You touch the work three times: ask, approve the spec, merge.

## What it feels like

Before lunch you write one line in `#team`. The Chief of staff reads the code first, then pulls in the PM and the Product engineer. The PM asks the engineer one question, writes a spec with testable criteria, and `#decisions` asks you to approve it. You add one label in GitHub. When you come back, a pull request is waiting. A different model has reviewed it against every criterion, and `#decisions` says it is ready to merge.

This is a real `#team` thread from 2026-12-25, trimmed, on Deftfolk's own sandbox repository. The owner posted one message. Every reply came from the crew, each teammate as its own Mattermost bot:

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

**Measured live, on Deftfolk's own repositories:**

- **14 of 14** merged pull requests in an unattended trial needed no edits from the owner. Merge conflicts were rebuilt automatically by replacement runs.
- **About 37 minutes** from request to merge for one small, single-file change, with no owner action beyond ask, approve and merge. That is one data point, not a promise. Bigger changes, more questions, slower CI, a fix round or a late approval all take longer. `deftfolk outcomes` reports the real medians and spread for your own repositories.

These are early measurements on Deftfolk's own projects, not on outside users' projects.

## Why Deftfolk

No single piece below is new. The combination is the point.

**1. It can't go rogue.** Authority lives in GitHub, outside the model. Each builder works under its own GitHub App with fixed permissions and writes only through validated safe outputs. Work starts only from your `agent:ready` label, and only you merge. The coding agents run in GitHub's sandbox, never on your Mac, and a chat message never authorises anything.

**2. A team you can watch.** Thirty-one teammates, each with a name, one role and its own Mattermost bot, work in your threads. You see the Chief of staff assign, the PM question the Product engineer, and the team converge on evidence from the code. It is not one hidden agent returning a diff.

**3. It checks itself.** The builder and the reviewer use different harnesses on different model families: in the reference setup, `pi` on GLM builds and Codex on Qwen reviews. The Reviewer checks every acceptance criterion against the exact head and cannot approve. Each pull request carries an evidence table, and code, not a model, holds back a review that lacks it.

**4. It keeps working without you.** [Temporal](https://temporal.io) workflows wait, retry with backoff, rebuild conflicting pull requests and survive restarts and upgrades. They re-check your approval before every dispatch and post each decision once. You are pulled in only for decisions, with one reminder after a day and one escalation after three.

**5. You own it.** Chat, personas and workflows run on your Mac in a Podman pod. Point it at any OpenAI-compatible endpoint, including open-weight models on infrastructure you control. Personas and skills are plain files in git. MIT licensed.

## Deftfolk vs other tools

| | Coding agent you drive (Claude Code, Codex, OpenCode) | Chat-bot team products (for example Grok Team Bots) | Issue-to-PR agents (for example GitHub Copilot's coding agent) | Desktop agent workspaces (for example OpenBot) | Deftfolk |
|---|---|---|---|---|---|
| **Shape** | One agent, one session, you steer | Named bots in a hosted chat | One agent turns an assigned issue into a pull request | Your agent CLIs (Codex, Claude Code, Gemini, Hermes and others) share channels in a desktop app | A team that scopes, specs, builds and reviews |
| **Who decides what to build** | You, turn by turn | You and the bots, in chat | You write the issue | You, in chat; agents also follow up on plans unprompted | The team works it out with you; you approve the spec |
| **Who reviews** | You | You | You, plus optional automated review | You | A different harness on a different model family, then you |
| **Authority** | Usually your own credentials on your machine | The product's permissions | GitHub permissions, hosted by GitHub | Your user account on your computer; full access by default, narrower per agent if you choose | Per-agent GitHub Apps, safe outputs, your label and your merge |
| **When you're away** | Stops when the session ends | Depends on the product | Works the assigned issue in the background | Proactive follow-ups and crash-safe message queues; no approval gate | Durable workflows retry, recover and wait for you |
| **Hosting and models** | Local or vendor cloud; vendor or chosen models | Hosted | Hosted | Local desktop app or self-hosted server; each agent's own provider, or a local or OpenAI-compatible model | Self-hosted, any OpenAI-compatible model |
| **Where it is better than Deftfolk** | Faster for one task you watch; no setup | Hosted, no setup, general-purpose | Built into GitHub; almost no setup | A polished app for Mac, Windows, Linux and phones, quick to install, any agent, and more than code (browser, meetings, computer use) | Not for a single quick change you want now |

**Closest in spirit: OpenBot.** [OpenBot](https://github.com/openbot-hub/openbot) also runs a team of agents on your computer, in shared channels with task owners and delegation, and can host Hermes Agent. The difference is where authority and checking live. In OpenBot, agents work with your user account and full access by default, and its own README calls that "an explicit current product decision, not a security boundary"; you review what they do. In Deftfolk, agents never act as you: each builder holds its own GitHub App, nothing is built without your `agent:ready` label, a different model family reviews every criterion, only you merge, and Temporal carries the work through restarts and upgrades. Choose OpenBot for a general desktop workspace across many agents and personal tasks; choose Deftfolk to delegate software delivery across repositories without handing over your account.

Deftfolk does not replace your coding agent. It is the team around one, and it takes real setup: a Mac, a GitHub organization, one GitHub App per agent and a model endpoint. If you are happy with hosted models and agents that act as you, hosted tools are less work. Deftfolk builds on [Hermes Agent](https://github.com/NousResearch/hermes-agent), [GitHub Agentic Workflows](https://github.com/github/gh-aw), Temporal, Mattermost, SearXNG, Podman and restic. A longer comparison is in the [landscape](docs/landscape.md).

**Who it is for.** Builders who own software across several GitHub repositories and have more to ship than uninterrupted time to ship it, typically experienced developers who already use Claude Code, Codex or OpenCode.

## The team

Each teammate is a persistent persona with a name, one clear role, its own Mattermost bot and its own working context: a persona file, skills, tools and the history of its threads. The Chief of staff is your front door. It assigns work to the teammate who owns it and follows it to the end, but does not do that teammate's work itself.

| Group | Teammates | What they do |
|---|---|---|
| **Front door** | Chief of staff | Takes your requests, assigns them by mention, follows work through, sends the morning brief and escalates with options |
| **Product, engineering and marketing** | PM, Product engineer, CTO, Researcher, Marketing, CMO | Specs, product judgement, technical answers grounded in the code, sourced research and write-ups of what shipped |
| **Advisors** (21) | Solution architect, Security engineer, UX designer, Platform engineer, Data and AI engineer, Engineering manager, Technical writer, Product analyst, FinOps analyst, Open-source maintainer, Privacy and Legal specialists, and others | Answer questions in their field when a teammate or you mention them |
| **Case workers** (3) | Forward deployed engineer, Support engineer, Solutions engineer | Carry field and support cases in `#cases` |
| **Builders on GitHub** | Engineer, Reviewer, Release | Build approved specs as pull requests, review them independently, draft releases. Each runs in a fresh GitHub-hosted VM under its own GitHub App |

The Chief of staff and the PM keep their own memory and run scheduled jobs (the brief, the weekly review, feedback triage). The other personas hold fewer tools by design: most have no GitHub credentials, and the Researcher can only search and read the web. The full list is in [crew/hermes/profiles.json](crew/hermes/profiles.json).

## How a request flows

1. **You ask once** in `#team`, for example: "@chief-of-staff make `greet()` reject empty names in owner/tool".
2. **The Chief of staff assigns it** by mentioning the teammates who own it. They stay in your thread.
3. **Teammates consult each other** in the thread, each under its own name, with evidence from the code, until they agree.
4. **The PM writes the spec**: a GitHub issue with testable acceptance criteria. `#decisions` tells you it is ready.
5. **You approve once** by adding the `agent:ready` label in GitHub.
6. **The Engineer builds** a pull request with tests. **The Reviewer**, on a different model family, checks every criterion against evidence. Failures, conflicts and flaky runs are retried within limits.
7. **You merge** when `#decisions` says it is ready.

A morning brief lists what is ready, what needs a decision and what failed. Everything else goes to the muted `#activity` feed.

## Why Temporal?

Temporal is Deftfolk's durable clock and memory for unattended work. It runs no model, and it does not save tokens on its own.

The big token saving came from elsewhere: Deftfolk replaced an agentic delivery poller, which used about 2.4 million tokens in 28 hours, with deterministic code. That code could in principle run without Temporal. Temporal is what makes it safe to leave running for days.

| | Without Temporal (plain scripts or cron) | With Temporal |
|---|---|---|
| **Delivery state** | Rebuilt from GitHub on every run, or lost on a crash | Saved per issue at every step |
| **Dispatching a run** | A crash mid-step can start the Engineer twice or not at all | Crash-safe: each dispatch happens once |
| **Reminders and timers** | Lost on restart or upgrade | Survive restarts and upgrades |
| **Upgrading with work in flight** | Hope the new code understands the old state | Versioned code, with a replay test against recorded histories |
| **"What is this waiting on?"** | Read the logs | The Temporal UI shows each delivery and what it waits on |

Measured live: one delivery survived 13 code upgrades with no failures. The cost is about 100 MB of memory, plus discipline: every workflow change must be version-safe (see the [engineering guide](AGENTS.md)).

## Core features

### Delegated engineering with verification

- **Request to merged change.** A request becomes a spec issue, then a pull request with tests, then an independent review. You approve twice: the spec and the merge.
- **Independent review.** The Reviewer runs on a different model family from the Engineer, under its own GitHub App, and is not allowed to approve. It checks each acceptance criterion against evidence.
- **Evidence contract.** Every Engineer pull request maps each acceptance criterion to its evidence. A deterministic check holds back a review that lacks it, and tests are never relaxed to make them pass.
- **Ordering.** A spec names the paths it touches and the issues it depends on, and delivery holds an issue back until its dependencies are done. Work that does not overlap runs in parallel.
- **Clear outcomes.** "Changes requested", "not enough evidence", "review unavailable" and "no approved spec" are reported as different outcomes, each with its own retry rule and options for you.

### A team you can watch in Mattermost

- **Threads first.** A request posted in `#team` stays in its thread. You assign work by mentioning a teammate, and teammates consult each other there (teammate conversation is turned on with `DEFTFOLK_PEER_CHAT=1`).
- **An inbox, not a firehose.** `#decisions` holds only what needs you, each item with one link and what happens if you do nothing. Unanswered decisions get one reminder after a day and one escalation after three.
- **Personas and skills you own.** Personas, skills and schedules are plain files in [`crew/`](crew/README.md), versioned in git and mounted read-only from a pinned, tested release. All 31 bots are hosted by one [Hermes Agent](https://github.com/NousResearch/hermes-agent) gateway.

### You stay in control

- **GitHub holds the authority.** Branch protection, CODEOWNERS and per-persona GitHub Apps with fixed permissions. Work starts only from your `agent:ready` label, and only you merge.
- **Approval is re-checked.** Before every dispatch, the workflow re-reads your approval. The Engineer run checks it again and refuses to start if anyone else edited the spec after you approved it.
- **Least privilege.** The Temporal worker holds only the Chief of staff's key. Low-trust personas such as the Researcher hold no GitHub credentials.
- **Stop switch.** `deftfolk stop` disables the crew's workflows, cancels queued runs and stops the personas and the worker. Chat stays readable. `deftfolk resume` brings them back.
- **Spend caps.** Day and month caps per persona, metered from token counts at prices you set, are checked before each dispatch and scheduled job. They are estimates checked before work starts, not limits enforced by your provider.

### Research and upstream contribution

- **Research.** Ask a question and the Researcher searches the web through a private SearXNG instance. It labels each claim as read from a page or taken from a search snippet. The PM answers in `#decisions`, and the full brief arrives as a draft pull request in your knowledge repository.
- **Design discovery.** For a substantial or ambiguous proposal, the PM checks the premises, compares approaches including doing nothing, and drafts a design before any spec.
- **Writing.** Marketing drafts write-ups and announcements from what actually merged. All written output reaches you as `[draft]` pull requests, which you accept by merging.
- **Upstream contribution.** The PM assesses a public project's contribution rules, including its policy on AI-assisted contributions, and shortlists issues. The crew builds in a fork. `deftfolk contribute publish` then opens the upstream pull request as you, with your own login. No crew identity writes upstream.

### Reliable operations

- **Durable workflows.** [Temporal](https://temporal.io) runs delivery, the office loop, drafts, requests, reminders and upstream contributions as deterministic workflows. They survive restarts, retry with backoff, and post each decision once.
- **Recovery.** A supervisor re-queues persona work after transient failures. The Engineer and Reviewer fall back to another model in their own family when a model fails.
- **Backups.** Encrypted restic backups of Hermes, Mattermost and the Temporal database, nightly through launchd, with a tested restore.
- **Upgrades.** `deftfolk upgrade` runs the release's conformance tests before switching, then rolls back automatically on failure. A live upgrade takes about 7 minutes. Persona settings are rendered on the host and mounted read-only.
- **Measurement.** `deftfolk outcomes` reports what happened to delegated work from GitHub: merges without owner edits, owner interventions, time to merge, recoveries and review results.
- **Self-checks.** `deftfolk doctor` checks tools, configuration and credentials, and prints the fix for each problem. `deftfolk heartbeat` pings an off-machine URL while the stack is healthy.

## How it works

```mermaid
flowchart LR
    Owner((Owner))
    subgraph Mac["Your Mac: Podman pod"]
        MM["Mattermost<br/>#team, #decisions, #activity"]
        H["Hermes gateway<br/>31 persona bots + work board"]
        T["Temporal server + worker<br/>delivery, office, drafts,<br/>contributions, reminders"]
        S["SearXNG"]
    end
    subgraph GH["GitHub: your organization"]
        G["Issues, labels, pull requests<br/>branch protection, CODEOWNERS"]
        W["gh-aw on GitHub-hosted runners<br/>Engineer, Reviewer, Release"]
    end
    EP["Your OpenAI-compatible<br/>model endpoint"]
    Owner -->|asks, reads| MM
    Owner -->|"agent:ready, merge"| G
    MM <--> H
    H --> S
    T <-->|cards| H
    T -->|posts each decision once| MM
    T -->|reads state, re-checks approval| G
    T -->|dispatches| W
    W -->|PRs and reviews via safe outputs| G
    H --> EP
    W --> EP
```

Each system has one job:

| Component | Responsible for |
|---|---|
| **GitHub** | The record (issues, pull requests, reviews, runs) and the authority (who may approve, push and merge) |
| **Temporal** | The process: dispatch, retries, caps, timers, reminders and per-issue delivery state across restarts |
| **Hermes Agent** | The personas, their Mattermost bots, the work board, scheduled jobs and persona memory |
| **gh-aw** | Sandboxed Engineer, Reviewer and Release runs in fresh VMs, writing only through validated safe outputs |
| **Mattermost** | Conversation and attention. A message never approves anything |

Not everything runs on your Mac. Engineering runs on GitHub-hosted runners, and model calls go to the endpoint you configure. The Mac runs chat, the personas, Temporal, search and backups.

### Mattermost channels

| Channel | What it is for |
|---|---|
| `#team` | Ask the team and watch it work, one thread per request |
| `#decisions` | Only what needs you. Keep notifications on; empty means nothing needs you |
| `#activity` | The automatic feed of what started, opened and shipped. Muted when created |
| `#cases` | Field and support cases (turned on with `DEFTFOLK_CASES=1`) |
| `#ops` | Alerts and approval cards from the optional SRE agent ([docs/SRE.md](docs/SRE.md)) |

You can also message any persona directly. More detail: [architecture](docs/architecture.md) and [experience design](docs/experience.md).

### Agents, harnesses and models

Deftfolk does not ship its own agent loop. It combines proven agent harnesses, each in the place it fits, and lets you choose the models.

| Agent | Harness | Runs on | Model (example) | Writes through |
|---|---|---|---|---|
| The 31 personas in Mattermost (Chief of staff, PM, Product engineer, advisors, case workers) | [Hermes Agent](https://github.com/NousResearch/hermes-agent), one gateway process hosting every profile | Your Mac, in the Podman pod | GLM | Mattermost replies and board cards; the Chief of staff and PM through their own GitHub Apps |
| **Engineer**: implements an approved spec, fixes review findings, replaces a conflicting PR | `pi` coding agent in [GitHub Agentic Workflows](https://github.com/github/gh-aw) | A fresh, sandboxed GitHub-hosted runner per run | GLM, fallback Nemotron | Validated safe outputs under the Engineer's GitHub App: it opens a pull request, never merges |
| **Reviewer**: checks every criterion against the exact head | `codex` (OpenAI Codex CLI) in GitHub Agentic Workflows | A separate GitHub-hosted runner | Qwen, fallback Gemma | A review comment or a change request under the Reviewer's App: it can never approve |
| **Release & Growth**: release notes and announcement drafts | `pi` in GitHub Agentic Workflows | A GitHub-hosted runner | GLM | A draft release and a draft pull request |

Why it is split this way:

- **Independent verification.** The builder and the reviewer use different harnesses and different model families, so the review is not the builder grading itself. The Engineer's fallback never falls back to the Reviewer's model family.
- **Untrusted code stays off your Mac.** The coding agents and your repositories' code run in GitHub's sandbox, with a network allow-list and a read-only token. Every write goes through a separate job under that agent's own GitHub App, and no App can merge.
- **Durable coordination stays local.** Temporal on your Mac starts each run, waits for it, retries and recovers, and re-checks your approval on GitHub before every dispatch. No model runs inside a workflow.
- **Reliability.** Each harness has a fallback model (a failed model request is resent without restarting the agent) and retries a run that failed before producing output.

**Models.** Deftfolk is model-agnostic: point it at any OpenAI-compatible endpoint and set a model per role in your local configuration. That can be open-weight models on your own infrastructure (vLLM or Ollama on a machine you control, or a model-as-a-service endpoint on your own cluster) or a hosted API. You need at least two model families so the review is independent. See step 3 of the [install guide](docs/install.md) and [crew/models.example.json](crew/models.example.json). The Hermes personas' fallback model is declared but not yet applied.

**What it costs to run.**

- *GitHub Actions:* the Engineer, Reviewer and Release runs use GitHub-hosted runners. For public repositories the standard runners are free; for private repositories the runs use your account's included Actions minutes and are billed beyond them.
- *Models:* whatever your endpoint costs. With open-weight models on your own hardware there is no per-token bill. The spend figures and caps in `deftfolk spend` use estimated prices from `config/models.json` until you enter real ones, so treat them as usage limits.
- *Data:* repository code and prompts go to GitHub's runners and to the model endpoint you configure; nothing else leaves your Mac.

## Status and known limits

**Alpha.** The core loop runs live on Deftfolk's own repository and a sandbox repository. Known limits:

- **Thread updates.** Delivery updates for a request reach `#decisions` but not yet the owner's `#team` thread. A fix is in progress.
- **Direct message to thread.** The Chief of staff and PM can move a direct-message conversation into a `#team` thread, but in live testing the Chief of staff did not use it. A fix is in progress.
- **Evidence check.** The evidence check can wrongly flag an acceptance criterion whose evidence row lists several tests. A fix is in progress.
- **Installation.** There are no external users yet, and an install on a clean machine is untested.
- **Platform.** It runs on one Apple Silicon Mac with Podman. Kubernetes and OpenShift are future work and not built. Connected repositories must be public on GitHub Free, because branch protection is unavailable for private repositories there.
- **Waiting on GitHub.** Workflows poll GitHub every 5 minutes. Event-driven waits are being built.
- **Temporal storage.** Temporal runs as the development server. A PostgreSQL-backed setup is being built.
- **Personas.** Sales and Customer Success are deferred. All Hermes personas share one process and one model key; their separation is enforced by Hermes, not by the operating system.
- **Fallback.** The Hermes personas have no model fallback yet. The Engineer and Reviewer do.
- **Spend.** Conversations in Mattermost and work already running are not capped.

Every decision behind these is in the [decision record](docs/decisions.md). What "proven" means for each journey is in [acceptance tests](docs/acceptance.md).

## Get started

**You need:**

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
deploy/bin/deftfolk status               # crew release, pod, containers, Mattermost, board
deploy/bin/deftfolk stop | resume        # the stop switch
deploy/bin/deftfolk upgrade --latest     # test, switch to the latest release, roll back on failure
deploy/bin/deftfolk outcomes             # what happened to delegated work in the last 30 days
deploy/bin/deftfolk spend report         # estimated spend per persona against its caps
deploy/bin/deftfolk backup | restore     # encrypted backups (restic)
deploy/bin/deftfolk contribute status    # upstream contributions and what each waits on
```

`deploy/bin/deftfolk help` lists every command. The Temporal web UI (`127.0.0.1:8233`, read-only) shows every workflow and what it waits on. The Hermes dashboard (`127.0.0.1:9119`, password-protected) shows the board and sessions. Both listen only on the Mac's loopback.

## Documentation

| | |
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

Deftfolk is a personal open-source project, not a commercial product. [MIT](LICENSE).
