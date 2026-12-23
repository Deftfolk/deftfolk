# Architecture

Status: **v1.0** (Phase 2 complete; see [spike-report.md](spike-report.md)). Claims tagged `A-xx` link to their verification result in [assumptions.md](assumptions.md). Reasons for each choice are in [decisions.md](decisions.md), and the product is defined in [product.md](product.md).

## Principles

1. **GitHub is the record and the only place authority is exercised** (D-30). The owner approves, merges, publishes and approves deployments there.
2. **Hermes Kanban runs the work** (D-17). Every unit of work is a card linked to a GitHub issue or pull request.
3. **Harnesses never call each other** (D-25). They meet only in GitHub and Kanban.
4. **Enforcement lives outside the model** (D-13): configuration, safe outputs, rulesets and toolsets. Prompts and skills are guidance only.
5. **Assume any agent can be manipulated.** No agent holds credentials that could cause irreversible harm.
6. **Untrusted code runs in GitHub's sandbox, not on the Mac** (D-37).
7. **Everything is versioned configuration and pinned** (D-40).
8. **Lean process** (D-27): a budget per card, a small rulebook, better models before more agents.

## Layers

```
┌─ Owner surfaces ──────────────────────────────────────────────────────────────┐
│ GitHub web/mobile: approve · merge · publish · approve deploys               │
│ Mattermost: talk to the crew (#decisions, DMs)   Kanban dashboard (Tailscale) │
│ Laptop: Orca and the owner's own coding agents                               │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ Control plane ───────────────────────────────────────────────────────────────┐
│ GitHub: issues, pull requests, labels, rulesets, CODEOWNERS, environments,   │
│         one App per persona, Actions                                         │
│ Hermes Kanban: cards, dispatcher, retries, dependencies, review states,      │
│                PR completion contracts                                       │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ Agent plane ─────────────────────────────────────────────────────────────────┐
│ Hermes gateway (Mac mini, Podman), one profile each:                         │
│   chief-of-staff (coordinator: sessions, not cards) · pm                     │
│ gh-aw on GitHub runners (sandbox, read-only agent, egress firewall):         │
│   engineer (Pi) · reviewer (Codex, other vendor) · release-growth (Pi)       │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ Model plane ─────────────────────────────────────────────────────────────────┐
│ Owner's OpenAI-compatible endpoint, reachable from GitHub over HTTPS (D-48,  │
│ D-58); different model families for builder and reviewer (D-49).            │
│ Optional native local model for Hermes only (D-59)                          │
└──────────────────────────────────────────────────────────────────────────────┘
┌─ Infrastructure ──────────────────────────────────────────────────────────────┐
│ Mac mini: Podman, Tailscale, battery backup, auto-restart, offsite backups,  │
│ off-machine health check. GitHub-hosted runners. Pinned images.              │
└──────────────────────────────────────────────────────────────────────────────┘
```

## Components

| Component | Runs on | Purpose | Depends on |
|---|---|---|---|
| GitHub (repositories, HQ repository, rulesets, CODEOWNERS, Apps, environments, Actions) | GitHub | Record, triggers, enforcement | A-25 to A-28 |
| Hermes gateway with Kanban (v1.0.8, named volume) | Mac mini, Podman | Workflow engine; chief-of-staff (holds the `kanban` toolset) and pm profiles | A-01 to A-11, A-36, A-42 |
| GitHub MCP server | Mac mini, Podman | Hermes profiles' read access to GitHub, plus issue writes for the PM | A-09 |
| gh-aw workflows: engineer, reviewer, release-growth | GitHub runners | Sandboxed coding, review and release drafting; writes only through safe outputs | A-12 to A-22 |
| Mattermost and Postgres | Mac mini, Podman | Conversation; quiet `#decisions`; muted agent channel | A-08, A-11, A-30 |
| Local model server | Mac mini, native macOS (D-59) | Optional local tier for the Hermes profiles only (D-58) | A-31, A-32 |
| Backup job | Mac mini, Podman | Nightly offsite copy of the Kanban and Mattermost data | A-07 |
| Off-machine health check | GitHub (scheduled) or an external monitor | Alerts the owner when the gateway is silent | — |
| Bring-up skill | Owner's laptop or Mac mini | Agent-guided installation with human checkpoints | — |
| Orca | Owner's laptop | Optional workbench | — |

## The coordinator

The Chief of staff is the single coordinating agent (D-23, D-24) and the owner's default contact.

| Element | Rule |
|---|---|
| Task ledger | Kept in the card or HQ issue: facts, assumptions, plan, acceptance criteria |
| Progress ledger | A card comment updated on each tick: done? looping? progressing? next owner? exact ask? |
| Delegation brief | Every assignment states the objective, acceptance criteria, output format, allowed tools and sources, boundaries, effort budget and required evidence |
| Effort scaling | Size S: one worker. M: worker plus Reviewer. L: split into sub-cards and get owner approval first. Research: parallel helpers, then a synthesis |
| Gated handoffs | A card advances only when its deliverable meets the contract below |
| Ownership | Exactly one owner persona per card. A stalled card falls back to the coordinator, then to the owner |
| Stall and replan | After 2 rounds without progress: reflect and replan. After 2 failed replans: escalate to the owner with options |
| Verification | Never "done" without evidence: checks, the Reviewer's verdict, a satisfied PR contract |
| Open-ended work | A second agent tries to refute the findings before they are reported |
| Limits | Watches shared budgets, Actions minutes and model quotas. Escalates only large requests |
| Cannot | Approve, merge, publish, raise caps, change its own permissions or rules, or create work outside the allowed transitions |

## Communication between harnesses

### Surfaces

- **GitHub** carries artifacts (issues, comments, pull requests, reviews, checks, releases) and triggers (events, `workflow_dispatch`).
- **Kanban** carries execution state. Every card links to its GitHub artifact.
- **Mattermost** carries conversation. It never carries authority.

### Work item states

```
new ─PM─▶ triaged ─(decision needed)─▶ needs:owner ─Owner─┐
             └────────────────────────────▶ Owner adds agent:ready
                                                   │ coordinator dispatches
                                            agent:working ─Engineer opens PR─▶ agent:review
                                                   ▲                              │ Reviewer
                                   fix (≤2 rounds) └──── changes-requested ◀──────┤
                                                                                  ▼
                                                            review:passed ─Owner merges─▶ merged
                                                            ─Release & Growth drafts─▶ owner publishes
Any state ─(stalled, limit hit or 2 failed rounds)─▶ agent:failed + needs:owner
```

Only the owner moves work to `agent:ready`, merges and publishes. Each persona can apply only its own labels, enforced through safe-output allow lists (A-19) or a scoped token. The Kanban board has no per-actor permissions (A-04), so it is never an authority boundary: **the GitHub label is the only approval** (D-64), and a card is done only through a PR completion contract (D-65).

### Channels

| From → To | Mechanism | Credential | Depends on |
|---|---|---|---|
| Owner → crew (approval) | `agent:ready` label in GitHub | Owner account | — |
| Owner ↔ crew (questions) | Mattermost | Mattermost account | A-08 |
| PM → GitHub | GitHub MCP server (stdio, `deftfolk-pm` App, renewed automatically) with an allow list of issue and read tools (D-86) | PM App: issues write; contents and pull requests read | A-09 |
| PM → coordinator | Spec comment and `triaged` label on the GitHub issue; the coordinator creates the card (the PM has no `kanban` toolset, D-64) | PM token | A-01 |
| Coordinator ↔ Kanban | Cards, comments, completion contracts | Local; read-only GitHub token for contracts | A-02, A-05 |
| Coordinator → Engineer or Release & Growth | `actions_run_trigger` (`workflow_dispatch`) from a **Chief of staff session**, never from a card (D-83) | `deftfolk-chief-of-staff` App: actions write | A-16 (confirmed live) |
| Engineer → GitHub | Safe outputs: `create-pull-request`, `add-labels` | Engineer App | A-14, A-19 |
| Engineer → Reviewer | The engineer's pull request events (opened, synchronize) trigger the reviewer, which lists the engineer App in `on.bots` (D-79) | Engineer App | — |
| Reviewer → GitHub | Safe output `submit-pull-request-review` (comment or request changes) | Reviewer App | A-14, A-20 |
| GitHub → Kanban | PR completion contract (`gh`, read-only fine-grained token) waits for the required checks at the PR head (D-65, D-87) | Read-only token | A-05 |
| Owner's own agents → crew | Pull requests on the agent branch | Owner account | — |
| Coordinator → owner | Brief in `#decisions`, plus a comment in the HQ repository that mentions the owner | Mattermost bot; HQ comment token | — |
| Agents ↔ agents (discussion) | Card comments; muted agent-only channel. Factual claims cite evidence | — | D-26 |

### Handoff contracts

| Handoff | Required content |
|---|---|
| PM → owner | Problem, 2 to 6 testable acceptance criteria, size, priority, reason |
| Coordinator → worker | The delegation brief |
| Engineer → Reviewer | Pull request body: closing issue, criteria, what changed, how it was verified |
| Reviewer → Engineer or owner | Met or not met per criterion with a note, findings, verdict |
| Release & Growth → owner | Draft release (version, notes, risks); announcement pull request to the site repository |
| Any → owner | One question, 2 or 3 options, a recommendation, and what is blocked meanwhile |

Every message carries **correlation IDs**: issue number, card ID, workflow run ID, and pull request number with head commit. Repeating a message never duplicates work: dispatch checks for an existing open pull request on the branch, and safe outputs have `max` limits.

### Failures

| Failure | Handling |
|---|---|
| A gh-aw run fails or times out | The card times out and is reclaimed, retried once, then marked `needs:owner` |
| Checks never complete | The PR contract keeps the card open; a stale-card rule escalates |
| Hermes gateway down | Cards wait and resume; GitHub work in progress continues; the off-machine health check alerts the owner |
| Kanban data lost | Restore from backup, or rebuild cards from GitHub labels and open pull requests |
| A model provider is down | Fallback model per persona (A-18) |
| GitHub is down | Cards pause; nothing is retried blindly; reconcile afterwards |

### Standards

| Standard | Use |
|---|---|
| MCP | Agents use tools: the GitHub MCP server for Hermes, gh-aw tools for workers |
| A2A | Not used. GitHub and Kanban already carry work between agents, with durability and audit. Reconsider when an outside agent must call the crew directly |
| ACP | Only on the owner's workbench (Orca and editors driving local agents) |

## Identities

| Identity | May | May not |
|---|---|---|
| Owner | Everything | — |
| Chief of staff | Read repositories; dispatch the engineer and release-growth workflows; comment in the HQ repository | Write code, merge, approve |
| PM | Read; write issues, comments and its allowed labels | Pull requests, workflows, merge |
| Engineer App (safe outputs) | Open pull requests, apply handoff labels, dispatch the Reviewer | Merge (blocked by the push restriction, D-54), push to the default branch, change protected files (D-57) |
| Reviewer App | Comment, request changes | Approve, push |
| Release & Growth App | Draft releases; open pull requests to the site repository | Publish, merge |
| Mattermost bots (one per profile) | Post in their channels | Authorise anything |
| Model credentials | One set per persona, with different vendors for builder and reviewer | — |

Each workflow uses its own App through `safe-outputs.github-app` (A-14, confirmed). No App has admin rights, Administration permission or a bypass (D-54).

## Deployment

| Location | Contents |
|---|---|
| Mac mini (Podman) | Hermes gateway (pinned); Mattermost and Postgres (amd64 under emulation, D-61); GitHub MCP server; restic backup job; Tailscale. Native on macOS: optional local model server (D-59) |
| GitHub | Repositories, HQ repository, rulesets, Apps, secrets, gh-aw workflows |
| Owner's laptop | Orca, the owner's own agents, the `gh` and `gh aw` command-line tools |

Start-up follows D-60: FileVault on, a LaunchAgent at login, `--restart=always`, and the owner unlocks the Mac after a power loss. Private repositories need the GitHub Team plan (D-53). Owner-only merge uses branch protection with a push restriction (D-54), and deployments start only from a release the owner publishes (D-55).

## Quality bar

| Attribute | Target | How it is checked |
|---|---|---|
| Authority | Zero unauthorised actions | Conformance tests and negative acceptance tests |
| Correctness | No work lost, duplicated or skipped | Acceptance tests, correlation IDs, idempotent dispatch |
| Durability | Survives a gateway crash and a host reboot | Chaos tests (kill mid-task, power cycle) |
| Stuck work | None silent for more than 2 hours | Stall rules plus the health check |
| Brief | Delivered 99% of days | Scheduled job; a failure raises an alert |
| Agent output | Each persona meets its evaluation pass bar | Golden tasks run on every change to prompts, skills or models |
| Recovery | Under an hour, no data loss | Restore drill |
| Security | Assumed compromise is contained | Prompt-injection suite; least privilege; egress allow list |
| Process | Overhead within the process budget | Counts of permission requests and spawned agents per card |

## Threats and controls

| Threat | Control |
|---|---|
| Prompt injection through issues, comments or pull requests | Untrusted-input labelling; read-only agents; validated safe outputs; gh-aw threat detection |
| An agent tries to merge or widen its permissions | No merge permission anywhere; rulesets; CODEOWNERS on `.github/`, `crew/` and skills; one identity per persona |
| A Hermes gateway compromise | No code-writing tokens in the gateway; restricted network; pinned isolated container |
| Secret exfiltration | Workers never hold write tokens; egress allow list; secret scanning |
| Malicious skill or update | No marketplace skills; pinned versions; updates through reviewed pull requests with evaluations |
| Runaway cost or bureaucracy | Caps per persona; process budget; small rulebook with expiry |
| Memory poisoning | Reviewed memory writes; periodic memory review; no secrets in memory |

## Change management

- Deftfolk is released with semantic versions, and connected repositories pin a version.
- Every change passes conformance tests, `gh aw compile`, persona evaluations and an end-to-end run on a sandbox repository.
- Changes to personas, skills, rules and workflows need the owner's review (D-34).
- Runbooks cover installation, connecting a repository, the stop switch, rotating credentials, revoking one persona, upgrades, and recovery after losing the Mac.

## Action boundary

v1 acts only inside GitHub. Before any action outside GitHub is added, such as deployments beyond environments, operations, payments or outreach, the design must add exactly-once execution and undo steps for it. Agent-native options are evaluated first (D-18).
