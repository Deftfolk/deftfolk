# Deftfolk product definition

Status: draft for owner review (G0). Decisions are in [decisions.md](decisions.md); the system is in [architecture.md](architecture.md); what using it is like is in [experience.md](experience.md).

## Problem

A builder working alone has two jobs: running the business around what they make, and making it. They research what is worth building, position it, find and talk to customers, write the launch, answer users, and also specify, build, review and ship. AI tools help with pieces, but nobody runs the whole loop, so the owner is the bottleneck and the only connection between the pieces. Most agent products automate only the engineering half.

## User

One **owner**: a builder with something to sell and GitHub repositories to build it in, access to models (a subscription, API keys or a local model), working on a Mac. There is no second person (D-03).

## Promise

> A business crew works out what is worth doing and tells the world; an engineering crew builds and ships it. You talk to them in chat and approve what matters.

Deftfolk is **the crew you own and control**. It runs on your Mac with any model, and GitHub enforces your authority on both sides: business work and code are drafts until you merge them.

## Rules that hold everywhere

1. **The owner decides.** Agents never approve their own work, merge, publish, deploy or raise limits. GitHub enforces this, not prompts.
2. **GitHub is the record.** All work state lives in issues and pull requests.
3. **Anything public is a draft** until the owner publishes it.
4. **Built from existing tools**: configuration, not new services.
5. **Better models before more agents**, and no process for its own sake.

## The loop: two sides, two handoffs

```
 BUSINESS      Decide → Research ─┐                    ┌─→ Launch → Sell → Learn ─┐
                  ▲            the spec           the release                    │
                  │               ▼                    │                         │
 ENGINEERING      │             Build → Review → Merge → Release                 │
                  └──────────────────── decide again ◄──────────────────────────┘
```

- **Business to engineering: the spec.** "This is worth building; here is how we will know it works." Product writes it from research and evidence; the owner approves it with `agent:ready`.
- **Engineering to business: the release.** "It shipped; now tell people and learn from them." Release drafts the release; Marketing drafts the launch; Sales tells the prospects who asked for it.

The owner sets direction and approves at both handoffs. The Chief of staff runs the week across both sides.

## The crew

| Side | Member | Responsible for | Works in | Kind | v1 |
|---|---|---|---|---|---|
| — | **Owner** (human) | Direction (mission, goals), approving specs and drafts, merging, publishing, anything that speaks or spends for the business | Mattermost, GitHub | Human | ✅ |
| Both | **Chief of staff** | The owner's single point of contact. Routes each request as one card to the persona that owns it (the owner's words verbatim), follows work through, daily brief, escalation with options. Drafts nothing itself except the release run (D-123) | Mattermost, board | Bot (Hermes) | ✅ |
| Business | **Product** | Direction (`hq/goals.md`), research questions and what to do with the briefs, strategy and priorities, specs, user feedback, the weekly review against the goals. Hands research to the Researcher on the board (D-123) | HQ repository, product repositories (issues), board | Bot (Hermes) + Researcher (low-trust Hermes profile) | ✅ (research: next) |
| Business | **Marketing** | Positioning and messaging, website and README copy, content calendar, launch plans, announcements | HQ repository: reads its own sources read-only; drafts reach `hq/marketing/` as pull requests through the draft outbox (D-123) | Low-trust Hermes profile, no App, read-only GitHub (D-121, D-123) | built; live test pending |
| Business | **Sales** | Ideal customer profile, prospect research from public sources, the pipeline, outreach and follow-up drafts. Never sends anything | HQ repository (private) | Bot | next |
| Engineering | **Engineer** | One approved issue at a time as a pull request with tests | Product repositories | Worker (gh-aw) | ✅ |
| Engineering | **Reviewer** | Independent review against the acceptance criteria, on another vendor's model; cannot approve | Product repositories | Worker (gh-aw) | ✅ |
| Engineering | **Release** | Draft release with notes from the merged pull requests | Product repositories | Worker (gh-aw) | ✅ |
| — | Automatic | CI, scanners, limits | GitHub | Automatic | ✅ |

**Where business work lives.** A private **HQ repository** holds the business side's record as plain Markdown: mission and goals, research briefs, positioning, the content calendar, the sales pipeline, the weekly reviews. Business agents propose changes as pull requests; the owner approves by merging, exactly like code. Anything that speaks to the outside world (a post, an email, a reply) is a draft the owner sends.

**Upstream contributions.** The owner can also contribute to public projects Deftfolk does not own. Product assesses a project on request ("should I contribute to owner/repo?") into a contribution profile the owner merges, and each week shortlists the most useful issues in the projects the owner approved in `hq/upstreams.md`. Upstream text is untrusted, nothing is written upstream, and a project that bans AI-assisted contributions is refused (D-131).

**Research.** Product researches before it specifies. A proposal, from the owner in chat, from the Engineer or Reviewer ("this could be a feature"), or from a cluster of user feedback, becomes a research card for Product, which sharpens it into one question and hands it to the Researcher on the board. A low-trust Researcher (a Hermes profile with only web search, page reading, planning and helpers, and no GitHub, board or memory tools) runs it against a private SearXNG search engine. It returns a brief (the problem and evidence, who has it, alternatives and competitors, value, effort and risks, and a recommendation: build, not now, or no). The draft outbox proposes the brief under `hq/research/` for the owner to merge, and Product checks it and turns a "build" into a spec for the owner to approve. Web content is untrusted input; the brief is a draft.

**Design discovery.** A substantial or ambiguous proposal ("should we keep X?", "X or Y?", adopting or replacing a component) is tested before anyone writes a spec. Product reads what the project already has (docs, decisions, code, earlier designs and briefs), states the problem apart from the proposed solution, checks each premise against the evidence, weighs doing nothing, and compares real approaches (normally no change, a minimal change, reuse of something that exists and a stronger long-term architecture) on the same ten criteria, then recommends one on the evidence, even when it is not what the owner proposed. Outside facts go to the Researcher. It asks the owner only what nothing written answers, one question at a time, and skips bug fixes and routine changes. The design document arrives as a `[draft]` pull request under `hq/designs/`; merging it records the decision, and later designs read it instead of asking again. Merging builds nothing: the owner then asks for the spec, which waits for `agent:ready` like any other (D-139).

## Roadmap by value

Deftfolk's value is in what it does for the owner, not in its components. Every feature traces to one of these, and work is ordered by which value it unlocks next.

| # | Value to the owner | Features | Status |
|---|---|---|---|
| V1 | **One conversation runs the whole loop**, business and engineering, from "should we build this?" to "the launch post is ready" | F5, F8, F15; the two sides and their handoffs | Engineering side works; business side next |
| V2 | **Nothing to chase**: the inbox holds only decisions, each one click away | F2, F6; the #decisions and #crew split, spec-ready notices | Brief works; the inbox split is next |
| V3 | **Research before building**: sourced recommendations, so the crew builds the right things | F17 | Next (Hermes Researcher) |
| V4 | **Ship, then tell**: every release becomes a launch draft and a note to the prospects who asked | F13, F18, F19 | Release drafts work; launch and sales next |
| V5 | **A weekly review against your goals**, with proposed priorities | F11, F12 | Works |
| V6 | **Trust by design**: authority enforced by GitHub, independent review on another vendor's model, a stop switch, hard spend caps, self-hosted with any model | F1–F4, F7, F10, F16 | Works and audited (D-108); spend caps built offline (D-128); endpoint exposure open (D-109) |
| V7 | **A view of the office**: everything in progress and what it waits on | F14, F15; Temporal's workflow view | Next, with the Temporal process layer (D-112) |
| V8 | **Packaged**: a safe, opinionated setup installed in about an hour instead of wiring projects together | F9 | Works for an expert; owner-led install next |

**Order of work (D-127):** reliability and trust first: the Temporal process layer, model fallback (D-125), the Researcher's own container (D-126), then hard spend caps (F14, F7; built offline in D-128, live run pending). Then customer zero and the three positioning tests, before more personas (Sales). Every step is measured against the success measures below.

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
| F18 | Marketing drafts | Positioning, website copy and a launch plan exist as drafts in the HQ or site repository; each release gets a launch post draft. The owner publishes |
| F19 | Sales pipeline | An ideal customer profile and a pipeline of prospects from public sources live in the private HQ repository, with outreach and follow-up drafts. Nothing is sent by an agent |
| F20 | Upstream contributions | For any public GitHub project, the owner gets a contribution profile to approve by merging (rules quoted, AI-usage policy, sign-off, responsiveness, and contribute, not now or no), and a weekly shortlist of the most useful issues with evidence. Read-only upstream: the owner publishes every upstream action from their own fork. Then a spec in the crew's fork, the normal build and independent review there, an explainer for the owner, and `deftfolk contribute` to propose, push review rounds and reply as the owner, with maintainer feedback turned into review rounds. Status: Phases A to C built and tested offline (D-131, D-132) |

## After v1

| Deferred | Reason |
|---|---|
| Architect, SRE, separate Support bot | Personas, not stack. They fit the architecture as more profiles or workflows. |
| Front desk (AgentRB) | Faces the public, so it needs its own trust boundary. |
| Sending outreach, bookkeeping, legal | Sending speaks for the owner and money moves need strong safeguards and a durable engine outside GitHub. Sales and Marketing draft; the owner sends. |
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
