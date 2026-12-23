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
| **#decisions** | The inbox: only things that need the owner | Chief of staff, PM | Keep notifications on. Empty means nothing needs you |
| **#crew** | The activity feed: started, shipped, FYI | Chief of staff, PM | Muted; glance when curious |
| **DM with the PM** | Optional product conversations (shape an idea, refine a spec) | Owner and PM | Only when the owner wants to think out loud about product |

Every #decisions post follows one shape: **what** (one line), **why it needs you**, **one link**, and **what happens if you do nothing**. A post that does not need the owner goes to #crew.

## The personas

The owner meets two of them in conversation. The other three are workers the owner sees only through their results in GitHub; the Chief of staff speaks for them.

| Persona | Role | Responsible for | Not responsible for | Where the owner meets it | Voice |
|---|---|---|---|---|---|
| **Owner** (human) | Decides | Direction (mission, goals), approving work, merging, publishing, limits | Coordinating, chasing, checking agent output line by line | — | — |
| **Chief of staff** | The front door and coordinator | Understanding requests, routing them, following work to the end, the daily brief, escalating with options, starting a release draft when asked | Specs, code, reviews, any authority | DM (always), #decisions, #crew | Short, factual, always with links and evidence |
| **PM** | Product judgement | Turning requests and feedback into testable specs, triaging outside feedback with draft replies, the weekly plan and review against the goals | Building, approving, replying to users in public | #decisions (specs ready, feedback, weekly review), optional DM | Clear and user-centred; proposes, never decides |
| **Engineer** (worker) | Builds | One approved issue at a time as a pull request with tests; fixes when asked | Choosing work, merging | GitHub pull requests | Pull request descriptions |
| **Reviewer** (worker) | Checks independently | Judging each acceptance criterion with evidence, on a different vendor's model | Approving, fixing | GitHub reviews | Verdict with file-and-line evidence |
| **Release & Growth** (worker) | Ships, then tells | Draft release notes and an announcement pull request | Publishing | GitHub releases and pull requests | Plain, no hype, only what merged |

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

1. The Chief of staff hands the conversation to the PM, who drafts a mission and up to three goals in the thread.
2. The owner puts them into the HQ issue in GitHub. Only the owner's edits count (D-108), so the PM drafts and the owner commits.
3. The weekly review measures progress against them from then on.

Support: `weekly-review` reads goals. **Gap:** no skill to draft direction from a conversation; today the owner must know to edit the HQ issue.

### J2 Idea to shipped change (the core loop)

Start: Mattermost DM ("we need X").

1. The Chief of staff restates it and hands it to the PM (`conversation` skill, Spec card).
2. The PM opens a spec issue (`write-spec`).
3. **#decisions:** "Spec ready: X. Approve to build: [issue]". The owner adds `agent:ready` in GitHub.
4. Engineer builds, Reviewer reviews, the Chief of staff follows up (`delivery-loop`). Progress goes to **#crew**.
5. **#decisions:** "Ready to merge: X, tests and review passed: [PR]". The owner merges in GitHub.
6. **#crew:** "Shipped X".

Support: `conversation`, `write-spec`, `delivery-loop`. **Gaps:** step 3 does not happen; a finished spec is mentioned only in the next daily brief or when asked. "Started" reports go to #decisions today, which makes the inbox noisy; they belong in #crew.

### J2b The owner writes the idea in GitHub

Start: GitHub. The owner opens a rough issue directly, for example from the GitHub app on the phone.

1. The PM picks it up and turns it into a spec in place (criteria, size, priority, `triage:done`).
2. Then J2 from step 3.

Support: none. **Gap:** owner-written issues are ignored by the feedback job by design, and `write-spec` only works from cards (AT-04 not implemented).

### J3 "What's going on?"

Start: Mattermost, or the daily brief arriving.

Support: `conversation` (grounded answers with links), `needs-you-brief` (daily in #decisions and on the HQ issue). Complete for v1. Later: one status view the owner can open any time (the board UI or a pinned summary).

### J4 A user reports something

Start: GitHub. Someone opens an issue.

1. The PM classifies it, links related issues and drafts a reply (`feedback-triage`).
2. **#decisions:** the summary, the draft reply and one recommended next step.
3. The owner posts the reply in GitHub, or says "spec it" to the Chief of staff, which becomes J2.

Support: `feedback-triage`, `conversation`. Live test pending (AT-17).

### J5 Ship it

Start: Mattermost ("release v1.2.0").

Support: `conversation` (release section), Release & Growth workflow. **#decisions:** "Draft release and announcement ready: [release] [PR]". Complete; proven live (AT-10).

### J6 Weekly plan

Start: arrives Monday in #decisions.

1. The PM's review: goals, what shipped, what waits on the owner, up to three proposed priorities.
2. The owner replies in the thread to discuss, and approves chosen items in GitHub.

Support: `weekly-review`. Proven live (AT-13). **Gap:** replies in the thread reach the PM only with a mention; the review should invite the reply explicitly.

### J7 Something is stuck

Start: #decisions ("Stuck: X, two fix rounds failed").

1. The post offers two or three options with a recommendation, each with the one GitHub step that enacts it (for example "close the PR and re-approve", "edit the criteria", "take it over yourself").

Support: `delivery-loop` reports stuck, failed, stalled and edited-after-approval. **Gap:** the options and their GitHub steps are not defined per situation; the report says what happened but not always what to do.

### J8 Stop everything

Start: terminal (`deftfolk stop`).

Support: proven live (D-108). **Open question:** should the owner be able to stop from Mattermost on the phone? Stopping only removes authority, so it is safe to allow from chat, but it needs a path that does not depend on the agents themselves.

## Customer zero: Deftfolk builds Deftfolk

Deftfolk's own repository becomes the first connected product. The owner uses J0 to J8 on Deftfolk's own backlog. That is the evidence for the success measures in product.md (owner minutes per merged pull request, merges without edits).

Two things must change first:

1. **The repository is private.** Owner-only merge depends on branch protection, which GitHub's free plan offers only on public repositories. Either make `Deftfolk/deftfolk` public or move to GitHub Pro.
2. **The crew must not run from the tree it edits.** Today skills, personas and scripts are mounted from the working copy. Once the crew changes its own repository, a merged pull request would change its own behaviour immediately. The running crew should mount a checked-out release (a tag the owner publishes), and an update is a deliberate `deftfolk upgrade`.

## Skill coverage

| Journey | Persona | Skill | Status |
|---|---|---|---|
| J0 first run | Chief of staff | `onboarding` | **Missing** |
| J1 direction | PM | `set-direction` (draft mission and goals for the owner to commit) | **Missing** |
| J2 request to spec | Chief of staff, PM | `conversation`, `write-spec` | Exists |
| J2 spec ready → owner | Chief of staff | `delivery-loop` (spec-ready notice) | **Missing** |
| J2 build to merge | Chief of staff | `delivery-loop` | Exists; route progress to #crew |
| J2b owner issue to spec | PM | `write-spec` (from an issue, not only a card) | **Missing** |
| J3 status | Chief of staff | `conversation`, `needs-you-brief` | Exists |
| J4 feedback | PM | `feedback-triage` | Exists; live test pending |
| J5 release | Chief of staff | `conversation` | Exists |
| J6 weekly | PM | `weekly-review` | Exists; invite the reply |
| J7 stuck | Chief of staff | `delivery-loop` (options per situation) | **Partial** |
| J8 stop | Owner | CLI | Exists; chat path open |

## What to build next, in order

1. **Customer zero prerequisites:** repository visibility or plan, and running the crew from a release.
2. **The front door:** the #decisions vs #crew split, the one-shape decision posts, and the spec-ready notice (J2).
3. **J0 and J1:** onboarding and set-direction, so the first hour feels like meeting a crew, not configuring one.
4. **J2b and J7:** specs from owner issues, and option sets for stuck work.
5. Then dogfood for two weeks on Deftfolk's own backlog, measure, and only then return to S8.
