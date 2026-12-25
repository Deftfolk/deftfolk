# Deftfolk product definition

Status: draft for owner review (G0). Decisions are in [decisions.md](decisions.md); the system is in [architecture.md](architecture.md); what using it is like is in [experience.md](experience.md).

## Problem

An experienced developer maintains several repositories and already uses capable coding agents such as Claude Code, Codex or OpenCode. Any one of those agents can implement a change. Delegating a steady stream of work still falls on the developer: deciding what to build and writing it down, starting runs, watching them, re-running them when a model fails, checking the result independently, and remembering what is waiting on them. With little uninterrupted time, the developer becomes the bottleneck and the only connection between the pieces.

## User

One **owner**: an experienced developer who uses Claude Code, Codex or OpenCode, maintains several GitHub repositories, has limited uninterrupted time, and has access to models (API keys, a subscription or a self-hosted endpoint), working on a Mac. They want to delegate outcomes, not supervise sessions. There is no second person (D-03). The audience is decided in D-141.

## Promise

> Delegate engineering work across your repositories. Come back to verified changes and only the decisions that need you.

Deftfolk is **the crew you own and control**. It runs on your Mac with the models you choose, and GitHub enforces your authority: agents work on their own identities, every agent change is independently reviewed, and nothing merges or is published until you do it.

## Rules that hold everywhere

1. **The owner decides.** Agents never approve their own work, merge, publish, deploy or raise limits. GitHub enforces this, not prompts.
2. **GitHub is the record.** All work state lives in issues and pull requests.
3. **Anything public is a draft** until the owner publishes it.
4. **Built from existing tools**: configuration, not new services.
5. **Better models before more agents**, and no process for its own sake.

## The loop

```
 Decide → Research → Spec ─→ Build → Review → Merge → Release ─→ Write up and share
    ▲                                                                   │
    └──────────────────── responses and feedback ◄──────────────────────┘
```

- **The spec** starts engineering work: "this is worth building; here is how we will know it works". Product writes it from the request, research and evidence; the owner approves it with `agent:ready`.
- **The release** ends it: Release drafts the notes from what merged. When the owner wants, Marketing drafts a write-up of the work from that record, and Sales drafts posts to share it where the right readers are; the responses come back to Product as feedback. The owner publishes everything.

The owner sets direction and approves the spec, the merge and anything public. The Chief of staff runs the week.

## The crew

| Member | Responsible for | Works in | Kind | v1 |
|---|---|---|---|---|
| **Owner** (human) | Direction (mission, goals), approving specs and drafts, merging, publishing | Mattermost, GitHub | Human | ✅ |
| **Chief of staff** | The owner's single point of contact. Routes each request as one card to the persona that owns it (the owner's words verbatim), follows work through, daily brief, escalation with options. Drafts nothing itself except the release run (D-123) | Mattermost, board | Bot (Hermes) | ✅ |
| **Product** | Direction (`hq/goals.md`), research questions and what to do with the briefs, design discovery, priorities, specs, user feedback, the weekly review against the goals. Hands research to the Researcher on the board (D-123) | HQ repository, product repositories (issues), board | Bot (Hermes) + Researcher (low-trust Hermes profile) | ✅ (research: next) |
| **Engineer** | One approved issue at a time as a pull request with tests | Product repositories | Worker (gh-aw) | ✅ |
| **Reviewer** | Independent review against the acceptance criteria, on another vendor's model; cannot approve | Product repositories | Worker (gh-aw) | ✅ |
| **Release** | Draft release with notes from the merged pull requests | Product repositories | Worker (gh-aw) | ✅ |
| **Marketing** | Writes about the work: blog posts, write-ups, README copy and release announcements drafted from the real record of what shipped (merged pull requests, release notes, decisions) | HQ repository: reads its own sources read-only; drafts reach `hq/marketing/` as pull requests through the draft outbox (D-123) | Low-trust Hermes profile, no App, read-only GitHub (D-121, D-123) | built; live test pending |
| **Sales** | Drafts posts that share what shipped, adapted to each venue (LinkedIn, Hacker News, Reddit or a project forum), and keeps track of the responses the owner brings back, as feedback for Product. Never posts anything | HQ repository | Bot | later |
| Automatic | CI, scanners, limits | GitHub | Automatic | ✅ |

**Where non-code work lives.** A private **HQ repository** holds the written record as plain Markdown: mission and goals, research briefs, designs, write-ups, the weekly reviews. Agents propose changes as pull requests; the owner approves by merging, exactly like code. Anything that speaks to the outside world (a post, a reply) is a draft the owner publishes.

**Upstream contributions.** The owner can also contribute to public projects Deftfolk does not own. Product assesses a project on request ("should I contribute to owner/repo?") into a contribution profile the owner merges, and each week shortlists the most useful issues in the projects the owner approved in `hq/upstreams.md`. Upstream text is untrusted, nothing is written upstream, and a project that bans AI-assisted contributions is refused (D-131).

**Research.** Product researches before it specifies. A proposal, from the owner in chat, from the Engineer or Reviewer ("this could be a feature"), or from a cluster of user feedback, becomes a research card for Product, which sharpens it into one question and hands it to the Researcher on the board. A low-trust Researcher (a Hermes profile with only web search, page reading, planning and helpers, and no GitHub, board or memory tools) runs it against a private SearXNG search engine. It returns a brief (the problem and evidence, who has it, alternatives and competitors, value, effort and risks, and a recommendation: build, not now, or no). The draft outbox proposes the brief under `hq/research/` for the owner to merge, and Product checks it and turns a "build" into a spec for the owner to approve. Web content is untrusted input; the brief is a draft.

**Design discovery.** A substantial or ambiguous proposal ("should we keep X?", "X or Y?", adopting or replacing a component) is tested before anyone writes a spec. Product reads what the project already has (docs, decisions, code, earlier designs and briefs), states the problem apart from the proposed solution, checks each premise against the evidence, weighs doing nothing, and compares real approaches (normally no change, a minimal change, reuse of something that exists and a stronger long-term architecture) on the same ten criteria, then recommends one on the evidence, even when it is not what the owner proposed. Outside facts go to the Researcher. It asks the owner only what nothing written answers, one question at a time, and skips bug fixes and routine changes. The design document arrives as a `[draft]` pull request under `hq/designs/`; merging it records the decision, and later designs read it instead of asking again. Merging builds nothing: the owner then asks for the spec, which waits for `agent:ready` like any other (D-139).

## Priorities

Deftfolk's value is in what it does for the owner, not in its components. Every feature traces to one of these, and work is ordered by priority (D-141). Status is what has been observed so far, not a target.

| Priority | Value to the owner | Features | Status |
|---|---|---|---|
| P0.1 | **Installation and first useful outcome**: a safe, opinionated setup installed in about an hour, and a first reviewed pull request the same day | F9 | Works for an expert; owner-led install next |
| P0.2 | **Reliable delegated engineering**: one conversation turns a request into a spec, a pull request and a merge-ready result, with retries and escalation instead of babysitting | F1, F2, F5, F7, F8, F15 | Engineering side works live; completion on merge (D-135) and reminders (D-129) built offline |
| P0.3 | **Independent verification**: every change reviewed against the approved spec on another vendor's model, by an identity that cannot approve or merge | F3, F4 | Gates and owner-only merge work and are audited (D-108); 2 of 4 merged crew pull requests passed review; the review package (D-133) and distinct review outcomes (D-137) built offline |
| P0.4 | **One decisions inbox**: only what needs the owner, each item one click away, across every repository | F2, F6; the #decisions, #team and #activity split (D-159), spec-ready notices | Brief and the #decisions and feed split work live (D-114); reminders built offline (D-129) |
| P0.5 | **Workspace and credential isolation**: each agent on its own least-privilege identity and workspace, a stop switch, spend caps, self-hosted with any model | F7, F10, F14, F16 | Per-run isolation for the Engineer and Reviewer works; the worker holds one key (D-135); Hermes personas share one process; the Researcher's own container is planned (D-126); spend caps built offline (D-128); endpoint exposure open (D-109) |
| P1 | **Upstream contribution lifecycle**: contribute to public projects as yourself, with the crew doing the work in a fork | F20 | Built and tested offline (D-131, D-132) |
| P1 | **Multi-repo engineering**: work, review and decisions routed per repository | F11 | One board and one #decisions serve all repositories; per-project routing next |
| P1 | **Design discovery and research before building**: sourced recommendations and tested designs, so the crew builds the right things | F17 | Research drafts arrive live; design discovery built offline (D-139) |
| P1 | **Automatic recovery**: model fallback, retries, supervision and backups without the owner stepping in | F16 | Restore drill passed live; worker model fallback works; supervisor and nightly backup built offline; chat personas have no fallback |
| Also | **A weekly review against your goals**, with proposed priorities | F11, F12 | Works |
| Also | **Ship, then write about it**: each release gets notes, an optional write-up of the work, and drafts for sharing it, with responses fed back to Product | F13, F18, F19 | Release drafts work; Marketing built, live test pending; sharing drafts later |
| Deferred | **A view of the office**: everything in progress and what it waits on | F14, F15; Temporal's workflow view | Temporal's read-only view exists (D-140); a richer office view is deferred |

**Order of work (D-141):** the P0 items in the order above, then the P1 items. Within them, proving what is built offline comes before building more: completion on merge, the review package and the reminders observed live, and an unaided install by a new owner. The earlier reliability order (D-127: the Temporal process layer, model fallback, the Researcher's own container, spend caps) continues inside P0.2, P0.5 and P1. More personas (Sales) wait until the P0 items hold. Every step is measured against the success measures below.

**Updated 2026-12-24 (owner, D-153 to D-156):** Deftfolk runs from the Deftfolk/skills specification, so its journeys are the requirements and its build order applies: the field journey with visible teammate dialogue first, then delivery and release. The crew gains the specification's personas now (D-156), ahead of the P0 items above, because the owner wants the full team in Mattermost. GitHub authority and the owner's approvals are unchanged.

## v1 features

Each feature exists because a flow step or a rule needs it. "Done when" is the acceptance condition.

| # | Feature | Done when |
|---|---|---|
| F1 | Issue to reviewed pull request | An approved, specified issue becomes a pull request with tests, without any action from the owner in between |
| F2 | Owner approval gate | Only the owner's approval starts work. Anyone else's is refused, and the refusal is visible |
| F3 | Independent review | Every agent pull request gets a review from a different vendor's model, against the acceptance criteria. The Reviewer cannot approve |
| F4 | Owner-only merge | A test proves that no agent identity can merge or push to the default branch |
| F5 | One coordinator | The owner talks to the Chief of staff. It routes each request to the persona that owns it, follows up, and escalates with options; each persona does and checks its own work (D-123) |
| F6 | Needs-you brief | A daily brief lists only what is ready to merge, what awaits a decision and what the agents gave up on. It reaches the owner's phone |
| F7 | Stop switch and limits | One action stops all agent work. Concurrency, run-time, daily and spend caps are on by default. Status: stop switch works live (D-108); hard spend caps per persona built and tested offline (D-128), live run pending |
| F8 | Conversation | The owner can ask any crew member questions in Mattermost. Replies never authorise anything |
| F9 | Install and connect | On a Mac mini, the agent-guided installation finishes in about an hour. Connecting a repository applies labels, rules and workflows, and checks the repository is ready for agents (tests, CI, build instructions) |
| F10 | Bring your own models | Works with an OpenAI-compatible endpoint reachable from GitHub. Builder and reviewer models are configured separately, from different model families where possible. A native local model can serve the Hermes profiles |
| F11 | Weekly plan and review | The owner sets a mission and up to three goals. A weekly review reports progress and proposes priorities across repositories |
| F12 | User feedback into the backlog | Feedback in issues and discussions is classified and linked, with draft replies for the owner to post |
| F13 | Ship, then tell | Each release gets drafted notes (Release) and an announcement (Marketing). The owner publishes |
| F14 | Spend in view | Spend and runs per persona appear in the brief, with an alert near each cap. Status: the brief's SPEND section and the #decisions spend alerts are built and tested offline (D-128), live run pending |
| F15 | Long-running work | Investigations and multi-step work run as linked cards, with ledgers and progress updates |
| F16 | Recovery | The board and service data are backed up nightly off the machine, and a documented restore takes under an hour |
| F17 | Research before building | A proposal from the owner, engineering or users becomes a sourced research brief with a recommendation, in the HQ repository, before any spec is written |
| F18 | Writing about the work | On request, a release or a body of merged work gets a blog post or write-up drafted from the record (merged pull requests, release notes, decisions), with every claim traceable to it. Drafts arrive in the HQ or site repository. The owner edits and publishes |
| F19 | Sharing and response tracking | For something that shipped, drafts of a short post adapted to each venue the owner chooses (LinkedIn, Hacker News, Reddit, a project forum), and a record in the HQ repository of the responses the owner brings back, summarised as feedback for Product. No agent posts, replies or sends anything |
| F20 | Upstream contributions | For any public GitHub project, the owner gets a contribution profile to approve by merging (rules quoted, AI-usage policy, sign-off, responsiveness, and contribute, not now or no), and a weekly shortlist of the most useful issues with evidence. Read-only upstream: the owner publishes every upstream action from their own fork. Then a spec in the crew's fork, the normal build and independent review there, an explainer for the owner, and `deftfolk contribute` to propose, push review rounds and reply as the owner, with maintainer feedback turned into review rounds. Status: Phases A to C built and tested offline (D-131, D-132) |

## After v1

| Deferred | Reason |
|---|---|
| Architect, SRE, separate Support bot | Personas, not stack. They fit the architecture as more profiles or workflows. |
| Front desk (AgentRB) | Faces the public, so it needs its own trust boundary. |
| Posting or replying on the owner's behalf, bookkeeping, legal | Posting speaks for the owner and money moves need strong safeguards and a durable engine outside GitHub. Marketing and Sales draft; the owner publishes. |
| Email and social integrations | New channels bring new risks. |
| A richer office view | Deferred by D-141; Temporal's read-only workflow view covers it for now. |
| Earned autonomy (work without explicit approval) and auto-merge | Need measured evidence first. |
| Multiplayer | Single owner (D-03). |
| Product packs (alt-infra as the first) | The interface is designed in, but built later. |

## Success measures

`deftfolk outcomes` reports the GitHub-measurable ones; [validation.md](validation.md) is the kit for testing them with outside developers.

| Measure | Target |
|---|---|
| Installation to first merged agent pull request | Same day |
| Owner minutes per merged agent pull request | Under 10 |
| Agent pull requests merged without owner edits | At least 50% after two weeks |
| Agent changes still in place after a month | Tracked |
| Unauthorised actions | Zero |
| Days with a delivered brief | Every day |
| Process overhead (permission requests and spawned agents per card) | Within the process budget |
