# Requirements traceability

Status: **proposed for owner review.** Nothing here changes behaviour. It maps each required behaviour to the code that does it, the test that proves it, and the live evidence so far. It also lists the places where the specification and Deftfolk disagree, so the owner can decide them.

## Where requirements live

- **Behaviour:** the acceptance journeys in [Deftfolk/skills](https://github.com/Deftfolk/skills) (`journeys/*.md` and `workflows/*.json`), reviewed against Deftfolk `71e87cb` (skills `1594f53`).
- **Why:** [product.md](product.md) (D-141) and [decisions.md](decisions.md).
- **Code → test → status:** this file, and only this file. When a journey changes or the runtime changes a mapped symbol, update the row in the same pull request.

Where Deftfolk deliberately reads a journey differently, the row says so and points to the decision below. The fix for a disagreement is a pull request to the journey in Deftfolk/skills, not a second copy of the requirement here.

## What makes Deftfolk distinct

The skills specification describes a general team of agents, with up to 40 roles. Deftfolk is narrower on purpose (D-141), and these properties are what make it more than another agent framework. Every one is enforced by code or by GitHub, never by a prompt:

1. **GitHub holds the authority, not the agents.** The owner's `agent:ready` label on an unedited issue is the only thing that starts work. It is read again at every dispatch. Only the owner merges or publishes, and branch protection enforces that (F2, F4, D-108).
2. **Review is independent, and tied to the exact commit.** The Reviewer runs on another vendor's model, works from a deterministic package, cannot approve, and its verdict counts only for the head commit it reviewed (F3, D-133, D-137, D-148).
3. **A crew that persists.** Durable Temporal workflows follow each approved issue until it is merged or closed. They survive restarts without dispatching twice, and they bring only decisions back to the owner (D-124, D-129, D-140, D-151).
4. **Verified, not just finished.** "Ready to merge" means the tests passed and an independent review passed on that head. Merged, released and deployed are separate states, and none is inferred from another.
5. **One owner's machine, the owner's models.** Self-hosted on a Mac, with separate identities and least-privilege credentials for each agent (D-135, D-150).

## Scope

In scope now (operator decision, 2026-12-24, within D-141): **delivery**, **release**, **upstream**, **discovery**, **incident** and **developer-experience**, plus the delivery and release parts of the walkthrough.

Kept in the vision but sequenced later: field, field-engagement, sales, commercial, forecast, retention, adoption, partnership, strategy and the other business journeys. No new personas (FDE, Product Engineer, QA, CFO and so on) are added for them now (AGENTS.md: prefer a role in an existing persona's skill before another bot).

## Disagreements for the owner to decide

Each item gives the evidence and a proposed resolution. None has been decided.

| # | Specification says | Deftfolk today | Proposed resolution |
|---|---|---|---|
| R1 | Delivery is led by a **Product Engineer**, with a separate **QA** role between build and review (`journeys/delivery.md`). | The Engineer writes tests and maps each criterion to evidence (D-148). CI runs the `test` check. The Reviewer independently reproduces and challenges. There is no QA or Product Engineer persona. | Map `qa` onto two existing parts: CI's `test` check plus the Engineer's evidence contract (normal retries), and the Reviewer (concurrent and adversarial checks). Map the `product-engineer` lead onto Product (spec) plus the delivery workflow (follow-through). No new persona. Propose this mapping to Deftfolk/skills as a runtime profile note. |
| R2 | Delivery turns appear as messages in a **private Mattermost engineering thread**, where agents @-mention each other. | Engineering conversation happens on the **GitHub pull request**: the Engineer's evidence, the Reviewer's per-criterion review and the fix commits. Mattermost gets only decisions (#decisions) and the activity feed (#crew) (D-114). | Treat the pull request as the visible engineering thread for delivery. It is attributed, durable and authoritative, and the owner already reviews there. Mattermost shows an attributed summary only. Visible Mattermost peer dialogue stays a later, bounded slice (turn budget, per-turn deduplication, no loops) for chat-native work such as discovery. |
| R3 | Release continues through **deploy, SRE health, product measurement and site verification** (`journeys/release.md`). | Release drafts a GitHub release and notes. The owner publishes. Deftfolk never deploys (product rule 1, D-141). | The Deftfolk release journey ends at `!draft-only` (a draft release with notes) and then `published` by the owner. Deploy, health and measurement are sequenced later. They depend on the proposed SRE work (D-134, D-144) and on the owner's own deployment, and are never automatic. Keep the specification's rule that a successful build is never reported as deployed. |
| R4 | A **repair authorization** gate decides whether a fix after review is covered by the original approval. A new requirement returns to the owner. | Fix rounds are implicitly covered by the approval, capped at `MAX_FIX = 3` per pull request, and then escalated with options. Nothing detects a fix that adds scope. | Keep the implicit authorization and the cap. Rely on the Reviewer judging each head against the **approved** spec text (D-118), which already rejects added scope. Record this as the Deftfolk reading of `retry`. A deterministic scope check is not proposed until live data shows the need. |
| R5 | The walkthrough's status answer comes from the **Chief of Staff** reading receipts, "You have one merge decision". | The Chief of staff answers status from the delivery situation and GitHub (D-151). The daily brief is the decisions inbox (D-142). | Consistent. No change. |

## Delivery: "Independent review sends a fix back"

Entry: `spec.approval-observed`. Code is in `crew/process/` unless another path is given. "Offline" means `make check` with the Temporal suite (`DEFTFOLK_REQUIRE_TEMPORAL=1`, as CI runs it). "Live" cites a scenario from the live catalog (`S-nnn`), observed on a release before D-146.

| # | Required behaviour (journey stage) | Code | Test (offline) | Status |
|---|---|---|---|---|
| D1 | Only the owner's authorization on this version of the spec starts work. A chat "approved" never does (`approve`). | `rules.decide` (approver, `changed_by`, `approved_at`); `activities.Activities.dispatch` reads the approval again | `test_process`: `test_owner_gates`, `test_forged_approval_starts_nothing`, `test_edit_in_the_same_second_as_approval_voids_it`, `test_outsider_comment_after_approval_voids_it`, `test_approval_is_read_again_at_dispatch` | Tested; live S-033, S-061, S-062, S-063, S-064 pass |
| D2 | Prerequisites are complete before building (`approve`: "its prerequisites are complete"). | `rules.decide` blockers, `rules.dependency_order`, `rules.overlap_hold` (D-147) | `test_blockers_wait`, `test_ordering` (whole file), `test_blocked_issue_waits_for_its_dependency` | Tested; live S-045 not run |
| D3 | The builder produces a candidate with evidence for each requirement (`build`). | `DeliveryWorkflow.dispatch` (implement); Engineer workflow `crew/workflows/engineer.md`; evidence contract `crew/scripts/chief-of-staff/delivery_state.py:evidence_check` (D-148) | `test_approved_issue_is_dispatched`, `test_approval_dispatch_park_and_complete_on_merge`; `evidence_check` tests in `test_hardening` | Tested; live S-034 pass |
| D4 | Tests run on the candidate (`qa`, as R1 maps it). | CI `test` check read by `delivery_state.py`; `rules.decide` fix on `test-failed` | `test_conflict_supersedes_and_failures_fix`, `test_failing_tests_get_capped_fixes_then_options` | Tested; live S-050 not run |
| D5 | Independent review on the **exact head** can request changes (`review`). | Reviewer workflow (cannot approve); `delivery_state.py` counts only reviews whose `commit_id` is the head; `rules.decide` on `changes-requested` | `test_conflict_supersedes_and_failures_fix`; `test_crew.test_review_cannot_approve`, `test_hardening.test_reviewer_cannot_approve` | Tested; live S-034, S-067 pass; S-049 (changes requested, then fixed) **not run** |
| D6 | Exactly one repair is dispatched per review round, within the original approval (`retry`, `repair`). | `rules.decide` (`MAX_FIX`, `fixed_head`); `DeliveryWorkflow.dispatch` counts attempts | `test_fix_cap_and_unchanged_head_escalate_with_options`, `test_fix_that_changes_nothing_escalates` | Tested; live S-049, S-052 **not run** |
| D7 | A fresh review checks the new head; the old verdict is discarded (`retest`, `second`). | `delivery_state.py` (`on_head`, "older commit"); `rules.review_outcome` counts verdicts since the approval | `test_the_review_outcomes`, `test_reapproval_starts_the_review_outcomes_fresh` | Partly tested: no test drives a pass on head A, then a new head B, through the workflow |
| D8 | The owner sees one merge decision with evidence (`second` → `merge`). | `rules.decide` → `ready-to-merge` (keyed by head); `posts.py` | `test_review_outcome_posts_are_distinct`, `test_delivery_reminds_then_settles_on_merge` | Tested; live S-035 pass |
| D9 | Merge completes the delivery; merged is not deployed (`merge` → `!merged`). | `rules.decide` `complete`; `DeliveryWorkflow.run` `finish_card` (D-135); status says "merged" only | `test_merge_completes_and_close_stops`, `test_merge_completes_even_when_the_contract_refuses` | Tested; live S-036 pass |
| D10 | **Change the evidence:** a head replaced after a passing review makes the merge decision stale and reopens review. | Readiness is withdrawn because the rules no longer say `ready-to-merge` for the new head, and the reminder settles. **Missing:** the owner is not told that the earlier "Ready to merge" post no longer applies. | None | **Missing** (smallest gap, proposed first build) |
| D11 | A reviewer that cannot run reports pending review, never a pass (`!pending-review`). | `rules.review_outcome` (`review-unavailable`, `review-insufficient`, `review-no-spec`, D-137) | `test_runs_without_a_review_are_retried_then_unavailable`, `test_review_dispatches_that_never_start_are_unavailable`, `test_insufficient_evidence_is_retried_once_then_told`, `test_no_approved_spec_tells_the_owner_at_once` | Tested; live S-161, S-163, S-164 not run |
| D12 | A worker restart after dispatch produces no second pull request (acceptance). | `activities.Activities.dispatch` (`started`, the settle loop on attempt > 1); run matched by id (B-3) | `test_worker_crash_resumes_without_a_double_dispatch`, `test_a_dispatch_is_matched_to_its_run_by_id_then_by_unseen_name`, `test_a_stale_run_with_the_same_name_is_not_the_new_dispatch` | Tested; live S-148 not run |
| D13 | A duplicate delivery or lost acknowledgement does not double a notification. | `posts.py` idempotent posts (D-140); `DeliveryWorkflow.tell` `told` keys | `IdempotentPosts` (4 tests), `test_a_lost_mattermost_response_posts_once` | Tested; live S-152 not run |
| D14 | Revoking approval stops new work (walkthrough §2). | `rules.decide` "paused: agent:ready removed" | `test_label_removed_pauses`, `test_removing_the_label_pauses_without_blocking` | Tested; live S-038 not run |
| D15 | Upgrades are version-safe under running deliveries. | `workflow.patched` gates in `delivery.py` (D-129) | `Replay.test_previous_release_histories_replay`, `test_an_ungated_change_is_caught` | Tested; live S-157 not run |

## Release: "A rollout reaches the right environment" (as R3 reads it)

| # | Required behaviour | Code | Test (offline) | Status |
|---|---|---|---|---|
| L1 | The owner nominates a release; nothing is published automatically. | Release workflow `crew/workflows/release-growth.md`; the Chief of staff routes the request | `test_crew.test_release_only_drafts` | Tested; live S-090 not run |
| L2 | The build matches the reviewed code (`check`: provenance). | Notes drafted only from merged pull requests | `test_release_only_drafts` (partly) | Exists; not tested as a provenance check. Bound to R3 |
| L3 | A missing deployment receipt is never inferred from a build (`deploy`). | No deployment path exists; status never says "deployed" | None needed while R3 holds | Meets the requirement by omission |
| L4 | Show the current stage when the owner returns. | The brief (`brief_state.py`, D-142) | `test_hardening.test_brief`, `test_brief_reports_unavailable` | Tested; live S-113 not run |
| L5 | Health, measurement, incident routing and site verification (`health`, `measure`, `close`). | None | None | Sequenced later (R3) |

## Upstream: "An upstream maintainer requests a revision"

| # | Required behaviour | Code | Test (offline) | Status |
|---|---|---|---|---|
| U1 | Match the feedback to the existing patch; treat it as untrusted (`assess`). | `ContributionWorkflow.round`; `rules.round_card` quotes the feedback as data; PM skill `review-to-fix-spec` | `test_maintainer_feedback_opens_one_review_round_card`, `test_review_round_card_quotes_feedback`, `test_a_forged_round_title_cannot_inject_a_command` | Tested; live S-109 not run |
| U2 | Independent review on this revision in the fork (`review`). | The normal delivery in the fork (D1 to D12); `deftfolk_contribute.review_passed` checks the head | `test_fork_review_pass_opens_an_explainer_then_tells_the_owner_the_command`, `test_contribute.test_refused_without_a_review_pass` (including "older commit") | Tested; live S-106 not run |
| U3 | Nothing is submitted upstream until the owner does it (`submit` → `!draft-only`). | `deftfolk contribute publish`, `push` and `reply` run only as the owner, after confirmation | `test_refused_unless_confirmed`, `test_contribute_uses_only_the_owners_gh`; `test_upstream.test_no_upstream_write_commands_in_new_code` | Tested; live S-087 not run |
| U4 | A changed head or scope after review withholds submission. A failed fork review reopens. | `review_passed(reviews, head)`; delivery rules in the fork | `test_refused_without_a_review_pass` | Tested |

## Walkthrough (delivery and release parts)

| # | Required behaviour | Covered by | Status |
|---|---|---|---|
| W1 | "Looks good" in chat does not start a worker; the GitHub action does. | D1; live S-012 pass | Tested and observed live |
| W2 | Kill the worker after the candidate is created, before the receipt is stored: one candidate, no duplicate notification. | D12, D13 | Tested offline; live S-148 not run |
| W3 | "What happened while I was gone?" is answered from current receipts without rerunning anything. | `delivery.situation_line`, the tracking-card notes (D-151); live S-010 pass, S-009 fail on a release before D-151 | Rerun needed on `71e87cb` |
| W4 | Merge does not imply deployment; a merge-only result is reported as merged. | D9, L3 | Tested |
| W5 | Field parent, FDE and private case thread. | None | Sequenced later (scope) |
| W6 | Negative control "no work": a definition question gets one answer and no card. | Chief of staff `conversation` skill; live S-001, S-003 pass | Observed live |

## Proposed build order (after this file is approved)

1. **D10, D7:** when a reviewed head is replaced, tell the owner once that the earlier merge decision is stale, and test head A passing, head B arriving, and the new review running. The change is in `rules.decide`, `posts.py` and `DeliveryWorkflow`. It is a workflow change, so it is gated with `workflow.patched` and replay-tested after recording the current histories (D-129).
2. **Live verification of the delivery fix loop:** S-049, S-050, S-052 and S-148 on a sandbox repository. This needs the owner's authorisation and is coordinated with whoever operates the live stack.
3. Resolve R1 to R4 in Deftfolk/skills (journey notes), then the release check L2.
4. Visible peer dialogue (R2), as a bounded slice.

## Baseline (2026-12-24, offline)

- Runtime `71e87cb`, `make check`: 758 tests, 93 skipped (all Temporal workflow tests: SDK not installed locally) and 1 failure. With temporalio 1.38.0 installed and `DEFTFOLK_REQUIRE_TEMPORAL=1`, `test_process.py` ran 131 tests with no skips and passed.
- The one failure is `test_no_leaks.test_no_local_endpoint_or_secret_in_tracked_files`. A fixture in `tests/test_hardening.py` (from D-140) contains a real Mattermost channel ID from the local instance. CI has no instance, so CI cannot see it. A separate pull request replaces it with a placeholder.
- Skills `1594f53`: 30 tests, 1 failure (`test_integrations.test_plugin`). This is a macOS-only path comparison: `/var` and `/private/var` are the same folder but compare as different. It is reported to Deftfolk/skills separately.
- `tools/pick.py peer-dialogue --repo .` reported no contract drift against `71e87cb`.
