# Contribution profile: ai-openshell/openshell

Recommendation: contribute
An explicitly agent-first, active Apache-2.0 project that merged 90% of resolved outsider pull requests over the last 90 days; its gates are strict but clearly written and fit how this crew works.

## Project facts
License Apache-2.0; not archived; last push 2026-12-25; 259 open pull requests. Outsiders, 90-day window: 300 pull requests sampled, 244 from outsiders; 109 merged and 12 closed unmerged — merge rate 90%; 25 outsider pull requests received a first maintainer review, median 28 hours.

## AI-usage policy
Allowed with conditions. The project is built agent-first by its own rules:

> You must understand your code. Using AI agents to write code is not just acceptable, it's how this project works. But you must be able to explain what your changes do and how they interact with the rest of the system. If you can't, don't submit it. (`CONTRIBUTING.md`)

> Never mention Claude or any AI agent in commits, PR descriptions, or issues (no author attribution, no Co-Authored-By, no "Generated with" footers) (`AGENTS.md`)

## Key rules (verbatim)
> Pull requests from authors without write access must link an issue labeled `state:accepted`. (`CONTRIBUTING.md`)

> Authors without target-repository write access must link at least one issue with `state:accepted`, and every issue they implement must have that label. Verified `WRITE`, `MAINTAIN`, or `ADMIN` access permits PRs without the acceptance label. This includes drafts and direct agent requests; PR body text cannot bypass the gate. (`AGENTS.md`)

> Create PRs with `gh pr create`, which enables "Allow edits by maintainers" by default; never pass `--no-maintainer-edit`. Review Readiness fails a ready PR from a personal fork when that setting is off. (`AGENTS.md`)

> Don't submit code you can't explain without your agent open. (`CONTRIBUTING.md`)

> Start new source files with only `SPDX-License-Identifier: Apache-2.0`, even when neighboring files also carry an `SPDX-FileCopyrightText` line. Never add a copyright line, and never remove an existing one. (`AGENTS.md`)

## Sign-off
DCO (the `DCO` file, Developer Certificate of Origin 1.1): the contributor certifies the contribution's origin, recorded as a `Signed-off-by` trailer — "Sign off on each commit for DCO compliance. Use the `--signoff` option to `git commit` to add the `Signed-off-by` footer to ensure the user's configured email address is used." (`AGENTS.md`) No CLA found.

## Acceptance and assignment
"Accepted work is work the project intends to pursue. Work submitted by a maintainer listed in the merged [MAINTAINERS.md](MAINTAINERS.md), or someone with repository `WRITE`, `MAINTAIN`, or `ADMIN` access, qualifies immediately. Other issues require a maintainer's acceptance, recorded with `state:accepted`." (`CONTRIBUTING.md`)

An outsider pull request qualifies when "It closes at least one issue in this repository that has `state:accepted`, and the PR author is that issue's submitter or a current assignee" and "It carries `state:accepted`. Only accounts with triage access or above can apply labels, so the label records a deliberate decision. Removing the label revokes acceptance." (`CONTRIBUTING.md`) Closing references are required: "Use GitHub closing references such as `Closes #123` or `Fixes #123`." (`CONTRIBUTING.md`)

For an accepted issue the owner did not file, the owner must become its assignee before a PR can qualify — only accounts with triage access can assign or label, so the owner asks in a comment on the issue. Before starting: "Check for an existing owner, branch, or PR before starting." (`CONTRIBUTING.md`) Where to look: "Issues labeled [`good first issue`](https://github.com/ai-openshell/openshell/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) are scoped, well-documented, and friendly to new contributors. Start there. If you need guidance, comment on the issue." (`CONTRIBUTING.md`)

## Commit style
Conventional Commits: "Always use [Conventional Commits](https://www.conventionalcommits.org/) format for commit messages"; "Format: `<type>(<scope>): <description>` (scope is optional)"; common types `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `ci`, `perf`. (`AGENTS.md`)

## Pull request template
`.github/PULL_REQUEST_TEMPLATE.md`: Summary (1–3 sentences, what this PR does and why); Related Issue (every PR must close an existing issue, `Closes #NNN`; the `state:accepted` gate is restated in the template); Changes (bullet list); Release Notes (optional); Testing (three checkboxes: checks appropriate to the affected code pass; unit tests added/updated if applicable; E2E tests added/updated if applicable); Checklist (Follows Conventional Commits; Commits are signed off (DCO); Architecture docs updated (if applicable)).

## Test command
`mise run test` ("Default test suite"); full local gate `mise run ci` ("Full local CI checks (lint, compile/type checks, tests)"); `mise run docs` to validate Fern docs. (`CONTRIBUTING.md` task table) The development environment needs Nix with flakes — "We recommend [Determinate Nix](https://docs.determinate.systems/), which CI also uses and which enables flakes by default." (`CONTRIBUTING.md`)

## Maintainer responsiveness
From the facts: merge rate 90% over the 90-day window (109 outsider PRs merged, 12 closed unmerged); median time to a first maintainer review 28 hours, over the 25 outsider PRs that received one — about a day to first contact, and resolved outsider work almost always lands. The review sample is small (25), and 123 of the 244 sampled outsider PRs were neither merged nor closed at sampling time.

## Fit and risks
- Scout may pick: design
- Designs enter as ordinary issues: "New features always start as GitHub issues using the feature request template"; for cross-cutting decisions "maintainers may ask for an RFC from the issue", and RFCs live in `rfc/` (`CONTRIBUTING.md`). Outsiders may propose designs; the RFC step itself is maintainer-asked.
- No rule welcomes outsider changes to CI or workflows — the scout gets no CI allowance.
- The acceptance gate is strict: the PR must close a `state:accepted` issue and its author must be that issue's submitter or a current assignee; 29 of the ranked candidate issues are already assigned.
- No AI attribution anywhere — commits, PR descriptions and issues must carry no Co-Authored-By or "Generated with" footers, so crew commits need those scrubbed before pushing.
- "Allow edits by maintainers" must stay enabled on PRs from personal forks or Review Readiness fails them.
- PRs whose authors cannot explain the change without the agent are closed; repeat offenders are blocked.
- Nix with flakes is required for the local environment; all checks run through `mise` tasks.
- A first PR should scope to one accepted issue — cross-cutting or API-contract work risks an RFC demand.

## First-hand use
The understanding rule is personal: "You must understand your code. Using AI agents to write code is not just acceptable, it's how this project works. But you must be able to explain what your changes do and how they interact with the rest of the system. If you can't, don't submit it." (`CONTRIBUTING.md`) Each DCO sign-off is the owner's own certification of the contribution's origin (`DCO`). The owner writes their own account in hq/upstreams.md; Product never does.

## Watchlist entry
    ### ai-openshell/openshell
    - Fork:
    - Why I use it:
    - Profile: hq/upstreams/ai-openshell-openshell.md
