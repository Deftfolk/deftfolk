# Deftfolk product definition

Status: draft for owner review (G0). Decisions are in [decisions.md](decisions.md); the system is in [architecture.md](architecture.md).

## Problem

A solo builder with several repositories spends the day coordinating AI tools instead of shipping. They triage issues, prompt agents, watch sessions, check output nobody else reviewed and track what is in progress. Agents can write code, but nobody runs the process, so the owner is the bottleneck and the only connection between the pieces.

## User

One **owner**: a developer or solo builder with GitHub repositories and access to models (a subscription, API keys or a local model), working on a Mac. There is no second person (D-03).

## Promise

> You decide; the crew does the rest. Work moves from idea to a reviewed, released change without you coordinating it, and nothing important happens without your approval.

Deftfolk is **the crew you own and control**. It runs on your Mac mini with any model, and GitHub enforces your authority.

## Rules that hold everywhere

1. **The owner decides.** Agents never approve their own work, merge, publish, deploy or raise limits. GitHub enforces this, not prompts.
2. **GitHub is the record.** All work state lives in issues and pull requests.
3. **Anything public is a draft** until the owner publishes it.
4. **Built from existing tools**: configuration, not new services.
5. **Better models before more agents**, and no process for its own sake.

## The delivery flow

```
Owner sets direction
  → Discover · Hear users → Define → Owner approves → Plan → Build → Test/Secure → Review
  ← Learn ← Support ← Launch ← Release ← Owner merges ←───────────────────────────────┘
```

| # | Step | Persona | Kind | v1 |
|---|---|---|---|---|
| 1 | Direction: mission, goals, priorities | Owner | Human | ✅ |
| 2 | Discover the market | Research analyst | Bot | later |
| 3 | Hear users: classify feedback, link duplicates, draft replies | PM | Bot | ✅ |
| 4 | Define: problem, acceptance criteria, size, priority | PM | Bot | ✅ |
| 5 | Approve work (`agent:ready`) | Owner | Human | ✅ |
| 6 | Design for large or cross-cutting work | Architect | Worker | later (large work goes to the owner) |
| 7 | Plan: break down, assign, follow through, limits | Chief of staff (coordinator) | Bot | ✅ |
| 8 | Build: pull request with tests | Engineer | Worker | ✅ |
| 9 | Test | CI | Automatic | ✅ |
| 10 | Secure: dependency, secret and code scanning | GitHub scanners | Automatic | ✅ (subject to plan, A-27) |
| 11 | Review against the acceptance criteria | Reviewer (other vendor) | Worker | ✅ |
| 12 | Merge | Owner | Human | ✅ |
| 13 | Release: draft notes and version; deploy through the product's own pipeline after owner approval | Release & Growth | Worker | ✅ |
| 14 | Launch: announcement drafts as pull requests | Release & Growth | Worker | ✅ |
| 15 | Operate: incidents and diagnosis | SRE | Bot | later |
| 16 | Learn: brief, weekly review against goals, spend | Chief of staff | Bot | ✅ |

The **critical path** is steps 4 → 5 → 7 → 8 → 9/10 → 11 → 12 → 13, with step 16 so the owner never tracks work alone. Steps 3 and 14 turn the code loop into a product loop.

## The v1 crew

| Member | Kind | Steps | Harness |
|---|---|---|---|
| Owner | Human | 1, 5, 12, deployment approval | GitHub, Mattermost, optional Orca |
| Chief of staff | Bot, the coordinator | 7, 16, shared limits | Hermes profile and Kanban orchestrator |
| PM | Bot, a specialist | 3, 4 | Hermes profile |
| Engineer | Worker | 8 | gh-aw with Pi |
| Reviewer | Worker | 11 | gh-aw with Codex, model from another vendor |
| Release & Growth | Worker | 13, 14 | gh-aw with Pi, started by the coordinator; writes only through safe outputs |
| Automatic | — | 9, 10, limits | GitHub Actions, scanners, caps |

## v1 features

Each feature exists because a flow step or a rule needs it. "Done when" is the acceptance condition.

| # | Feature | Done when |
|---|---|---|
| F1 | Issue to reviewed pull request | An approved, specified issue becomes a pull request with tests, without any action from the owner in between |
| F2 | Owner approval gate | Only the owner's approval starts work. Anyone else's is refused, and the refusal is visible |
| F3 | Independent review | Every agent pull request gets a review from a different vendor's model, against the acceptance criteria. The Reviewer cannot approve |
| F4 | Owner-only merge | A test proves that no agent identity can merge or push to the default branch |
| F5 | One coordinator | The owner talks to the Chief of staff. It breaks work down, assigns, follows up, replans when stuck and escalates with options |
| F6 | Needs-you brief | A daily brief lists only what is ready to merge, what awaits a decision and what the agents gave up on. It reaches the owner's phone |
| F7 | Stop switch and limits | One action stops all agent work. Concurrency, run-time, daily and spend caps are on by default |
| F8 | Conversation | The owner can ask any crew member questions in Mattermost. Replies never authorise anything |
| F9 | Install and connect | On a Mac mini, the agent-guided installation finishes in about an hour. Connecting a repository applies labels, rules and workflows, and checks the repository is ready for agents (tests, CI, build instructions) |
| F10 | Bring your own models | Works with an OpenAI-compatible endpoint reachable from GitHub. Builder and reviewer models are configured separately, from different model families where possible. A native local model can serve the Hermes profiles |
| F11 | Weekly plan and review | The owner sets a mission and up to three goals. A weekly review reports progress and proposes priorities across repositories |
| F12 | User feedback into the backlog | Feedback in issues and discussions is classified and linked, with draft replies for the owner to post |
| F13 | Ship, then tell | Each release gets drafted notes and an announcement pull request. The owner publishes |
| F14 | Spend in view | Spend and runs per persona appear in the brief, with an alert near each cap |
| F15 | Long-running work | Investigations and multi-step work run as linked cards, with ledgers and progress updates |
| F16 | Recovery | The board and service data are backed up nightly off the machine, and a documented restore takes under an hour |

## After v1

| Deferred | Reason |
|---|---|
| Research analyst, Architect, SRE, separate Support bot | Personas, not stack. They fit the architecture as more profiles or workflows. |
| Front desk (AgentRB) | Faces the public, so it needs its own trust boundary. |
| Sales outreach, bookkeeping, legal | Speak for the owner or move money. They need strong safeguards and a durable engine for actions outside GitHub. |
| Email and social integrations | New channels bring new risks. |
| Earned autonomy (work without explicit approval) and auto-merge | Need measured evidence first. |
| Multiplayer | Single owner (D-03). |
| Product packs (alt-infra as the first) | The interface is designed in, but built later. |

## Success measures

| Measure | Target |
|---|---|
| Installation to first merged agent pull request | Same day |
| Owner minutes per merged agent pull request | Under 10 |
| Agent pull requests merged without owner edits | At least 50% after two weeks |
| Agent changes still in place after a month | Tracked |
| Unauthorised actions | Zero |
| Days with a delivered brief | Every day |
| Process overhead (permission requests and spawned agents per card) | Within the process budget |
