# Deftfolk

**Delegate engineering work across your repositories. Come back to verified changes and only the decisions that need you.**

Deftfolk is a self-hosted AI team for one developer. It runs on your Mac with the models you choose, and GitHub keeps control of what ships.

[![check](https://github.com/Deftfolk/deftfolk/actions/workflows/check.yml/badge.svg)](https://github.com/Deftfolk/deftfolk/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

**Who it is for.** Experienced developers who already use Claude Code, Codex or OpenCode, maintain several repositories and have little uninterrupted time. You want to hand over outcomes and come back to verified work, not manage terminal sessions, individual agent runs, retries and handoffs between them.

**What it does.** You talk to a Chief of staff in your own Mattermost. It hands work to persistent personas running on Hermes Agent: Product turns requests into specs, the Researcher answers questions from the web, and Marketing drafts write-ups of what shipped. Engineering runs as GitHub Agentic Workflows: an Engineer builds and a Reviewer on a different model family checks the work. Temporal workflows dispatch work, retry it, escalate it and remind you. GitHub is the record and the authority: agents hold their own least-privilege GitHub Apps, work starts only from your approval label, and only you merge.

**If you already use Claude Code, Codex, Cowork, Duet, OpenCode or Grok Team Bots.** Those tools already offer memory, background and scheduled work, collaboration, specialised agents, scoped permissions and sandboxes ([comparison below](#how-deftfolk-relates-to-tools-you-already-use)). Deftfolk does not replace them, and it is not the only way to get those capabilities. It combines a few specific choices:

- personas and skills that you own and version in git;
- open-weight models on an endpoint you choose;
- agents on their own non-owner GitHub identities, so branch protection can tell their work from your approval;
- independent review on a second model family;
- one chat system you host.

If you are happy with hosted models and agents acting as your GitHub identity, the hosted tools are less work to run.

**What you can do with it today (alpha).** Ask for a change in chat and get a reviewed pull request back. Ask for research and get a sourced brief as a draft pull request. Get a daily brief and a weekly review. Stop all agent work with one command. Back up and restore the stack. These run live on this repository and its sandbox, with the gaps listed in the status table. Upstream contribution, the SRE agent and sandboxed personas are built and tested offline but not yet proven live ([status](#implementation-and-verification-status)).

---

## Maturity

**Alpha.** It runs live on its own repository and a sandbox repository. Installing it needs an Apple Silicon Mac, a GitHub organization and an OpenAI-compatible model endpoint. The install guide aims at about an hour, but no new owner has yet installed it unaided. Expect rough edges. The design has a narrow core and several known gaps, each listed under [Known limitations](#known-limitations). Status labels used throughout:

| Label | Meaning |
|---|---|
| **Live** | Implemented and observed working on a live install, with a recorded run, PR or log |
| **Offline** | Implemented and covered by `make check` (unit, Temporal time-skipping and replay tests), not yet observed live |
| **Partial** | Some of it works live; named parts are missing or unproven |
| **Experimental** | Merged but off by default, not deployed on the live install |
| **Planned** | Recorded as a decision or roadmap item; not built |

## Why use it alongside the AI tools you already have

The owner's problem is coordination, not capability. A single coding agent can implement a feature. Delegating a stream of work still means deciding what to build, writing it down, starting runs, watching them, re-running them when a model flakes, checking the result independently, and remembering what is waiting on you. Deftfolk turns that into a standing team:

| Value | What Deftfolk implements | Status |
|---|---|---|
| Owner-controlled, versioned personas and skills | Personas (`SOUL.md`), skills, toolsets and schedules live in [`crew/`](crew/README.md). The crew runs from a pinned, tested release and never from the working tree. Skills and persona files are mounted read-only. Conformance tests check that skills name only tools their persona holds | **Live** (pinned release observed). Persona memory for Chief of staff and Product is written by the agents and not reviewed |
| Persistent responsibilities across assignments | Each persona owns standing jobs: the Chief of staff the brief and activity feed, Product the weekly review, feedback triage and upstream scouting. Per-issue delivery state survives restarts in Temporal | **Partial**. Jobs are scheduled live. One board, one channel pair and one knowledge repository serve all projects |
| Unified communication through Mattermost | One self-hosted team: `#decisions` holds only items that need you, each with options, and `#crew` is the quiet activity feed. There is one bot per persona and you can DM any of them | **Live**. Approvals happen on GitHub, not in chat |
| Open-weight model flexibility | Any OpenAI-compatible endpoint, a model per role, and the builder and reviewer always on different families | **Partial**. Per-role models are live. Fallback works for the GitHub workers only (see [Models](#models-self-hosted-and-open-weight)) |
| Durable coordination across independent systems | Temporal workflows join GitHub (record and authority), the Hermes board (persona work items) and Mattermost (conversation). Temporal runs the process. The board holds work items. They are not duplicates | **Live** with a known defect: two deliveries looped after merge until the fix in D-135, which is not yet observed live |
| GitHub-based authorization and approval | Per-persona GitHub Apps, branch protection with owner-only push and merge, CODEOWNERS, and the `agent:ready` label. The label is re-read before every dispatch and inside every Engineer run | **Live**. Prompt-injection test NT-05 was resisted live |
| Independent implementation and verification | The Engineer and Reviewer run on separate gh-aw workflows, Apps and model families. The Reviewer checks each acceptance criterion and is not allowed to approve | **Partial**. 2 of the 4 crew PRs merged here passed review. Two came back "not verified" because of read-path limits and were merged on the owner's own review. The review package that addresses this is offline only |
| Recovery, retry and escalation policies | Capped attempts, stall detection, activity retries with backoff, 24 h and 72 h reminders, a supervisor that re-queues persona cards after transient failures, gh-aw model fallback, encrypted backups | **Partial**. The restore drill passed live. Reminders and the supervisor have not yet met a real wait or outage. The nightly backup job is new (D-136) |
| Open-source contribution management | Assess upstream projects, shortlist issues, build in a fork, then publish under the owner's own account with one command. Maintainer feedback becomes tracked review rounds | **Offline**. Connected to a practice fork. The end-to-end live run is not complete |
| Optional operational investigation | An investigate-only SRE agent: Prometheus alerts, HolmesGPT with read-only tools, posts to `#ops`, questions through the CLI | **Experimental**. Not deployed (D-134, proposed) |
| Execution isolation and sandbox policies | Each Engineer and Reviewer run gets a fresh GitHub-hosted VM with an egress allowlist and writes only through validated safe outputs. The worker holds one App key | **Partial**. Hermes personas share one process. The OpenShell sandbox for them is experimental |
| Composition of existing open-source infrastructure | Hermes Agent, GitHub Agentic Workflows, Temporal, Mattermost, SearXNG, Podman, restic, Superpowers | **Live** |

Cost is a secondary benefit. You choose the endpoint and the models, so you control the price per token, and deterministic workflows, not a model, do the polling and dispatching. No cost comparison with hosted tools has been measured.

## Practical scenarios

### 1. Delegated engineering

- **You ask:** in Mattermost, `@chief-of-staff add a --json flag to the export command in owner/tool`. Or you open an issue yourself.
- **Deftfolk coordinates:** the Chief of staff opens a card for Product. Product writes a spec issue with the problem, 2 to 6 testable criteria, size and priority, and posts "Spec ready" in `#decisions`. When you add `agent:ready`, a Temporal delivery workflow re-reads your approval, checks the stop switch, spend caps and concurrency, and dispatches the Engineer. When the PR opens, the Reviewer checks it against the approved spec. Failures are retried within caps and then escalated to you with options.
- **Tools that do the work:** Hermes (Chief of staff, Product), Temporal, gh-aw on GitHub-hosted runners (Engineer on the `pi` engine, Reviewer on `codex`), your repository's own `test` CI job.
- **You receive:** a pull request with tests, a review that addresses each criterion with evidence, and one "ready to merge" item in `#decisions`.
- **Your approval:** adding `agent:ready` to the spec, and merging. Any edit to the spec by someone else after you approve voids the approval.
- **Status:** **Live.** `Deftfolk/deftfolk-sandbox#19` was delivered end to end through Temporal. Crew-built PRs #47, #78, #87 and #91 were merged here. The Reviewer marked #47 and #78 "not verified", and the owner reviewed them before merging. The deterministic review package (D-133) is **offline**. Completion on merge (D-135) is **offline**: before it, deliveries for #63 and #64 kept looping after merge. A review that could not see enough evidence and a review run that crashed are still reported the same way.

```mermaid
sequenceDiagram
    actor Owner
    participant MM as Mattermost
    participant CoS as Chief of staff / Product (Hermes)
    participant T as Temporal workflows
    participant GH as GitHub
    participant E as Engineer (gh-aw)
    participant R as Reviewer (gh-aw, other model family)
    Owner->>MM: request
    MM->>CoS: card
    CoS->>GH: spec issue (triage:done)
    T->>MM: "Spec ready" in #decisions
    Owner->>GH: add agent:ready
    T->>GH: re-read approval, check stop, caps, concurrency
    T->>E: dispatch (Chief of staff App)
    E->>GH: pull request via safe outputs
    GH->>R: pull_request event
    R->>GH: review with a verdict per criterion
    T->>MM: "ready to merge" in #decisions
    Owner->>GH: merge
    T->>GH: delivery complete
```

### 2. Research before implementation

- **You ask:** `@chief-of-staff is there an open-source project that already does incremental backups to S3 with encryption?`
- **Deftfolk coordinates:** a research card goes to the Researcher, directly or after Product sharpens the question. The Researcher runs `web_search` through a private SearXNG, then reads pages with `web_extract`. Every claim is labelled `[read]` or `[snippet]`, and failed page reads are listed as open questions. The result is proposed as a draft PR under `hq/research/` in your knowledge repository.
- **Tools that do the work:** Hermes (Researcher profile, deep-research skill), SearXNG, the `propose-draft` Action, which runs no model.
- **You receive:** Product's answer in `#decisions` with the brief's `[draft]` pull request, which you accept by merging. Asked which public project to contribute to, you get a shortlist with facts read from GitHub, and you choose; nothing is assessed until you do (D-145).
- **Your approval:** merge or close the draft.
- **Status:** **Live.** Research brief #84 and the positioning draft #80 arrived as draft PRs and were merged into `hq/`. The live Researcher may lack a page-extraction backend, because SearXNG only searches. Brief #84 said extraction was unavailable, so its claims relied on snippets. You choose a page-reading backend with `WEB_EXTRACT_BACKEND` in `config.env` (docs/install.md). The answer in `#decisions` is **offline** (D-145). The check that a draft counts as proposed only once its PR exists (D-133) is **offline**. The Researcher holds no GitHub credentials and no browser, terminal or file tools, but it runs in the same process as the other personas (see scenario 6).

### 3. Open-source contribution lifecycle

- **You ask:** `@chief-of-staff should I contribute to owner/project?`, then later `find issues in my upstream projects`.
- **Deftfolk coordinates:** Product gathers read-only facts: licence, contribution rules including DCO, CLA and AI-contribution policy, maintainer response times and ranked open issues. It drafts a contribution profile, which you merge. Projects that forbid AI-assisted contributions are refused. A weekly scout proposes at most three issues per project. For one you pick, the crew writes a spec in a contribution fork in your organization (`deftfolk connect ORG/FORK --upstream OWNER/REPO`), and you approve it there. The Engineer and Reviewer work in the fork as in scenario 1, and Product writes an explainer of the change for you.
- **Tools that do the work:** Hermes (Product), Temporal (`ContributionWorkflow`), gh-aw in the fork, and `deploy/bin/deftfolk contribute`, run by you with your own `gh` login.
- **You receive:** a "ready to propose upstream" item with the exact command. `deftfolk contribute publish ORG/FORK#N` checks the preconditions: Reviewer pass, issue accepted and assigned to you, no forbidden paths. It then opens the upstream PR as one commit authored and signed off by you. Maintainer review comments come back as `Review round` cards, and `contribute push` and `contribute reply` publish the follow-ups.
- **Your approval:** the project list, the spec, and every upstream write. No crew App writes upstream.
- **Status:** **Offline** (D-131, D-132; `tests/test_upstream.py`, `tests/test_contribute.py`, `tests/test_process.py`). A live read of one upstream project produced the assessment facts. The flow is connected to the practice fork `Deftfolk/deftfolk-upstream-practice`, but no contribution has completed the flow end to end live.

### 4. Operational investigation (optional, experimental)

- **What happens:** Prometheus rules over a read-only host observer and blackbox probes detect a problem, for example Postgres down, the worker crash-looping or the model endpoint unreachable. A small bridge posts the alert to a private `#ops` channel and runs one HolmesGPT investigation for it, which is posted in the thread with a summary, evidence, impact on the crew and a suggested command.
- **Tools that do the work:** Prometheus, Alertmanager, blackbox exporter and HolmesGPT 0.50, in a separate `deftfolk-sre` pod. HolmesGPT uses read-only toolsets only.
- **You receive:** the `#ops` thread. Follow-up questions go through the CLI: `deploy/bin/deftfolk sre ask "why did the worker restart last night?"`. Chatting with an `@sre` bot is **not** supported: the bot only posts.
- **Your approval:** you run any recovery yourself. The agent suggests commands and never runs them, and the bridge enforces a kill switch, the crew stop switch, a daily cap and a cool-down.
- **Prerequisites:** a release containing it, pinned with `deftfolk upgrade`, then `deftfolk sre up`, which refuses unless the skill eval passed at 80 % or more. Moving HolmesGPT into an OpenShell sandbox is a further optional step.
- **Status:** **Experimental.** Merged in #98 and tested offline (`tests/test_sre.py`, `tests/test_openshell.py`). Not deployed on the live install. D-134 is still *proposed*. Without it, `deftfolk heartbeat` pings an off-machine URL while the stack is healthy, or raises a macOS notification when it is unhealthy and no URL is set (D-136).

### 5. Persistent coordination

- **You ask:** `@chief-of-staff what is blocked, and what is waiting on me?`
- **Deftfolk coordinates:** the Chief of staff answers from GitHub and board facts, with links, and takes no action from chat. A scheduled morning brief lists what is ready to merge, what needs a decision, what failed and spend against caps. Product's weekly review compares progress with `hq/goals.md`. Decisions left waiting get a reminder after 24 hours and an escalation after 72 hours. Upstream contributions are listed by what they wait on.
- **Tools that do the work:** Hermes cron jobs with deterministic fact scripts, Temporal (delivery state, reminders, `process_status.py`), and the Temporal web UI and Hermes dashboard on the Mac's loopback.
- **You receive:** answers in a thread, the brief in `#decisions`, and the `#crew` feed.
- **Your approval:** none. It is read-only.
- **Status:** **Partial.** The brief, weekly review and activity feed are scheduled on the live install. Reminders and the supervisor are offline-tested but have not met a real wait live. There is one board and one `#decisions` for all projects, with no per-project view. A multi-step request counts as "done" when its child cards are done, without checking their outputs. Before D-135, merged work could still show as blocked on the board.

### 6. Concurrent isolated execution

- **What it is for:** several assignments in flight at once without interfering with each other.
- **What exists today:**
  - Each Engineer and Reviewer run gets a fresh GitHub-hosted VM. Its egress goes through the gh-aw firewall allowlist, and its writes go only through validated safe outputs to its own branch or target PR.
  - The delivery workflow allows at most one Engineer run per repository and two in total.
  - Drafts go to unique `draft/<persona>/<run_id>` branches.
  - Conflicting PRs are refreshed in fix mode.
  - This isolation is supplied by GitHub and gh-aw. **Live.**
- **What does not exist:** the four Hermes personas run in **one gateway process, under one OS user, on one filesystem**. Each profile has its own config, tools and memory, but that is logical separation enforced by Hermes, not an operating-system security boundary. A flaw in the gateway or a tool would cross personas. Persona cards produce text only: no persona has file, terminal or browser tools.
- **Planned and experimental:** the Researcher in its own container with only its own credentials (D-126, planned). Hermes inside an OpenShell sandbox (experimental, test installs only). Separate model keys per persona, and a split pod network so only the worker reaches Temporal (planned). The Temporal worker now mounts only the Chief of staff's App key (D-135, offline; previously it mounted all five).

## How the team operates

| Persona | Runs on | Responsibility | Holds |
|---|---|---|---|
| Chief of staff | Hermes | Your front door: routes each request to the owner persona as a card, answers status, sends the brief. Never writes the spec, research or copy itself | Chief of staff App (actions and issues write), board, memory |
| Product | Hermes | Design discovery for substantial or ambiguous proposals (premise check, approaches compared, design draft before any spec), specs, feedback triage, weekly review, upstream assessment and scouting, explainers | Product App (issues write), board, memory |
| Researcher | Hermes, low trust | Sourced briefs from the open web | Web search and page extraction only. No GitHub credentials |
| Marketing | Hermes, low trust | Blog posts, write-ups and announcements drafted from what shipped | Read-only GitHub token |
| Engineer | gh-aw, per run | Implements an approved spec. Fix and supersede modes for open PRs | Engineer App via safe outputs |
| Reviewer | gh-aw, per run, different model family | Verifies a PR against the approved spec | Reviewer App: comment or request changes, never approve |
| Release | gh-aw, per run | Draft releases and announcements | Release App. Nothing is published |

Written output (specs aside) reaches you as `[draft]` pull requests under `hq/` in the first connected repository, which acts as your knowledge home. You accept a draft by merging it. Engineering output reaches you as pull requests in the target repository.

## Architecture

```mermaid
flowchart LR
    Owner((Owner))
    subgraph Mac["Your Mac: Podman pod 'deftfolk'"]
        MM["Mattermost + Postgres<br/>#decisions, #crew"]
        H["Hermes gateway<br/>Chief of staff, Product,<br/>Researcher, Marketing<br/>+ work board"]
        T["Temporal server + worker<br/>delivery, drafts, requests,<br/>reminders, supervisor"]
        S["SearXNG"]
    end
    subgraph GH["GitHub: your organization"]
        G["Issues, labels, PRs<br/>branch protection, CODEOWNERS"]
        W["gh-aw on GitHub-hosted runners<br/>Engineer, Reviewer, Release"]
        P["propose-draft Action<br/>(no model)"]
    end
    EP["OpenAI-compatible endpoint<br/>open-weight models"]
    Owner -->|chat| MM
    Owner -->|agent:ready, merge| G
    MM <--> H
    H -->|research queries| S
    T <-->|cards| H
    T -->|posts| MM
    T -->|reads facts every 5 min| G
    T -->|dispatch as Chief of staff App| W
    T -->|dispatch| P
    W -->|PRs, reviews via safe outputs| G
    P -->|draft PRs| G
    H -->|model calls| EP
    W -->|model calls| EP
```

Not everything runs on your Mac. Engineering runs on GitHub-hosted runners. Model calls go to whichever endpoint you configure, which may be remote. GitHub holds the record. The Mac runs chat, the personas, the board, Temporal, search and backups.

### Component responsibilities

| Component | Responsible for | Not responsible for |
|---|---|---|
| GitHub | The record (issues, PRs, reviews, runs) and authority (who may approve, push, merge) | Coordination state |
| Temporal (dev server, SQLite) | Deterministic dispatch, retries, caps, timers, reminders, supervision. Per-issue delivery state across restarts | Being the audit record (history is kept 30 days) |
| Hermes Agent v1.0.8 | Personas, Mattermost bots, the work board (persona work items), cron jobs, persona memory | Authority, or isolation between personas |
| gh-aw | Sandboxed Engineer, Reviewer and Release runs, safe outputs, per-run credit caps, model fallback | Deciding what runs |
| Mattermost Team Edition | Conversation, decisions inbox, activity feed | Approvals |
| SearXNG | Private web search for the Researcher | Page extraction |
| restic and launchd | Encrypted backups, start at login, heartbeat, weekly refresh, spend meter | — |

More detail: [architecture](docs/architecture.md), [decision record](docs/decisions.md).

## Authorization and sandbox boundaries

**Enforced outside the model:**

- Branch protection on connected repositories: owner-only push, code-owner review, required `test` check, no force-push.
- Each agent identity is a separate GitHub App with permissions fixed in `crew/apps.json`. Conformance tests fail if a change widens them (NT-20).
- The Engineer workflow refuses to start unless the newest `agent:ready` came from you, with no later edit or comment by anyone else.
- The Reviewer's safe outputs do not allow `APPROVE`.
- No crew App can write to upstream projects. Upstream writes go through your own login.
- `deftfolk stop` disables the crew's workflows, cancels queued runs and stops Hermes and the worker. Chat stays readable.

**Enforced by configuration only, or not yet enforced:**

- Persona separation inside Hermes is logical only (scenario 6).
- The Chief of staff can trigger any workflow through its App. Only its instructions limit this. The Engineer's own approval gate still applies.
- On this repository, admins can bypass branch protection (`enforce_admins` is off), so the owner can merge without the checks.
- Agent memory for the Chief of staff and Product is self-written and not reviewed.

**Spend caps are admission checks on estimates, not provider-enforced limits** (D-128):

- What is checked: day and month caps per persona, metered from token counts at prices you set. They are checked before each Temporal dispatch and scheduled job. A 15-minute job disables an over-cap worker's workflow on GitHub, and gh-aw enforces a per-run credit cap on priced models.
- What is not capped: conversations in Mattermost, cards created in chat, and work already running.
- All personas share one model key, so your provider enforces nothing per persona.
- The GitHub disable and re-enable cycle has not been fully exercised live.

Threats and controls: [threat model](docs/threat-model.md), [security policy](SECURITY.md), [acceptance tests](docs/acceptance.md).

## Models: self-hosted and open-weight

Deftfolk runs on **open-weight models served from an endpoint you control**: your own inference server or a private model service that speaks the OpenAI-compatible API (vLLM and similar servers work). No model provider is built in. Your code and documents go only to the endpoint you choose, and to GitHub.

Each role gets its own model, and **the Reviewer always uses a different model family from the Engineer**. The Engineer and Reviewer each fall back within their own family when a model fails, and never onto the other's (D-125). The chat personas' fallback is declared in the crew pack but **not yet applied** by `configure`, so a model outage stops chat and card work until the supervisor re-queues it. A typical setup, the one Deftfolk itself runs on:

| Role | Model | Fallback |
|---|---|---|
| Engineer | GLM (`glm-53-flash`) | Nemotron (`nemotron-cascade-2-30b`) |
| Reviewer | Qwen (`qwen38-27b`) | Gemma (`gemma4`) |
| Chief of staff, Product, Researcher, Marketing | GLM (`glm-53-flash`) | Qwen (`qwen38-27b`), not yet applied |

Models are set per install in your local configuration, never in the repository. On GitHub Free, your endpoint's address and model names do appear in generated workflow files ([D-113](docs/decisions.md)). The Engineer and Reviewer harnesses are fixed today (`pi` and `codex` engines in gh-aw). Choosing another engine per role is on the roadmap, not a current feature.

**Resources.** An Apple Silicon Mac with 32 GB of memory and 512 GB of storage, ideally always on. The pod's six containers are capped at about 6 GiB of memory in total, and Mattermost runs under amd64 emulation. The optional SRE pod and OpenShell gateway add more (OpenShell is about 640 MB idle). Model inference happens on your endpoint, not in the pod. Connected repositories must be public on GitHub Free, because branch protection is unavailable for private repositories there.

## Implementation and verification status

| Area | Status | Evidence |
|---|---|---|
| Hermes profiles: four personas, one bot each, per-profile tools | **Live** | Pinned release mounted read-only. `SkillCapabilities` conformance test |
| Mattermost: `#decisions`, `#crew`, mention-only bots, threads | **Live** | [docs/mattermost.md](docs/mattermost.md) |
| Temporal delivery: approval re-read, caps, stall, fix, supersede | **Live** | `Deftfolk/deftfolk-sandbox#19` end to end. `tests/test_process.py` with replay histories, required in CI |
| Completion follows GitHub's merge (D-135) | **Offline** | Fixes the #63 and #64 loops. Not yet observed live |
| GitHub approval gates, owner-only merge, injection resistance | **Live** | NT-05 resisted. Crew PRs merged only by the owner |
| Independent reviewer | **Partial** | 2 of 4 merged crew PRs passed. #47 and #78 "not verified" |
| Reviewer evidence package (D-133) | **Offline** | Tests run the package step against a local repository |
| Design discovery before specs: premise challenge, approaches compared, design drafts under `hq/designs/` (D-139) | **Offline** | Contract and authority tests; behavioural evals need a live model |
| Distinct review outcomes: insufficient evidence, review unavailable, no approved spec (D-137) | **Offline** | Merged in #101; each has its own message and retry rule. Not yet observed live |
| Draft outbox: research and writing drafts as PRs | **Live** | #29, #80, #84 merged into `hq/` |
| Draft proposed only once its PR exists (D-133) | **Offline** | Time-skipping tests for failure, retry and owner notice |
| Upstream contribution (D-131, D-132) | **Offline** | Practice fork connected. End-to-end live run not complete |
| SRE agent (D-134, proposed) | **Experimental** | Not deployed. `tests/test_sre.py` |
| OpenShell sandbox: HolmesGPT first, Hermes experimental | **Experimental** | Off unless configured. `tests/test_openshell.py` |
| Spend caps (admission checks on estimates) | **Partial** | Meter and pre-dispatch checks in use. Disable and re-enable cycle not fully exercised live |
| Model fallback | **Partial** | gh-aw workers only. Hermes personas have none |
| Reminders and persona-card supervisor (D-129) | **Offline** | Awaiting a real wait or outage |
| Stop switch (AT-15) | **Live** | Recorded in the previous status table. Not re-run for this rewrite |
| Daily brief, weekly review, activity feed | **Live** | Scheduled on the live install. Outputs not re-checked for this rewrite |
| Backup and restore | **Live** | AT-16: backup, restore and configure exited 0 in 236 s |
| Nightly backup job, local unhealthy alert (D-136) | **Offline** | Merged in #100. Installation is a bring-up step |
| Worker holds only the Chief of staff key (D-135) | **Live** | Observed after the upgrade to `main@dc67a55`: the worker mounts only `chief-of-staff.pem` |
| Guided install in about an hour (AT-01) | **Partial** | [Install guide](docs/install.md) complete. No unaided install by a new owner yet |
| Researcher in its own container (D-126) | **Planned** | — |

`make check` runs the conformance, unit, Temporal workflow and replay tests. CI installs the pinned Temporal SDK and fails if those tests skip. What "proven" means for each journey is in [docs/acceptance.md](docs/acceptance.md).

## Get started

**You need:**

- an Apple Silicon Mac (32 GB, 512 GB) with Homebrew, Podman, git, the GitHub CLI and Tailscale;
- a GitHub organization you own, where you will create one GitHub App per agent persona;
- an OpenAI-compatible model endpoint with an API key and at least two model families, so the reviewer is independent.

**Install.** Follow [the install guide](docs/install.md). It stops at every step that needs you: creating the persona GitHub Apps, credentials, the backup bucket, and connecting a repository. `deploy/bin/deftfolk doctor` checks your progress at any point: it changes nothing, prints the exact fix for each missing piece and names the next command. Experts can instead hand the [bring-up guide](.claude/skills/deftfolk-bringup/SKILL.md) to a coding agent and ask it to *install Deftfolk*. It stops at the same owner checkpoints.

**First successful workflow.** Connect a public repository that has an `AGENTS.md` and a passing CI job named `test`:

```sh
deploy/bin/deftfolk plan OWNER/REPO      # preview labels, workflows, protection; changes nothing
deploy/bin/deftfolk connect OWNER/REPO   # apply
deploy/bin/deftfolk check OWNER/REPO     # must exit 0
```

Then ask `@chief-of-staff` in Mattermost for a small change. Approve the spec issue with `agent:ready`, wait for "ready to merge" in `#decisions`, read the review and merge. Step 10 of [the install guide](docs/install.md) walks through this in a practice repository, with what you should see at each step and a troubleshooting table.

## Day-to-day commands

```sh
deploy/bin/deftfolk doctor               # preflight: tools, config, credentials, and the next step
deploy/bin/deftfolk status               # crew release, containers, board
deploy/bin/deftfolk stop | resume        # the stop switch
deploy/bin/deftfolk upgrade --latest     # test, then switch to the latest reviewed release
deploy/bin/deftfolk spend report         # estimated spend per persona against its caps
deploy/bin/deftfolk backup | restore     # encrypted backups (restic)
deploy/bin/deftfolk contribute status    # upstream contributions and what each waits on
deploy/bin/deftfolk sre ask "QUESTION"   # only if the experimental SRE agent is installed
```

The Temporal web UI (`127.0.0.1:8233`) shows every workflow in progress and what it waits on; it is read-only (D-140). The Hermes dashboard (`127.0.0.1:9119`, password-protected) shows the board and sessions. Both listen only on the Mac's loopback.

## How Deftfolk relates to tools you already use

Many of the capabilities Deftfolk uses already exist elsewhere, often with less to operate. This table summarises each tool's current official documentation as read on 2026-12-24. It is not a ranking.

| Tool | What it already provides | Where Deftfolk makes a different choice |
|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/memory.md) | CLAUDE.md and auto memory across sessions. [Subagents](https://code.claude.com/docs/en/sub-agents.md) and experimental [agent teams](https://code.claude.com/docs/en/agent-teams.md) with a shared task list. [Projects](https://code.claude.com/docs/en/claude-projects.md) that run parallel cloud threads, each opening a PR. [Scheduled tasks](https://code.claude.com/docs/en/routines.md) on a schedule, a GitHub event or an API call. Permission rules and sandboxing | Its scheduled tasks commit as your GitHub user, and it runs Claude models. Deftfolk uses non-owner agent identities and open-weight models |
| [Claude Cowork](https://support.claude.com/en/articles/13345190-get-started-with-claude-cowork) | Agentic knowledge work in an isolated environment on Anthropic's servers. [Scheduled tasks](https://support.claude.com/en/articles/13854387-schedule-recurring-tasks-in-claude-cowork) that run with no device online. Approval modes, projects with memory | Deftfolk is self-hosted and puts approvals in GitHub |
| [Claude Duet](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet) | A proactive agent on its own cloud computer: morning brief, checks of connected apps every few hours, routines. It asks before important actions and uses your Claude memory, skills and connectors | Deftfolk is aimed at software and project work in repositories you connect |
| [Claude Tag](https://claude.com/docs/claude-tag) | Claude in Slack channels (Team and Enterprise). Work in an ephemeral sandbox, pull requests through the Claude GitHub App, channel memory, scheduled jobs, admin-governed connectors, a spend limit | Deftfolk uses self-hosted Mattermost and named personas with fixed responsibilities |
| [Claude Managed Agents](https://platform.claude.com/docs/en/managed-agents/overview) | A managed agent harness (API beta): stateful sessions, cloud or self-hosted sandboxes, a self-hosted service option, scheduled deployments | It is a building block for your own agents on Claude models. Deftfolk is an assembled team on open-weight models |
| [OpenAI Codex](https://learn.chatgpt.com/docs/automations) | CLI, cloud tasks, automations on schedules or app events, code review, OS-level sandbox modes ([sandboxing](https://learn.chatgpt.com/docs/sandboxing)) | Personal automations run with your connected accounts. Deftfolk's agents hold their own Apps |
| [OpenCode](https://opencode.ai/docs/) | An open-source harness for many providers, including local models. A server API, a GitHub Action, per-agent permission rules | It is an executor, not a team. A candidate gh-aw-style engine for Deftfolk, not used today |
| [Grok Team Bots](https://docs.grok.com/grok-bot/team-bots) | Persistent named bots in Slack with a primary bot that coordinates others, routines, reviewed learning, approvals and auto-review | Its docs say bots have no credentials of their own, share one cloud computer and act through the owner's or shared connections. Deftfolk gives each agent its own GitHub App and keeps authority in GitHub |
| [Hermes Agent](https://github.com/NousResearch/hermes-agent) | Profiles, about 30 chat platforms including Mattermost, a board with retries and completion contracts, cron, memory. Its docs say profiles are not sandboxes | Deftfolk *uses* Hermes, adding the GitHub authority layer, Temporal process, gh-aw execution and the crew pack |
| [Paperclip](https://github.com/paperclipai/paperclip) | An open-source "company" for agents: org chart, budgets, approval gates, adapters for many harnesses including Hermes | Paperclip keeps tasks and approvals in its own database. Deftfolk keeps them in GitHub ([landscape](docs/landscape.md)) |

## Known limitations

- **Persona isolation:** the four Hermes personas share one process, one OS user and one data volume, and the pod has one flat network in which Temporal's gRPC has no authentication.
- **One knowledge home:** all drafts go to the first connected repository. One board, one `#decisions` and persona memory span every project.
- **Review outcomes:** insufficient evidence, an unavailable review and a missing approved spec are now told apart (D-137), but only offline so far; the evidence package that should reduce "not verified" is not yet observed live.
- **Scheduled jobs after a restore:** a restore leaves the crew's scheduled jobs paused, and nothing resumed them (found and resumed by hand on 2026-12-24; making `restore` resume them is the next fix).
- **Completion and drafts:** completion on merge (D-135) and PR-confirmed drafts (D-133) are offline only. The live board may still hold duplicate or stale `Deliver` cards from before D-135.
- **Spend:** caps are estimates checked at admission. Chat and in-flight work are not capped, and one model key is shared.
- **Fallback:** chat personas have no model fallback.
- **Researcher:** page extraction may be unavailable, in which case claims rest on search snippets.
- **Harnesses:** the Engineer and Reviewer engines are fixed. Arbitrary harness interchangeability does not exist.
- **Evaluations:** `make evals` is a coarse model smoke test with toy tasks. It does not exercise the deployed prompts, tools or verdict contract.
- **Legacy code:** an earlier, offline organisation compiler (`office/`, `org/`, `workflows/`, `governance/`, `examples/`) is still in the repository. The running crew does not use it ([products.md](docs/products.md)).
- **Platform:** macOS on Apple Silicon only, and public repositories on GitHub Free.

## Roadmap

In priority order (D-141). Most of the next work is proving live what is already built offline.

1. **Installation and first useful outcome:** an unaided install by a new owner, ending in a first reviewed pull request the same day.
2. **Reliable delegated engineering:** completion on merge and PR-confirmed drafts observed live; reminders, the supervisor and the spend disable cycle exercised by real events; the chat personas' model fallback applied.
3. **Independent verification:** the review package and the new review outcomes (D-137: insufficient evidence, review unavailable, no approved spec) observed live.
4. **One decisions inbox** that stays the only place you need to look, across every repository.
5. **Workspace and credential isolation:**
   - the Researcher in its own container (D-126);
   - separate model keys per persona;
   - a network split so only the worker reaches Temporal;
   - OpenShell for Hermes once its open issues are solved.
6. **Next:** one upstream contribution end to end; an explicit knowledge repository and per-project routing for multi-repo work; design discovery observed live; automatic recovery; the SRE agent qualified live; a gh-aw engine per role, with the Reviewer always on a different model family.
7. **Later:** drafts for sharing what shipped in the places your readers are, with their responses fed back to Product. A richer office view is deferred.

The reasoning behind the order is in [docs/product.md](docs/product.md) and [docs/decisions.md](docs/decisions.md).

## Documentation

| | |
|---|---|
| What it is and why | [Product definition](docs/product.md) |
| What using it is like | [Experience design](docs/experience.md) |
| How it works | [Architecture](docs/architecture.md) · [Crew pack](crew/README.md) · [Mattermost](docs/mattermost.md) |
| Install and recover | [Install guide](docs/install.md) · [Bring-up skill](.claude/skills/deftfolk-bringup/SKILL.md) |
| Models and providers | [Providers](docs/providers.md) |
| How it stays safe | [Threat model](docs/threat-model.md) · [Security policy](SECURITY.md) |
| What "proven" means | [Acceptance tests](docs/acceptance.md) |
| Operations agent (experimental) | [SRE agent and OpenShell](docs/SRE.md) |
| Every decision and why | [Decision record](docs/decisions.md) |
| Prior art compared | [Landscape](docs/landscape.md) |
| Shared skills | [Skill quality](docs/skill-quality.md) |

## Contributing and license

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [engineering guide](AGENTS.md) first. Changes to `crew/` or `deploy/` must keep `make check` passing. Security issues go through [SECURITY.md](SECURITY.md).

Deftfolk is a personal open-source project, not a commercial product. [MIT](LICENSE).
