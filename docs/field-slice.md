# First build: field investigation through the technical recommendation

Status: **design for owner review.** No code yet. It follows [Deftfolk/skills `docs/CLAUDE-CODE.md`](https://github.com/Deftfolk/skills/blob/1594f53392a7ecc4088c3ce6b76b53e59844757a/docs/CLAUDE-CODE.md) "First build when no narrower task is specified", steps 1 to 4, at the pinned specification (`crew/spec.json`, D-153).

## What it implements

- **Journey:** `field` ([journeys/field.md](https://github.com/Deftfolk/skills/blob/1594f53392a7ecc4088c3ce6b76b53e59844757a/journeys/field.md)), the case thread of [the walkthrough](https://github.com/Deftfolk/skills/blob/1594f53392a7ecc4088c3ce6b76b53e59844757a/journeys/walkthrough.md) §1.
- **Stages, from `workflows/field.json`:** `intake` (support, `df-classify-case`) → `reproduce` (fde, `df-isolate-field-issue`) → `technical` (product-engineer, `df-design-behavior`) → `scope` (pm, `df-scope-change`). Also the changed-evidence branch `reproduce` → `drift` → `workaround`. That branch stops at the `operator-change` gate, which this slice does not pass.
- **Outcome the guide asks us to prove:** one specialist asks another a real question, gets an answer and changes a recommendation, with no relaying by the owner. Example: the Product Engineer proposes a content hash, the FDE answers with the two-intentional-imports control, and the Product Engineer withdraws the hash.
- **Not in this slice:** the `delivery`, `confirm` and `close` stages. They connect to the existing delivery and release workflows in a later slice (guide step 5).

## Reuse first (guide step 2)

| Need | Existing path reused | What is added |
|---|---|---|
| Intake | The owner's Mattermost identity is already in the Chief of staff profile (`MATTERMOST_ALLOWED_USERS`), and the board makes idempotent cards. | **The host, not a model, creates the case** (walkthrough: "The host authenticates the request and creates a permitted case record"). Each root post the owner writes in the configured case channel becomes one parked `Case:` card, idempotent by post id. The card holds the channel, the root post, revision 1 and the owner's words verbatim. Posts by anyone else, replies and bot posts are not cases. The Chief of staff skill is unchanged. |
| Stage work | Board cards assigned to a persona with a named skill. `HermesBoard.create` is idempotent by key. | One child card per stage, assigned to the stage's persona with the stage's skill from the pinned specification. The key is the case, revision, stage, attempt and turn. |
| Ledger and durability | `RequestWorkflow` follows a parent card and its children, with a ledger. `OfficeWorkflow.requests` starts it. | `RequestWorkflow` follows `Case:` parents too (versioned with `workflow.patched`). For a case, it takes the field graph as an input: version, sha256 digest and stages, read and validated by an activity before the run starts, never from disk inside workflow code (guide step 6). It advances only on an outcome key the current stage allows. An unknown outcome blocks once. |
| Posting | `Activities.post` → `Mattermost.post`: idempotent by key, read back after a lost response. | `root_id` support, so a turn is a reply in the case thread. The returned post id is kept as the receipt. The read-back also checks the root. Existing posts are unchanged. |
| Peer route | None. The Hermes gateway is configured to ignore bot posts (owner allowlist, required mentions, bot wakeups off). | A small **peer adapter**, below. The human gateway is not opened to bots. |

## The peer adapter (the one new piece)

It follows the specification's peer routing contract ([docs/mattermost.md](https://github.com/Deftfolk/skills/blob/1594f53392a7ecc4088c3ce6b76b53e59844757a/docs/mattermost.md#peer-routing-contract)) and [`df-peer-dialogue`](https://github.com/Deftfolk/skills/blob/1594f53392a7ecc4088c3ce6b76b53e59844757a/integrations/df-peer-dialogue/SKILL.md).

1. **A turn is a structured card result, never a chat message.** A stage card's result may end with `Ask: @role[, @role] <question>`, `Answer: <text>`, `Challenge: @role <text>` or `Outcome: <key>`. The host parses only that trailing block; mentions anywhere else are data.
2. **Record before posting.** The workflow records the turn: case, revision, sender, recipients, the turn it answers, a sha256 of the text, and a stable turn id. The record lives in workflow state, so a restart keeps it.
3. **Post visibly.** The post goes in the case thread (`root_id`) as the speaker. A role with no bot posts through the Chief of staff bot as an explicitly labelled relay ("FDE via team relay"). The server's post id is the receipt. After a lost response the adapter reads back before retrying, as `Mattermost.post` already does.
4. **Wake recipients from the record, not from the chat.** For each recipient the host opens one card keyed by turn and recipient. A duplicate delivery or restart finds the same key and opens nothing new. Ask, challenge and handoff can wake several roles. An answer or decline returns to the requester's open turn. A status line wakes nobody.
5. **Budget.** Each case has a turn budget (synthetic default: one challenge-response round, as `docs/temporal.md` suggests). The budget always keeps one return wake for every outstanding question. When it is exhausted, the case says once which question is still open.
6. **No authority from a reply.** A turn can never pass a gate, approve, merge, publish or start delivery. `scope` ends with PM's spec proposal, which goes to the owner through the existing spec-ready path (`agent:ready` on GitHub).

## Roles that do not exist live (guide step 1)

Support, FDE and Product Engineer have no Hermes profile or bot (`crew/spec.json` coverage: absent).

- **Offline tests:** they are **labelled test doubles** at the board boundary. The fake board completes their cards from the synthetic fixture's observations only; the expected answers are never given to a worker. Their posts are labelled as doubles.
- **Live, before profiles exist:** the case stops at the first stage that needs a missing role with **one capability gap** ("no FDE is configured; the case needs one to reproduce"). This is the journey's "missing expert" negative control. Nothing invents the answer.
- **Mapping reported as missing:** `support`, `fde` and `product-engineer` profiles and their skills. Adding them is a later owner decision (new bots and identities).

PM is real. Its `scope` card uses the specification's `df-scope-change` skill, copied unchanged into `crew/skills/pm/df-scope-change/` (D-153).

## Switch and rollback

- **Switch:** `DEFTFOLK_CASES=1` and `DEFTFOLK_CASE_CHANNEL=<channel id>` in the Chief of staff profile environment, off by default. When off, the intake creates no `Case:` card, `OfficeWorkflow` starts no case ledger and nothing changes.
- **Rollback:** turn the switch off. Running case ledgers finish their current card and stop advancing. Existing request, delivery and draft workflows are untouched, and the patch gates keep old histories replaying.

## Tests (guide steps 3 and 4), all with fake transports

Each is a time-skipping Temporal test with `FakeBoard` and `FakeMattermost`:

1. **Normal path:** the owner's opening post in the case channel → host intake → intake → reproduce (FDE double asks the Product Engineer double) → technical (hash proposed, FDE challenge, hash withdrawn) → scope (PM). Assert actors, audience (every post in the one thread, nothing in #crew or #decisions apart from the existing spec-ready notice), stages and the final `scoped` outcome. The owner sends no further message.
2. **Peer dialogue proof (`df-peer-dialogue`):** one PM question reaches two teammates; their answers, a challenge and a revision all land in the same visible thread with no owner prompt.
3. **Duplicate delivery:** the same turn is delivered twice → one card, one post.
4. **Lost acknowledgement:** a post succeeds but its response is lost → read back, no second post.
5. **Restart:** the worker restarts after a card is opened but before the turn is recorded → reconciled, no second card.
6. **Isolation:** a second case in another thread receives no turn, card or post from the first.
7. **Stale revision:** a turn for revision 1 after the case moved to revision 2 authorizes nothing.
8. **Changed fixture:**
   - two distinct operation ids with identical content both stay valid;
   - with no stable discriminator in the evidence, the result is uncertainty and a request for the missing evidence;
   - configuration drift takes `drift` → `workaround` with no issue or pull request;
   - a completed table alone is not taken as a result.
9. **Missing expert:** with no FDE configured, there is one capability gap post and no invented answer.
10. **Version safety:** histories from the previous release replay (`tests/record_histories.py` first).

When test 1 passes, `crew/spec.json` marks `field` as built with its acceptance test, and `df-peer-dialogue` moves to built.

## Evidence before claiming success (guide)

- Focused failure cases first, then `make check` and the skills suite, with the exact revisions.
- Causality with two different inputs: the duplicate-import fixture leads to a spec; the configuration-drift fixture leads to the workaround.
- A redacted trace: thread, revision, sender, receiver, suppressed duplicates, receipts, blocked decisions and final outcome.
- The remaining gaps, changed files and rollback.

All offline. A live run needs the owner's authorisation, a private case channel and, for the doubled roles, new profiles.

## Change after review

The first draft had the Chief of staff open the `Case:` card. That trusted a model to write the binding, and it is not what the walkthrough says, so the host's intake does it instead (above).

## Questions for the owner

1. **Case channel:** may the slice use one private Mattermost channel for cases (configured by channel id, created by you), or should cases start as a private thread in #decisions?
2. **Turn budget:** is one challenge-response round per case right for the first slice?
