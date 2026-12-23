# Phase 2 spike report

Status: for owner review (gate G2). Written 2026-12-22. Tracking: `Deftfolk/deftfolk` issues #1 to #9.

## Summary

The design works on real systems. On a public sandbox repository and an isolated Podman environment on this Mac:

- An owner-approved issue became a reviewed pull request with no human step in between.
- An independent reviewer from another model vendor checked it, and could only comment.
- No agent identity could merge.
- The coordinator dispatched work through its own identity and closed the loop only on GitHub evidence.

Of 43 assumptions, 42 now have a recorded result. The open one is A-43: whether Tailscale's free plan covers business use. Thirty decisions came out of verification (D-60 to D-89). None of them reverses the architecture; they make it concrete.

## What was proven

| Claim | Evidence |
|---|---|
| Only the owner can merge | Branch protection with a push restriction refused the engineer App's merge **even after the owner approved**. Self-approval, direct pushes and merges by other Apps were all refused (#2) |
| Issue to reviewed PR, unattended | Engineer (Pi, GLM-5.3-flash) to PR, CI, Reviewer (Codex, Qwen3.8-27B): every job green (#3) |
| Review quality | The reviewer checked each criterion with file and line evidence, ran the tests on two Python versions, verified scope and noted an edge case. It never approved (#3) |
| Personas are isolated | Hermes workers ran with their own profile's model, credentials and toolsets. The PM has no board or merge access. Skill writes are blocked by the filesystem (#5) |
| The coordinator works, as sessions | It confirmed approval, dispatched the engineer as `deftfolk-chief-of-staff[bot]` and parked its tracking card until evidence existed. **Hermes verified the required check at the PR's head commit before completion** (#7) |
| Recovery | A crashed run was reclaimed and completed. Live backup and restore into a fresh volume restored the board and profiles (#5) |
| Owner conversation | Separate Mattermost (20 s start under emulation, about 460 MB). One bot per profile; an unlisted user got no reply (#6) |
| Isolation from live systems | Only `deftfolk-` resources were created. alt-infra's 42 containers, 75 volumes and 12 networks were untouched (#4) |

## What changed the design

| Finding | Decision |
|---|---|
| Free organisations get no branch protection on private repositories | Connect public repositories only on Free (D-75) |
| Rulesets cannot limit who merges | Branch protection push restriction (D-54) |
| gh-aw defaults allow APPROVE and any label removal; Pi threat detection needs Copilot | Mandatory settings; Codex threat detection (D-57, D-78) |
| The reviewer cannot learn the PR number from a handoff; App senders fail the role check | Reviewer triggers on PR events with `on.bots` (D-79) |
| gh-aw jobs request fixed App permissions | Derive App permissions from compiled workflows and test them (D-80) |
| Self-hosted gh-aw runners need Linux with Docker | No local coding tier (D-58) |
| The Kanban board has no per-actor permissions | Approval stays in GitHub; only the coordinator holds Kanban tools (D-64) |
| Board-wide tools are hidden from card workers | The coordinator runs as sessions, never as a card (D-83) |
| Profiles can write their own skills | Read-only skills folders (D-84) |
| `gh` is missing from the Hermes image; App tokens expire hourly | Derived image with `gh` and the GitHub MCP server; per-profile Apps with automatic renewal; read-only token for completion contracts (D-82, D-86, D-87) |
| GLM reasons without answering on long inputs | Explicit reasoning level; Qwen for long-context personas (D-73) |

## Risks still open

| Risk | Mitigation or next step |
|---|---|
| **Persona quality is anecdotal** (three good runs, no measurement) | Persona evaluations with pass bars (T18, #11) |
| Engineer PRs are drafts by default | Decide the draft policy in S3 (#18) |
| **Shared Mac with a live trading stack** | Production runs on a dedicated Mac mini (D-50) |
| `podman-restart.service` is off in this VM | Enable it on the Mac mini (D-60) |
| The model endpoint key has a fixed expiry, and two credentials have appeared in conversation | Rotate (#24); production endpoint with a known budget (D-71) |
| Tailscale licence for business use (A-43) | Check before S1 |
| Fast-moving dependencies (Hermes, gh-aw, the model) | Pinned versions, evaluations and canary on the sandbox (D-40) |

## Spike resources still running

- **Containers:** `deftfolk-hermes`, `deftfolk-mattermost` and `deftfolk-mm-db`, on network `deftfolk-net`.
- **Volumes:** `deftfolk-hermes-data`, `deftfolk-mm-db`, `deftfolk-mm-data`, `deftfolk-drill-data` and `deftfolk-drill-backup`.
- **Sandbox pull requests** #3, #5 and #7 are open for the owner to merge or close.
- **GitHub Apps:** five persona Apps on the sandbox only.

They can stay as the Phase 3 test bed, or be removed.

## Next

Phase 3 (quality foundation, #10 to #14) comes before any building. Its four tasks are:

- **T17:** acceptance tests, including negative cases.
- **T18:** persona evaluations and final model choices.
- **T19:** conformance tests for permissions and settings.
- **T20:** threat model, data policy and runbooks.
