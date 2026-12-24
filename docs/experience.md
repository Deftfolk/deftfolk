# Deftfolk experience

Status: draft for owner review. [product.md](product.md) defines what the crew does. This document defines what working with it is like: where each journey starts, what the owner sees, and what each persona is responsible for. Deftfolk is its own first customer (customer zero).

## The experience in one sentence

> You talk to your crew in Mattermost, you decide in GitHub, and you never have to go looking for what needs you.

## Three surfaces, three jobs

| Surface | Job | The owner goes there to | Never used for |
|---|---|---|---|
| **Mattermost** | The front door: conversation and attention | Say what they want, ask what is happening, receive what needs them | Authority. A message never approves, merges or publishes |
| **GitHub** | The record and the authority | Approve (`agent:ready`), merge, publish a release, edit the goals | Being the place the owner has to watch |
| **Terminal** | The operator console | Install, connect a repository, stop, recover | Day-to-day work. After install, the owner should rarely need it |

A journey starts where the owner's **intent** is, and ends where the **authority** is:

- Intent in words ("we need…", "what's blocked?", "ship it") starts in **Mattermost**.
- Intent from outside users (a bug report, a request) starts in **GitHub**, where users already are.
- Every decision ends in **GitHub** with one click. Every message that asks the owner to act carries exactly one link to the exact place to do it.

## Mattermost layout

Few places, each with one meaning.

| Place | Meaning | Who posts | Owner habit |
|---|---|---|---|
| **DM with the Chief of staff** | The front door. Conversations, requests, questions | Owner and Chief of staff | Start everything here |
| **#decisions** | The inbox: only things that need the owner | Chief of staff, Product, Marketing, Sales | Keep notifications on. Empty means nothing needs you |
| **#crew** | The activity feed: started, shipped, FYI | Chief of staff, business crew | Muted; glance when curious |
| **DM with Product, Marketing or Sales** | Optional conversations with a business persona (shape an idea, a launch, a pitch) | Owner and that persona | Only when the owner wants to think something through |

Every #decisions post follows one shape: **what** (one line), **why it needs you**, **one link**, and **what happens if you do nothing**. A post that does not need the owner goes to #crew.

## The personas

Two sides, joined by the spec and the release (see [product.md](product.md)). The owner talks to the Chief of staff, which routes to either side; the business personas post their drafts to #decisions, and the engineering workers are seen only through their results in GitHub.

| Persona | Role | Responsible for | Not responsible for | Where the owner meets it | Voice |
|---|---|---|---|---|---|
| **Owner** (human) | Decides | Direction (mission, goals), approving work, merging, publishing, limits | Coordinating, chasing, checking agent output line by line | — | — |
| **Chief of staff** | The front door and coordinator | Understanding requests, routing them, following work to the end, the daily brief, escalating with options, starting a release draft when asked | Specs, code, reviews, any authority | DM (always), #decisions, #crew | Short, factual, always with links and evidence |
| **Product** (business side) | Product judgement and research | Researching proposals (from the owner, engineering and users) with the Researcher, turning evidence into testable specs, triaging outside feedback with draft replies, the weekly plan and review against the goals | Building, approving, replying to users in public | #decisions (research briefs, specs ready, feedback, weekly review), optional DM | Evidence first; proposes, never decides |
| **Engineer** (worker) | Builds | One approved issue at a time as a pull request with tests; fixes when asked | Choosing work, merging | GitHub pull requests | Pull request descriptions |
| **Reviewer** (worker) | Checks independently | Judging each acceptance criterion with evidence, on a different vendor's model | Approving, fixing | GitHub reviews | Verdict with file-and-line evidence |
| **Release** (engineering worker) | Ships | Draft release notes from the merged pull requests | Publishing, announcing | GitHub releases | Plain, only what merged |
| **Marketing** (business side) | Tells the world | Positioning and messaging, website and README copy, content calendar, launch plans, the announcement for each release | Publishing, posting, spending | #decisions (drafts ready), drafts as pull requests to the HQ or site repository | Clear, specific, no hype |
| **Sales** (business side) | Finds and keeps customers | Ideal customer profile, prospect research from public sources, the pipeline, outreach and follow-up drafts, telling prospects when what they asked for ships | Sending anything, promising features, prices or dates | #decisions (follow-ups due, drafts ready), the private HQ repository | Personal, concise, never pushy |

## Journeys

Each journey lists where it starts, the steps across surfaces, and how today's skills support it. **Gap** marks what is missing for the experience to feel finished.

### J0 First run: from install to "your crew is ready"

Start: terminal, guided by the bring-up skill. End: Mattermost.

1. The owner installs and connects a repository (`deftfolk-bringup`).
2. The Chief of staff greets the owner by DM: what it can do, the three surfaces, and the first step: "tell me what this project is for".
3. That conversation becomes the mission and goals (J1).

Support: bring-up skill. **Gap:** no first-run greeting or onboarding conversation; the owner meets an empty chat.

### J1 Set direction

Start: Mattermost DM ("this project is for…", "this month I want…").

1. The Chief of staff hands the conversation to Product, which drafts a mission and up to three goals in the thread.
2. The owner puts them into the HQ issue in GitHub. Only the owner's edits count (D-108), so Product drafts and the owner commits.
3. The weekly review measures progress against them from then on.

Support: `weekly-review` reads goals. **Gap:** no skill to draft direction from a conversation; today the owner must know to edit the HQ issue.

### J2 Idea to shipped change (the core loop)

Start: Mattermost DM ("we need X").

1. The Chief of staff restates it and hands it to Product (`conversation` skill, Spec card).
2. Product opens a spec issue (`write-spec`).
3. **#decisions:** "Spec ready: X. Approve to build: [issue]". The owner adds `agent:ready` in GitHub.
4. Engineer builds, Reviewer reviews, the Chief of staff follows up (`delivery-loop`). Progress goes to **#crew**.
5. **#decisions:** "Ready to merge: X, tests and review passed: [PR]". The owner merges in GitHub.
6. **#crew:** "Shipped X".

Support: `conversation`, `write-spec`, `delivery-loop`. **Gaps:** step 3 does not happen; a finished spec is mentioned only in the next daily brief or when asked. "Started" reports go to #decisions today, which makes the inbox noisy; they belong in #crew.

### J2b The owner writes the idea in GitHub

Start: GitHub. The owner opens a rough issue directly, for example from the GitHub app on the phone.

1. Product picks it up and turns it into a spec in place (criteria, size, priority, `triage:done`), keeping the owner's words under **Original request**. If it is vague, a duplicate or more than one change, Product asks one question with options and adds `needs:owner`.
2. Then J2 from step 3.

Support: the feedback job lists the owner's unlabelled issues from the last 14 days as `IDEAS`, and `write-spec` works from them as well as from cards (D-120). Labelled or older owner issues are left alone; ask the Chief of staff in chat to spec one. Live test pending.

### J3 "What's going on?"

Start: Mattermost, or the daily brief arriving.

Support: `conversation` (grounded answers with links), `needs-you-brief` (daily in #decisions and on the HQ issue). Complete for v1. Later: one status view the owner can open any time (the board UI or a pinned summary).

### J4 A user reports something

Start: GitHub. Someone opens an issue.

1. Product classifies it, links related issues and drafts a reply (`feedback-triage`).
2. **#decisions:** the summary, the draft reply and one recommended next step.
3. The owner posts the reply in GitHub, or says "spec it" to the Chief of staff, which becomes J2.

Support: `feedback-triage`, `conversation`. Live test pending (AT-17).

### J5 Ship it

Start: Mattermost ("release v1.2.0").

Support: `conversation` (release section), Release workflow. **#decisions:** "Draft release and announcement ready: [release] [PR]". Proven live (AT-10). **Next:** after the owner publishes, the Chief of staff offers a Marketing launch post (`announce`, J10); the release run's own announcement pull request remains until the two are merged into one path. Sales drafts a note to each prospect who asked for what shipped.

### J6 Weekly plan

Start: arrives Monday in #decisions.

1. Product's review: goals, what shipped, what waits on the owner, up to three proposed priorities.
2. The owner replies in the thread to discuss, and approves chosen items in GitHub.

Support: `weekly-review` (the review ends by inviting the owner to reply in the thread and naming how to reach Product: the `@pm` mention or the Product DM). The review itself was proven live (AT-13); the invitation to reply is not yet tested live.

### J7 Something is stuck

Start: #decisions ("Stuck: X, two fix rounds failed").

1. The post offers two or three options with a recommendation, each with the one GitHub step that enacts it (for example "close the PR and re-approve", "edit the criteria", "take it over yourself").

Support: `delivery_state.py` attaches a fixed set of 2 or 3 options to each stuck situation (stuck per reason, failed, review-failed, needs-owner, stalled), and the `delivery-loop` skill words each option with its one GitHub step (D-120). "Retry" means removing and re-adding `agent:ready`: attempts count only from the owner's latest approval. Live test pending.

### J8 Stop everything

Start: terminal (`deftfolk stop`).

Support: proven live (D-108). **Open question:** should the owner be able to stop from Mattermost on the phone? Stopping only removes authority, so it is safe to allow from chat, but it needs a path that does not depend on the agents themselves.

### J9 Is this worth building? (research)

Start: a proposal. From the owner in Mattermost ("should we add team accounts?"), from engineering (the Engineer or Reviewer notes "this could be a feature" on a pull request, labelled `proposal`), or from a cluster of user feedback.

1. The Chief of staff opens a research card for Product.
2. The Researcher (a low-trust Hermes profile with web search and no write tools) researches it: who has the problem, how others solve it, evidence of demand, effort and risks.
3. Product writes the brief into the HQ repository as a pull request: evidence with sources, and a recommendation (build, not now, or no).
4. **#decisions:** "Research: team accounts. Recommendation: not now, because… [brief]". The owner merges the brief to accept it, and says "spec it" to turn a "build" into J2.

Support: none yet. **Gap:** live test of the Researcher profile, and the research workflow that hands its brief to Product.

### J10 Tell the world (marketing)

Start: Mattermost ("we need a landing page", "plan the launch"), or a release (J5).

1. The Chief of staff reads the source files (`hq/goals.md`, the README, the merged positioning, the release notes) and opens a `Marketing:` card with them.
2. Marketing (a low-trust Hermes profile with no GitHub, board, memory or web tools, D-121) drafts positioning, a launch plan or a launch post, grounded only in that material.
3. The Chief of staff relays the draft verbatim through `propose-draft` (`persona: marketing`), so it arrives as a pull request under `hq/marketing/`. **#decisions:** "Draft ready: launch post for v1.2 [PR]".
4. The owner edits and merges, then publishes it themselves.

Support: the Marketing profile and its `positioning`, `launch-plan` and `announce` skills; `conversation` (Marketing drafts section). Conformance-tested offline; live test pending. **Gap:** website and page copy in a site repository (drafts reach only `hq/` today), and an automatic "draft ready" notice when the card completes (the Chief of staff checks the card when the owner next writes).

### J11 Find and keep customers (sales)

Start: Mattermost ("who should we sell this to?", "follow up with the people who asked about exports").

1. Sales keeps an ideal customer profile and a pipeline in the private HQ repository, built from public sources and the owner's notes.
2. It drafts outreach and follow-ups. **#decisions:** "3 follow-ups due; drafts ready [PR]".
3. The owner sends them. When a requested feature ships, Sales drafts the "it's live" note to the prospects who asked.

Support: none yet. **Gap:** the Sales persona and its `ideal-customer`, `pipeline` and `outreach-draft` skills. Personal data stays in the private HQ repository and is minimised.

## Customer zero: Deftfolk builds Deftfolk

Deftfolk's own repository becomes the first connected product. The owner uses J0 to J8 on Deftfolk's own backlog. That is the evidence for the success measures in product.md (owner minutes per merged pull request, merges without edits).

Two things must change first:

1. **The repository is private.** Owner-only merge depends on branch protection, which GitHub's free plan offers only on public repositories. Either make `Deftfolk/deftfolk` public or move to GitHub Pro.
2. ~~**The crew must not run from the tree it edits.** Today skills, personas and scripts are mounted from the working copy. Once the crew changes its own repository, a merged pull request would change its own behaviour immediately. The running crew should mount a checked-out release (a tag the owner publishes), and an update is a deliberate `deftfolk upgrade`.~~ Done (D-119).

## Skill coverage

| Journey | Persona | Skill | Status |
|---|---|---|---|
| J0 first run | Chief of staff | `onboarding` | Exists |
| J1 direction | Chief of staff | `conversation` (drafts `hq/goals.md` through `propose-draft`; merging approves it) | Exists; proven live (Deftfolk #29) |
| J2 request to spec | Chief of staff, Product | `conversation`, `write-spec` | Exists |
| J2 spec ready → owner | Chief of staff | `delivery-loop` (spec-ready notice) | Exists (D-114) |
| J2 build to merge | Chief of staff | `delivery-loop`, `activity_feed.py` (progress to #crew) | Exists (D-114) |
| J2b owner issue to spec | Product | `write-spec` (from an issue, not only a card), via the feedback job's `IDEAS` | Exists (D-120); live test pending |
| J3 status | Chief of staff | `conversation`, `needs-you-brief` | Exists |
| J4 feedback | Product | `feedback-triage` | Exists; live test pending |
| J5 release | Chief of staff | `conversation` | Exists |
| J6 weekly | Product | `weekly-review` | Exists; the reply invitation is untested live |
| J7 stuck | Chief of staff | `delivery-loop` (options per situation) | Exists (D-120); live test pending |
| J8 stop | Owner | CLI | Exists; chat path open |
| J9 research | Researcher | `deep-research` (Researcher profile, D-116) | **Partial**: nothing yet routes the owner's question to the Researcher or turns its brief into a draft |
| J10 marketing | Marketing (low-trust profile, D-121), Chief of staff | `positioning`, `launch-plan`, `announce`; `conversation` relays drafts through `propose-draft` | Exists; live test pending |
| J11 sales | Sales | `ideal-customer`, `pipeline`, `outreach-draft` | **Missing** |

## What to build next, in order

1. **Customer zero prerequisites:** repository visibility or plan. ~~Running the crew from a release.~~ Done (D-119): `deftfolk upgrade <tag>`.
2. ~~**The front door:** the #decisions vs #crew split, the one-shape decision posts, and the spec-ready notice (J2).~~ Done (D-114).
3. ~~**J0 and J1:** onboarding and set-direction, so the first hour feels like meeting a crew, not configuring one.~~ Done (D-115).
4. **The business side:** the HQ repository, Product's research (J9), then Marketing (J10) and Sales (J11).
5. ~~**J2b and J7:** specs from owner issues, and option sets for stuck work.~~ Done offline (D-120); live test pending.
6. Then dogfood for two weeks on Deftfolk's own backlog, measure, and only then return to S8.
