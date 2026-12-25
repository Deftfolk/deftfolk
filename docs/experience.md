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
| **#team** | Where the owner asks and the team discusses, one thread per request (D-158; `#crew` before D-159) | Owner and every persona bot, by mention | Post a request; follow its thread |
| **#activity** | The automatic feed: started, opened, shipped, FYI (D-159) | Chief of staff (its feed job and the delivery workflow) | Muted when created; glance when curious |
| **DM with a persona** | A private conversation with one persona (shape an idea, a write-up, a post) | Owner and that persona | Only when the owner wants to think something through |

Every #decisions post follows one shape: **what** (one line), **why it needs you**, **one link**, and **what happens if you do nothing**. A post that does not need the owner goes to #activity. The feed never posts into #team, so #team holds only conversation.

**From a direct message to the team (D-159).** In a direct message no other bot can see the conversation or be notified. When the Chief of staff or Product needs another role there, it ends its reply with one line, `Team thread: <usernames> | <question>`, and its own script-only job (`team-handoff`, every minute, no model) opens a root post in #team from that persona's bot: the teammates mentioned, its question and the owner's words, escaped. It replies in the direct message with the link, and the conversation continues in the thread. The root's props name the owner's direct-message post, and the binder reads that post back before results or delivery updates follow the request into the thread (`thread_binding.check`): the post must be live and the owner's, in the direct channel between the owner and the root's author, and the author a crew bot. Every other persona has no jobs (low-trust profiles, D-121), so in a direct message it names the teammates and the question and asks the owner to post it in #team.

**Mattermost's own assistant is off (D-159).** Mattermost ships an AI plugin ("Agents", `mattermost-ai`) with its own bots and assistant identity. Beside the crew it would be a second assistant answering in the same place, with its own model access and none of the crew's authority rules, so `mattermost-setup` disables it, keeps Playbooks disabled and leaves Calls as it is. Threads are always collapsed into the Threads view (`CollapsedThreads: always_on`) and the owner follows every thread they post in (`ThreadAutoFollow`). Setup also files the owner's sidebar into "Team" (#team, #cases, #decisions) and "Feeds" (#activity, #ops) once, without undoing the owner's own arrangement later.

Nothing to chase (V2): a decision still waiting after a day comes back once as "Reminder, waiting 1 day: …", and after three days once more as "Escalation, waiting 3 days: …", the same post with the same options. Then it stays quiet. Acting (adding the label, merging, closing) stops it, and nothing is posted while the office is stopped. Outbox `[draft]` pull requests waiting for a merge are reminded the same way (D-129).

## The personas

One loop, started by the spec and closed by the release (see [product.md](product.md)). The owner talks to the Chief of staff, which routes each request as one card to the persona that owns it (D-123); each persona gathers its own inputs and checks its own work, its drafts arrive as pull requests through the draft outbox, and the engineering workers are seen only through their results in GitHub.

| Persona | Role | Responsible for | Not responsible for | Where the owner meets it | Voice |
|---|---|---|---|---|---|
| **Owner** (human) | Decides | Direction (mission, goals), approving work, merging, publishing, limits | Coordinating, chasing, checking agent output line by line | — | — |
| **Chief of staff** | The front door and coordinator | Understanding requests, routing them, following work to the end, the daily brief, escalating with options, starting a release draft when asked | Specs, goals, research, marketing copy, gathering another persona's sources, relaying drafts, code, reviews, any authority | DM (always), #decisions, #team, #activity | Short, factual, always with links and evidence |
| **Product** | Product judgement and research | Direction (`hq/goals.md`), research questions handed to the Researcher on the board and acting on the briefs, turning evidence into testable specs, triaging outside feedback with draft replies, the weekly plan and review against the goals | Building, approving, replying to users in public | #decisions (research briefs, specs ready, feedback, weekly review), optional DM | Evidence first; proposes, never decides |
| **Engineer** (worker) | Builds | One approved issue at a time as a pull request with tests; fixes when asked | Choosing work, merging | GitHub pull requests | Pull request descriptions |
| **Reviewer** (worker) | Checks independently | Judging each acceptance criterion with evidence, on a different vendor's model | Approving, fixing | GitHub reviews | Verdict with file-and-line evidence |
| **Release** (engineering worker) | Ships | Draft release notes from the merged pull requests | Publishing, announcing | GitHub releases | Plain, only what merged |
| **Marketing** | Writes about the work | Blog posts, write-ups, README copy and the announcement for each release, drafted from the record of what shipped | Publishing, posting, spending, claims the record does not support | #decisions (drafts ready), drafts as pull requests to the HQ or site repository | Clear, specific, no hype |
| **Sales** | Shares what shipped | Drafts of short posts adapted to each venue the owner chooses (LinkedIn, Hacker News, Reddit, a project forum), and a record of the responses the owner brings back, summarised for Product | Posting, replying or sending anything, promising features or dates | #decisions (drafts ready), the private HQ repository | Plain, specific, written for the venue |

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

1. The Chief of staff routes the owner's words, verbatim, as one `Draft: hq/goals.md` card to Product.
2. Product (`set-direction`) reads the README and the repository, drafts a one-sentence mission and at most three goals, each with evidence of when it is met, checks the draft, and returns it as the card result.
3. The draft outbox proposes it unchanged through `propose-draft` (`persona: product`), so it arrives as a `[draft]` pull request for `hq/goals.md`. The owner edits and merges; merging approves it (D-115).
4. The weekly review measures progress against the merged goals from then on.

Support: `conversation` (routing), `set-direction`, the outbox contract (`draft_path.py`, D-123), `weekly-review`. **Gap:** the Temporal workflow that runs the outbox (D-112) is not built yet; until it is, a finished card waits on the board.

### J2 Idea to shipped change (the core loop)

Start: Mattermost DM ("we need X").

1. The Chief of staff restates it and hands it to Product (`conversation` skill, Spec card).
2. Product opens a spec issue (`write-spec`).
3. **#decisions:** "Spec ready: X. Approve to build: [issue]". The owner adds `agent:ready` in GitHub.
4. Engineer builds, Reviewer reviews, the delivery workflow follows up (D-124). Progress goes to **#activity**, and to the request's thread in #team (D-158).
5. **#decisions:** "Ready to merge: X, tests and review passed: [PR]". The owner merges in GitHub.
6. **#activity:** "Shipped X".

Support: `conversation`, `write-spec`, the delivery workflow (D-124). **Gaps:** step 3 does not happen; a finished spec is mentioned only in the next daily brief or when asked. "Started" reports go to #decisions today, which makes the inbox noisy; they belong in #activity.

### J2b The owner writes the idea in GitHub

Start: GitHub. The owner opens a rough issue directly, for example from the GitHub app on the phone.

1. Product picks it up and opens a new spec issue that links it (`From the owner's idea #N`; criteria, size, priority, `triage:done`), keeping the owner's words under **Original request**, comments the link on the idea and labels it `triage:specced`. The owner approves the new spec, never PM text in their own issue (D-120 update). If it is vague, a duplicate or more than one change, Product asks one question with options and adds `needs:owner`.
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

Support: `conversation` (release section), Release workflow. **#decisions:** "Draft release and announcement ready: [release] [PR]". Proven live (AT-10). **Next:** after the owner publishes, the Chief of staff offers a Marketing write-up or announcement (`announce`, J10); the release run's own announcement pull request remains until the two are merged into one path. Later, Sales can draft posts to share it (J11).

### J6 Weekly plan

Start: arrives Monday in #decisions.

1. Product's review: goals, what shipped, what waits on the owner, up to three proposed priorities.
2. The owner replies in the thread to discuss, and approves chosen items in GitHub.

Support: `weekly-review` (the review ends by inviting the owner to reply in the thread and naming how to reach Product: the `@pm` mention or the Product DM). The review itself was proven live (AT-13); the invitation to reply is not yet tested live.

### J7 Something is stuck

Start: #decisions ("Stuck: X, two fix rounds failed").

1. The post offers two or three options with a recommendation, each with the one GitHub step that enacts it (for example "close the PR and re-approve", "edit the criteria", "take it over yourself").

Support: the delivery workflow attaches a fixed set of 2 or 3 options to each stuck situation (stuck per reason, failed, the review outcomes `review-insufficient`, `review-unavailable` and `review-no-spec` (D-135; `review-failed` for runs started before it), needs-owner, stalled), each worded with its one GitHub step in `crew/process/posts.py` (D-120, D-124). "Retry" means removing and re-adding `agent:ready`: attempts count only from the owner's latest approval. Live test pending.

A persona card that crashed or timed out (for example during a model outage, when Hermes gives up after two failures) is re-queued by the supervisor workflow after 5, 15 and 45 minutes and 2 hours, within the persona's spend cap; only if it still fails does the owner get one post with options. Cards blocked on purpose (waiting for a pull request or for the owner) are never re-queued (D-129). Offline-tested; live test pending.

### J8 Stop everything

Start: terminal (`deftfolk stop`).

Support: proven live (D-108). **Open question:** should the owner be able to stop from Mattermost on the phone? Stopping only removes authority, so it is safe to allow from chat, but it needs a path that does not depend on the agents themselves.

### J9 Is this worth building? (research)

Start: a proposal. From the owner in Mattermost ("should we add team accounts?"), from engineering (the Engineer or Reviewer notes "this could be a feature" on a pull request, labelled `proposal`), or from a cluster of user feedback.

1. The Chief of staff routes the owner's words as one `Research:` card to Product.
2. Product (`research`) sharpens it into one question and opens `Research: <question>` for the Researcher on the board, plus a `Review research:` card for itself that waits on it.
3. The Researcher (a low-trust Hermes profile with web search and no write tools) researches it, checks the brief (recommendation, full links) and returns it as the card result.
4. The draft outbox proposes the brief as `hq/research/<slug>.md` (`persona: researcher`), a `[draft]` pull request the owner merges to accept it.
5. Product reviews the brief: no recommendation or no links means it failed and says so; a "build" for this repository becomes a spec issue (J2 from step 3), so nothing is built without `agent:ready`.

Support: `conversation`, `research`, `deep-research`, the outbox contract (D-123). Offline-tested. **Gap:** the outbox's Temporal workflow (D-112) and the live test of the Researcher profile.

### J10 Write about the work (Marketing)

Start: Mattermost ("write a post about the export work", "draft the announcement"), or a release (J5).

1. The Chief of staff routes the owner's words as one `Marketing: positioning`, `Marketing: launch <name>` or `Marketing: announce <tag>` card.
2. Marketing (a low-trust Hermes profile with read-only GitHub and no write tools, board, memory or web, D-121, D-123) reads its own sources (`hq/goals.md`, the README, the merged positioning, the release notes), drafts, and checks its draft before returning it.
3. The draft outbox proposes the result unchanged through `propose-draft` (`persona: marketing`), so it arrives as a pull request under `hq/marketing/`, with one line in #activity.
4. The owner edits and merges, then publishes it themselves.

Support: the Marketing profile and its `positioning`, `launch-plan` and `announce` skills; `conversation` (routing); the outbox contract. Conformance-tested offline; live test pending. **Gap:** website and page copy in a site repository (drafts reach only `hq/` today), and the outbox's Temporal workflow (D-112).

### J11 Share what shipped (Sales)

Start: Mattermost ("draft something for LinkedIn and Hacker News about the 0.4 release"), after a release or a write-up (J10).

1. Sales reads the release notes or the merged write-up and drafts one short post per venue the owner named, following each venue's norms. **#decisions:** "Posts for 2 venues ready [PR]".
2. The owner edits and posts them from their own accounts.
3. The owner pastes or links the responses that matter; Sales records them in the HQ repository and summarises them for Product as feedback (J4).

Support: none yet. **Gap:** the Sales persona and its skills for venue drafts and response tracking. No agent posts or replies; personal data in responses stays in the private HQ repository and is minimised.

### J12 Contribute to an upstream project

Start: Mattermost ("should I contribute to ai-openshell/openshell?", "find issues in my upstream projects"). Deftfolk does not own these projects: it only reads them, and the owner takes every upstream step from their own fork (D-131).

0. With no project in mind ("find an upstream project I can contribute to around agent sandboxes"), the Chief of staff routes a `Research: upstream candidates for <topic>` card. Product asks the Researcher for a shortlist, fitted to the owner's own `hq/profile.md`, and reviews it. **#decisions** (about 10 to 20 minutes later): Product's answer, the shortlist with one to start with, the brief's draft pull request and facts read from GitHub for each candidate (D-145). The owner chooses one and asks the next question; Product never picks for them.
1. The Chief of staff routes the request as one `Upstream: <owner>/<repo>` card to Product, left in triage. Within 5 minutes Product's `upstream-assess` job reads the facts below and hands the card to Product as an ordinary card with the facts attached (D-145).
2. That job reads the project's facts with a read-only script: license, contributing, AGENTS.md, DCO or CLA and PR template files, the outsider merge rate and median time to a first maintainer review over 90 days, open pull requests, and ranked candidate issues. Product (`assess-upstream`) then reads the project's own rules and writes a contribution profile: the AI-usage policy, key rules quoted verbatim, sign-off, acceptance and assignment rules, commit style, PR template, test command, responsiveness, fit and risks, and a recommendation: contribute, not now or no. A project that forbids AI-assisted contributions gets no.
3. The draft outbox proposes it as `hq/upstreams/<owner>-<repo>.md`; the owner merges it. To watch the project, the owner adds its section to `hq/upstreams.md` with their fork and, in their own words, why they use it. Product never writes that story; projects such as OpenShell require the contributor to attest first-hand use.
4. Every Monday, Product's `upstream-scout` job ranks each watched project's open issues by a documented score, and `scout-issues` posts to **#decisions** at most three per project, recommending one with why it is useful, that it can land, its risk and its fit with the owner's use. It refuses design-first and CI or workflow issues unless the profile allows them. Asking "find issues in my upstream projects" gets the same shortlist now.
5. The owner takes the next step upstream themselves (for example asking a maintainer to accept and assign the issue). Nothing in Phase A writes upstream.

Then, once the owner has an issue (D-132):

6. The owner says "contribute to owner/repo#N". The Chief of staff routes a `Spec: owner/repo#N` card; Product writes the spec **in the crew's fork** (`Deftfolk/<repo>`, connected with `deftfolk connect Deftfolk/<repo> --upstream owner/repo`), quoting the upstream issue and carrying the project's test command. **#decisions**: "Spec ready". The owner adds `agent:ready`.
7. The Engineer builds on the fork's `deftfolk/base`, the Reviewer checks it independently, and Product posts an explainer on the fork pull request. **#decisions**: "ready to propose upstream" with the exact command.
8. The owner reads the explainer, makes sure the upstream issue is accepted and assigned to them, and runs `deftfolk contribute publish Deftfolk/<repo>#<pr>`. It shows exactly what it will do, then, as the owner, opens the upstream pull request with one signed-off commit authored by them, filled from the project's template.
9. Maintainers review. The office opens a review round: Product writes a fix spec and drafted replies in the fork; the owner approves the spec; the crew builds and reviews the fix; **#decisions**: "run `deftfolk contribute push …` and `deftfolk contribute reply …`". The owner runs them. Reminders follow after 1 and 3 days while maintainers wait.
10. On merge or close, #activity says so and the contribution ends. `deftfolk contribute status` shows every open contribution and what it waits on.

Support: `conversation` (routing), `assess-upstream`, `scout-issues`, `write-spec`, `explain-change`, `review-to-fix-spec`, `upstream_facts.py`, `ContributionWorkflow`, `deftfolk contribute`, the outbox contract. Offline-tested; not yet run live.

### J13 Should we? (design discovery)

Start: a decision about the project itself, before anything is specified. "Should we keep Temporal?", "should every persona have its own sandbox?", "OpenCode or what we have?", or a proposal big or vague enough that building the first idea could waste time. (A question answered outside the project, such as demand or how others do it, is J9.)

1. The Chief of staff routes the owner's words as one `Design:` card to Product. A bug fix or routine change is a `Spec:` card instead (J2).
2. Product (`design-discovery`) reads the README, AGENTS.md, architecture and decisions, `hq/goals.md`, earlier designs under `hq/designs/` and briefs under `hq/research/`, and the code the question touches. If a merged decision already answers it, Product blocks the card with one question ("what has changed?") and writes nothing more. If the card turns out obvious, it becomes a `Spec:` card.
3. Where only the owner knows something that changes the answer, Product asks it, one question at a time, as a blocked card with options and its pick. Where outside facts decide it, Product opens a `Research:` card for the Researcher and a child `Design:` card that resumes when the brief is done (J9 steps 3 and 4).
4. Product writes the design: the objective, the problem apart from the proposed solution, each premise with its evidence, what doing nothing costs, what already exists, real approaches (normally no change, minimal, reuse, stronger architecture) rated on the same ten criteria, its own recommendation, and the owner's decision points.
5. The draft outbox proposes it as `hq/designs/<slug>.md`, a `[draft]` pull request. Merging it records the decision, and later designs read it instead of asking again. Merging builds nothing.
6. When the owner asks for the spec ("spec hq/designs/<slug>.md"), the Chief of staff routes a `Spec:` card and Product writes it from the merged design (J2 from step 3); nothing is built until the owner adds `agent:ready`.

Support: `conversation`, `design-discovery`, `research`, `deep-research`, `write-spec`, the outbox contract (D-139). Offline-tested; the behavioural evals (`evals/design-discovery.yaml`) and the live path wait on a model endpoint.

## Customer zero: Deftfolk builds Deftfolk

Deftfolk's own repository becomes the first connected product. The owner uses J0 to J8 on Deftfolk's own backlog. That is the evidence for the success measures in product.md (owner minutes per merged pull request, merges without edits).

Two things must change first:

1. **The repository is private.** Owner-only merge depends on branch protection, which GitHub's free plan offers only on public repositories. Either make `Deftfolk/deftfolk` public or move to GitHub Pro.
2. ~~**The crew must not run from the tree it edits.** Today skills, personas and scripts are mounted from the working copy. Once the crew changes its own repository, a merged pull request would change its own behaviour immediately. The running crew should mount a checked-out release (a tag the owner publishes), and an update is a deliberate `deftfolk upgrade`.~~ Done (D-119).

## Skill coverage

| Journey | Persona | Skill | Status |
|---|---|---|---|
| J0 first run | Chief of staff | `onboarding` | Exists |
| J1 direction | Chief of staff (routes), Product | `conversation`, `set-direction`, outbox contract (`draft_path.py`) to `propose-draft`; merging approves it | Skills and contract exist (D-123); the outbox workflow waits on Temporal (D-112). The earlier Chief-drafted path was proven live (Deftfolk #29) |
| J2 request to spec | Chief of staff, Product | `conversation`, `write-spec` | Exists |
| J2 spec ready → owner | Chief of staff | the office workflow (spec-ready notice, D-124) | Exists (D-114) |
| J2 build to merge | Chief of staff | the delivery workflow, `activity_feed.py` (progress to #activity) | Exists (D-114) |
| J2b owner issue to spec | Product | `write-spec` (from an issue, not only a card), via the feedback job's `IDEAS` | Exists (D-120); live test pending |
| J3 status | Chief of staff | `conversation`, `needs-you-brief` | Exists |
| J4 feedback | Product | `feedback-triage` | Exists; live test pending |
| J5 release | Chief of staff | `conversation` | Exists |
| J6 weekly | Product | `weekly-review` | Exists; the reply invitation is untested live |
| J7 stuck | Chief of staff | the delivery workflow (options per situation, D-124) | Exists (D-120); live test pending |
| J8 stop | Owner | CLI | Exists; chat path open |
| J9 research | Product, Researcher | `conversation`, `research`, `deep-research` (D-116), outbox contract | Exists offline (D-123); outbox workflow and live test pending |
| J10 marketing | Marketing (low-trust profile, read-only GitHub, D-121, D-123) | `positioning`, `launch-plan`, `announce`; outbox contract to `propose-draft` | Exists offline; outbox workflow and live test pending |
| J11 sharing | Sales | venue drafts and response tracking | **Missing** (later, D-141) |
| J12 upstream | Chief of staff (routes), Product, Engineer, Reviewer, the owner's `deftfolk contribute` | `conversation`, `assess-upstream`, `scout-issues`, `write-spec`, `explain-change`, `review-to-fix-spec`, `upstream_facts.py`, `ContributionWorkflow`, outbox contract | Phases A to C exist offline (D-131, D-132); live test pending |
| J13 design discovery | Chief of staff (routes), Product, Researcher | `conversation`, `design-discovery`, `research`, `deep-research`, `write-spec`; outbox contract to `hq/designs/` | Exists offline (D-139); behavioural evals and live test pending |

## What to build next, in order

1. **Customer zero prerequisites:** repository visibility or plan. ~~Running the crew from a release.~~ Done (D-119): `deftfolk upgrade --latest` (or a tag).
2. ~~**The front door:** the #decisions vs #crew split, the one-shape decision posts, and the spec-ready notice (J2).~~ Done (D-114).
3. ~~**J0 and J1:** onboarding and set-direction, so the first hour feels like meeting a crew, not configuring one.~~ Done (D-115).
4. **Research and writing:** the HQ repository, Product's research (J9), then Marketing (J10). Sharing (J11) comes after the P0 priorities (D-141).
5. ~~**J2b and J7:** specs from owner issues, and option sets for stuck work.~~ Done offline (D-120); live test pending.
6. Then dogfood for two weeks on Deftfolk's own backlog, measure, and only then return to S8.
