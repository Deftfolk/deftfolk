# Architecture

Status: **target design adopted (D-112), v1 as built below it.** The target architecture comes first; the sections after it describe the v1 system as built and tested (Phase 2, [spike-report.md](spike-report.md)), and are revised as each part moves to the target. Claims tagged `A-xx` link to [assumptions.md](assumptions.md); reasons are in [decisions.md](decisions.md); the product is in [product.md](product.md) and [experience.md](experience.md); the choice of open-source parts is in [landscape.md](landscape.md).

## Target architecture

Deftfolk composes the best-fit open-source project for each layer. Its value is not in any component but in what the whole does for the owner: one conversation running a business and an engineering loop, decisions in one click, research before building, ship then tell, and authority the owner can trust (see the roadmap in [product.md](product.md)).

```
 EXPERIENCE   Mattermost (talk, inbox) · GitHub (decide, record) · office view
     │
 CREW         Hermes: Chief of staff, Product, Sales (conversation, memory, skills)
 (judgment)   Researcher, Marketing (Hermes, low-trust): research, drafts · gh-aw: Engineer, Release · PR-Agent: Reviewer (trial)
     │
 PROCESS      Temporal: delivery, research and launch workflows;
 (durability) daily brief, weekly review, feedback, backup and refresh schedules
     │        optional: Paperclip APIs for budgets, cost tracking and goals
 AUTHORITY    GitHub: branch protection, CODEOWNERS, one App per persona,
              the Engineer's own approval gate
     │
 PLATFORM     Podman on the owner's Mac · any OpenAI-compatible endpoint · restic
```

### Who decides what

| Decision | Made by | Examples |
|---|---|---|
| **What** to do and **how** | Agents (judgment) | Which side a request belongs to; whether an idea is worth building; the plan for open-ended work; the spec, code, review verdict, launch copy, outreach draft |
| **That** it happens, in order, within limits | Temporal (durability) | Steps run and resume after a crash; retries and fix rounds capped; stuck work escalated; schedules kept |
| **Whether** it is allowed | GitHub (authority) | Only the owner approves, merges and publishes; enforced whatever the agents or workflows do |

Open-ended work stays agentic: for a launch or a research question an agent writes the plan, and a workflow executes its steps durably and returns to the owner. Workflows never hold authority. An approval reaches a workflow only as an owner action read from GitHub, never as a button in a workflow tool.

### How the layers connect

- **Hermes is the front door.** The Chief of staff routes each owner request as one card to the persona that owns it, starts workflows when the owner asks and posts their updates. It stops being the delivery coordinator, and it never drafts, gathers sources or relays for another persona (D-123).
- **Drafts leave through an outbox, not a relay.** A Temporal workflow takes each finished `Draft:`, `Research:` or `Marketing:` card, maps it to an `hq/` path with the pure `draft_path.py` contract (assignee and title only, never the content), and dispatches `propose-draft` with the persona's name and the Chief of staff's App; the owner approves by merging (D-115, D-123).
- **Workflows call agents as activities.** An activity asks a Hermes persona to do a piece of work, asks the Researcher, dispatches a gh-aw run and waits for it, or reads GitHub. Temporal retries, times out and records each one.
- **GitHub events reach workflows by polling activities**, such as waiting for the owner's `agent:ready` or merge. No webhooks or tunnels are needed on a Mac. With `DEFTFOLK_GITHUB_EVENTS=1`, webhook events also *poke* the waiting workflow so it polls at once (D-161, below); the poll stays the safety net.
- **Paperclip is a capability, not a layer.** Where its features help (budgets, cost tracking, goal hierarchies), agents or workflows call its API. GitHub stays the record, and Paperclip never holds authority.
- **Every layer can be swapped.** OpenClaw can replace Hermes and the OpenHands SDK can replace gh-aw, without the product changing.

### The process layer as built (D-124)

Open-source Temporal runs in the pod. The official server image runs on PostgreSQL in the pod's `postgres` container, with its own role and the databases `temporal` and `temporal_visibility`. A `temporal-admin` container runs the idempotent schema job at every start and holds the CLI. Every Temporal port listens on loopback only (D-165, [temporal.md](temporal.md); until then `temporal server start-dev` with SQLite on the `deftfolk-temporal-data` volume, which is kept for a rollback). The office view on `127.0.0.1:8233` is a separate, pinned Temporal UI container with every write action off (D-140). A `worker` container runs `crew/process/` from the pinned release:

| Workflow | Started by | Does |
|---|---|---|
| `OfficeWorkflow` (`office`) | the worker, once | Every 5 minutes, or at once when poked (D-161): starts a delivery per newly labelled issue, announces new specs once, starts request, draft, reminder and supervisor workflows |
| `DeliveryWorkflow` (`delivery-<owner>.<repo>-<issue>`) | the office | Reads GitHub facts, applies the pure `rules.decide` (caps, stall, pause, blockers, and the order the spec declares: Depends on and Touches, D-147), dispatches the Engineer or Reviewer, tells the owner with options, parks the card (created blocked), notes each change of its situation on it for the Chief of staff (D-151), and completes it on a merge or archives it on a close |
| `DraftWorkflow` (`draft-<card>`) | the office | The D-123 outbox: one `propose-draft` dispatch per finished outbox card, or one report |
| `RequestWorkflow` (`request-<card>`) | the office | The progress ledger of a `Request:` card: a `ledger` query, and a note on the card for the Chief of staff |
| `ReminderWorkflow` (`remind-…`) | a delivery, the office | V2: re-posts a decision still waiting on the owner after 24 and 72 hours, then ends; settled as soon as the owner acts (D-129) |
| `SupervisorWorkflow` (`supervise-<card>`) | the office | Re-queues a persona card Hermes gave up on for a transient reason, with backoff and within budget, then tells the owner once (D-129) |
| `ContributionWorkflow` (`contribution-<owner>.<repo>-<n>`) | the office, from `config/contributions.json` | Watches one upstream pull request the owner opened with `deftfolk contribute publish`, read-only; maintainer feedback opens a `Review round:` card for Product; reminds the owner; ends on merge or close (D-132) |

Activities do all I/O: the facts reads from `delivery_state.py`, GitHub writes with a short-lived token of the Chief of staff's App minted in the worker, the board through the Hermes CLI, and posts to #decisions, the #activity feed and request threads in #team (D-160). The worker sees only what it uses: the Chief of staff App's key and ids as single read-only files, the board's own folder of the Hermes data volume (`board/`, `HERMES_KANBAN_HOME`) read-write, and the profiles folder read-only for the spend meter (D-150), with the Chief of staff's rendered `.env` mounted over it from the profiles' Secret (D-160). Every dispatch re-reads the owner's approval and checks the stop flag first, so a workflow holds no authority. `process_status.py` gives the brief and operators a read-only view over the HTTP API. The brief, weekly review, feedback and activity feed stay Hermes cron jobs, and backup and refresh stay under launchd (D-124 says why).

**GitHub events (D-161).** Temporal's pattern for a wait on a person is a Signal. Off by default, `DEFTFOLK_GITHUB_EVENTS=1` in config.env turns on an event bridge (`crew/process/events.py`, the pod's `events` container): deterministic, no model, holding only the Temporal address, the install's webhook secret (`secrets/github-events.env`, `0600`, generated by `up`) and the repository list. It verifies each webhook's `X-Hub-Signature-256` before it parses anything, drops what it cannot verify, and sends a `poke` signal to the workflows an event concerns: `delivery-<owner>.<repo>-<issue>` for issues, comments and Engineer runs, the issue a pull request `Closes` (as `delivery_state` reads it), every running delivery of the repository for check runs and review runs, and `office` for issue and pull request changes. A poke carries nothing; the workflow reads GitHub and re-checks the owner's approval exactly as after its timer, so a forged or repeated poke costs one read, never an action. A poked workflow waits 15 seconds before it reads, so a burst (a pull request opened, its checks, a label) is one read, and the bridge drops a second poke to the same workflow within 10 seconds. The 5-minute timer stays: when the bridge or the relay is down, the office is exactly as it was before. *Delivery to a Mac:* `deftfolk events forward` (launchd: `deploy/launchd/dev.deftfolk.events.plist`) runs `gh webhook forward` (the GitHub CLI extension `cli/gh-webhook`) once per connected repository with the owner's gh login; it opens an outbound connection, creates a temporary webhook signed with the install's secret and posts to the bridge on `127.0.0.1:${DEFTFOLK_EVENTS_PORT}` (8790). GitHub supports forwarding for testing and development only, and one forwarder per repository at a time; a disconnect means polling. A public webhook endpoint (for a hosted install) is future work.

Temporal guarantees that things happen; it is not the record. GitHub and the board are the audit trail, and Temporal's history is kept 30 days for debugging (the schema job registers that retention and the worker re-applies it at start). `deftfolk backup` dumps both Temporal databases for audit, but a lost or reset Temporal database is rebuilt from GitHub and the board, as the move from SQLite was (D-165). Workflows are plain code, so coordination spends no model tokens; a model wakes only when a persona has work (D-129).

**Upgrades and workflow versions.** `deftfolk upgrade` restarts the worker with new code while workflows are mid-flight, and Temporal replays each one's history through the new code. A change that adds, removes or reorders a command (an activity, timer, child workflow or signal) must be gated with `workflow.patched(<id>)`, so runs that started on older code keep their path, or must start only in new runs. The office, delivery and request loops continue as new about once a day, so history stays bounded and every run picks up current code at a safe point; a patch can be deprecated once no run older than it remains. `tests/record_histories.py` records histories from the previous release into `tests/histories/`, and `make check` replays them against the current code with Temporal's `Replayer`; a nondeterministic change fails it before release (D-129).

### Upstream contribution mode (D-131, D-132)

The owner contributes to public projects they do not control. Deftfolk reads those projects and never writes to them with a crew identity.

| Step | Where | Who acts | Authority |
|---|---|---|---|
| Assess a project the owner names | the request thread | Open-source Maintainer (`df-prepare-upstream`) | read-only upstream, any public project, no approval list (D-167) |
| Spec an upstream issue | the crew's fork `Deftfolk/<repo>` | Product (`write-spec`, "From an upstream issue") | spec issue in the fork; the owner adds `agent:ready` |
| Build and review | the fork's `deftfolk/base` (its default branch; `main` mirrors upstream) | Engineer, Reviewer | unchanged D-108 and D-118 gates; the Reviewer runs the profile's test command |
| Explain | the fork pull request | Product (`explain-change`) | a comment by the PM App in the fork |
| Propose, push a round, reply | upstream | **the owner**, `deftfolk contribute publish`, `push` or `reply` on the Mac | the owner's own `gh` login; plan printed and confirmed; one signed-off, owner-authored Conventional Commit; never a force-push |
| Watch feedback | upstream pull request | `ContributionWorkflow` | read-only token; opens a `Review round:` card (`review-to-fix-spec`); Product writes a fix spec and drafted replies in the fork |

`connect --upstream` records the fork in `config/upstreams.json` (accepted label, forbidden paths) and the owner's command records each proposal in `config/contributions.json`. The worker reads both through its read-only config mount, so the crew can neither add a contribution nor change a fork's rules.

### From a question to approved work (D-139)

Discovery, research, design decisions, specs and engineering approval are separate steps with separate owners. Each step's output is a draft or an issue the owner acts on; none of them can start the next step that needs authority.

| Step | Trigger | Who acts | Output | Authority |
|---|---|---|---|---|
| Discovery | "should we…?", "X or Y?", a substantial or ambiguous proposal: a `Design:` card from the Chief of staff | Product (`design-discovery`) | reads docs, decisions, code, `hq/designs/` and `hq/research/`; one owner question at a time through a blocked card | read-only GitHub tools and the board; no new tool (the pm profile is pinned by tests) |
| Research | discovery needs outside facts | Product opens a `Research:` card; the Researcher (`deep-research`) answers it; a child `Design:` card resumes when the brief is done | a brief under `hq/research/` | the Researcher has no GitHub, board or memory; the brief is untrusted |
| Design decision | discovery finishes | the draft outbox proposes the card's result | `hq/designs/<slug>.md` as a `[draft]` pull request | the owner merges to accept; merging builds nothing. A `Continued:` result (skipped or waiting for research) is never proposed |
| Spec | the owner asks for it ("spec hq/designs/<slug>.md") | Product (`write-spec`), only from a merged design | a spec issue labelled `triage:done` | Product never adds `agent:ready` |
| Repository practices (D-149) | "draft AGENTS.md for owner/repo": a `Practices: owner/repo` card | Product (`repo-practices`) | `hq/practices/<owner>-<repo>.md` in the HQ repository as a `[draft]` pull request: a proposed `AGENTS.md`, every line citing the file or pull requests it came from, unknowns as questions | read-only GitHub tools; the outbox writes only `hq/*.md` in the HQ repository, so the owner copies it to the repository's root |
| Engineering approval | the owner adds `agent:ready` to the spec | `DeliveryWorkflow`, Engineer, Reviewer | a pull request, an independent review | unchanged D-108 and D-118 gates; only the owner merges |

Bug fixes and routine changes skip discovery: the Chief of staff routes them as `Spec:` cards, and a `Design:` card that turns out to be obvious becomes a `Spec:` card. Seven explicit risk signals always go to discovery, in routing, in design discovery and in write-spec's hand-off (D-149): a new third-party dependency; replacing or removing a framework or component; a change to a public interface, API or data format; authentication, authorisation or credentials; a data migration; a change across more than one repository; a change to CI, release or deploy. A design that changes a public interface names its consumers and compatibility, and the spec carries a compatibility criterion. No new Temporal workflow: the existing draft outbox carries designs, and the board's parent links carry the wait for research.

### Moving from v1 to the target

1. Trial Temporal on the delivery flow, judged by the delivery acceptance tests (AT-05 to AT-09) and the code it removes. **Built offline (D-124); the live trial is next, see below.**
2. Move a scheduled job to Temporal Schedules only where it removes code (D-124 found none yet).
3. Add the research workflow with the Researcher, then the launch workflow (release, Marketing, Sales).
4. Retire the launchd jobs and the unused `office/` compiler. **The compiler and its inputs are retired (D-146); the launchd jobs remain.**

### Still needed for the live trial

1. Set `HERMES_IMAGE` to the new tag (`…-temporalio1.38.0`) in `config.env` and `deftfolk build`. Then check that the base image lets `python3 -m venv` run during the build, and the worker container's `hermes kanban` and `gh` against the shared volume.
2. Run `deftfolk upgrade <ref>` (which recreates the pod with the `temporal` and `worker` containers and runs `configure`), and confirm that `configure` removed the old `delivery` cron job.
3. Check the board CLI flags the worker uses against Hermes v1.0.8: `create --idempotency-key --completion-contract --json`, `block --kind`, `complete --summary --metadata`, `list --json` with `parents`, `show --json` with `result` and `assignee`, and `comment`.
4. Run AT-05 to AT-09 on the sandbox repository and check the run's `triggering_actor` (the Chief of staff's App), the card's `pr_acceptance`, and the posts in #decisions, #activity and the request's #team thread.
5. Run AT-15 (stop mid-task, resume), kill the worker mid-workflow, and restart the pod to confirm that the SQLite state survives. Then run `deftfolk backup` and a restore drill that includes the Temporal database.
6. Exercise one outbox card per persona and one `Request:` card with two children.

Unresolved for any design: running engineering agents on GitHub-hosted runners against a private model endpoint exposes the endpoint in public repositories (D-109). It needs private repositories on GitHub Team, a public model provider, an owner-controlled proxy, or a hardened local worker.

## v1 as built

### Principles

1. **GitHub is the record and the only place authority is exercised** (D-30). The owner approves, merges, publishes and approves deployments there.
2. **Hermes Kanban holds the cards** (D-17). Every unit of work is a card linked to a GitHub issue or pull request; since D-124 the Temporal workflows, not a Chief of staff job, move the delivery cards.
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
| Hermes gateway with Kanban (v1.0.8, named volume) | Mac mini, Podman | Workflow engine; chief-of-staff and pm (hold the `kanban` toolset, D-123), researcher and marketing (low-trust) profiles | A-01 to A-11, A-36, A-42 |
| GitHub MCP server | Mac mini, Podman | Hermes profiles' read access to GitHub, plus issue writes for the PM; Marketing's server runs `--read-only` on the owner's read-only token, with no App (D-123) | A-09 |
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
| Chief of staff → persona | One card per owner request (`Spec:`, `Draft: hq/goals.md` or `Research:` for the PM, `Marketing:` for Marketing), the owner's words verbatim (D-123) | Local | A-01 |
| PM → Researcher | `Research: <question>` card, plus a `Review research:` card for the PM that waits on it (D-123) | Local | A-01 |
| Persona → GitHub (drafts) | Draft outbox: `draft_path.py` contract, then `propose-draft` dispatched with the Chief of staff's App (D-123; workflow pending D-112) | `deftfolk-chief-of-staff` App: actions write; release-growth App writes the branch | — |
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
| Mattermost bots (one per conversational persona, D-157: the 7 coordinators and expert bots, the 21 advisors and 3 case workers, all logins in the one Hermes gateway; none for Sales, Customer Success or the workers) | Post in their channels (advisors and case workers in `#team` and `#cases` only; only the Chief of staff in `#activity`) | Authorise anything |
| Model credentials | One set per persona, with different vendors for builder and reviewer | — |

Each workflow uses its own App through `safe-outputs.github-app` (A-14, confirmed). No App has admin rights, Administration permission or a bypass (D-54).

## Deployment

| Location | Contents |
|---|---|
| Mac mini (Podman) | Hermes gateway (pinned); Mattermost and Postgres (amd64 under emulation, D-61); GitHub MCP server; restic backup job; Tailscale. Native on macOS: optional local model server (D-59) |
| GitHub | Repositories, HQ repository, rulesets, Apps, secrets, gh-aw workflows |
| Owner's laptop | Orca, the owner's own agents, the `gh` and `gh aw` command-line tools |

Start-up follows D-60: FileVault on, a LaunchAgent at login, `--restart=always`, and the owner unlocks the Mac after a power loss. Private repositories need the GitHub Team plan (D-53). Owner-only merge uses branch protection with a push restriction (D-54), and deployments start only from a release the owner publishes (D-55).

### Profile settings (D-160)

Every Hermes profile's `config.yaml` and `.env` are rendered on the Mac, never edited in the container. `deftfolk_configure.py render-kube` builds them deterministically from `crew/hermes/profiles.json`, `config/models.json`, `config.env` and `secrets/`, and `deftfolk up` appends them to the pod YAML as the ConfigMap `deftfolk-profiles` (settings, no secret values) and the Secret `deftfolk-profile-env` (one `.env` per profile). Each file is mounted read-only with `subPath` at `/opt/data/profiles/<profile>/`, so `podman kube play` and Kubernetes or OpenShift read the same objects. `deftfolk configure` renders, compares the digest with what `up` last played (`run/profiles.sha256`) and re-plays the pod only on a change (one restart), then does what is not static: the root profile's three board settings in one exec, and the scheduled jobs through the Hermes CLI. Profile state (memories, sessions, `state.db`, the board) stays in the data volume. Trade-off: on Podman a changed setting restarts the whole pod, Mattermost included, because a ConfigMap changes only through `kube play --replace`; an upgrade already re-plays the pod, so there the settings cost nothing extra. Host files mounted as single files would restart only Hermes but do not carry to Kubernetes.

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
| Runaway cost or bureaucracy | Hard spend caps per persona (D-128): the dispatch check, the workflow disabled on GitHub, the Hermes pre-run gate and gh-aw's per-run cap; process budget; small rulebook with expiry |
| Memory poisoning | Reviewed memory writes; periodic memory review; no secrets in memory |

## Change management

- Deftfolk is released with semantic versions, and connected repositories pin a version.
- Every change passes conformance tests, `gh aw compile`, persona evaluations and an end-to-end run on a sandbox repository.
- Changes to personas, skills, rules and workflows need the owner's review (D-34).
- Runbooks cover installation, connecting a repository, the stop switch, rotating credentials, revoking one persona, upgrades, and recovery after losing the Mac.

## Action boundary

v1 acts only inside GitHub. Before any action outside GitHub is added, such as deployments beyond environments, operations, payments or outreach, the design must add exactly-once execution and undo steps for it. Agent-native options are evaluated first (D-18).
