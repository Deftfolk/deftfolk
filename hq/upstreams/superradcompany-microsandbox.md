# Contribution profile: superradcompany/microsandbox

Recommendation: contribute
A welcoming early-stage upstream: Apache-2.0 with no CLA/DCO, two responsive maintainers who merged 8 of 10 outside-authored PRs in the sampled window, agent contributions codified in AGENTS.md, and one maintainer-filed, unclaimed first-PR candidate (#703). All facts below were read read-only from GitHub on 2026-12-24.

## Project facts
- License: Apache-2.0, full text at repo root (verified by the research review, 2026-12-24). Not archived — active through 2026-12-24: PRs #2473 and #2421 merged to main that day and issue #2485 was opened that day.
- Open pull requests: 30+ (first page of 30 returned, sorted by recent update, 2026-12-24); most were opened within the previous 48 h by outside authors.
- Window: the 20 most recently updated closed PRs (updated 2026-11-19 → 2026-12-24). 18/20 merged (90%). Excluding the two CODEOWNERS (@appcypher, @toksdotdev) and bots: 10 outside-human PRs, 8 merged (80%); time from open to merge 2.6 h – 21.3 d, median ≈ 3.3 d.
- First maintainer review (5 outside merged PRs pulled individually): 23 min (#2401), ~1.5 h (#2457), ~39 h (#2387), ~5.7 d (#2421); #2295 merged at ~4.9 d with no formal maintainer review recorded. A Greptile bot posts an automated review within minutes of every PR.
- Releases: automated release workflows in `.github/workflows/` (release.yml, release-bump.yml, release-linux/-macos/-windows/-ruby.yml, yank.yml). Dated version artifacts across 2026 — issue #703 (May) naming the then-upcoming 0.5.0, DEVELOPMENT.md's "v0.7.0 CLI migration" section, PR #2140 (Dec) referencing prebuilt v0.8.1 archives, and the releases/v0.9.0 branch maintained by toksdotdev on 2026-12-23 (PR #2449) — show several minor releases within 2026, with breaking changes between minors.
- Fallback: e2b-dev/E2B not assessed — every criterion held for microsandbox (license, no CLA, responsiveness, assessable build burden, ≥1 unclaimed first-PR candidate).

## AI-usage policy
Allowed with conditions — the project codifies agent contributions rather than banning them. No rule forbidding AI-assisted or AI-generated contributions was found in CONTRIBUTING.md or AGENTS.md. AGENTS.md opens: "These instructions are only for agents contributing changes to this repository. Do not apply them to other repositories or to general agent behavior outside this contribution workflow." In practice PR #2140 (in review, not rejected) discloses: "AI-assisted: developed and verified with Antigravity (Gemini 4 Hydrogen)."

## Key rules (verbatim)
> "Fork the repository and create a focused branch." (`CONTRIBUTING.md`)
> "Keep the change scoped to one bug fix, feature, or documentation improvement." (`CONTRIBUTING.md`)
> "Add or update tests and documentation when behavior changes." (`CONTRIBUTING.md`)
> "Run the relevant checks from [DEVELOPMENT.md](./DEVELOPMENT.md), then open a pull request with a clear summary and test plan." (`CONTRIBUTING.md`)
> "If you are unsure which checks apply, mention that in the PR. We can help narrow it down." (`CONTRIBUTING.md`)
> "Please read and follow our [code of conduct](./CODE_OF_CONDUCT.md)." (`CONTRIBUTING.md`)
> "Prefer repository conventions over generic agent habits. When unsure, inspect nearby files and match their style." (`AGENTS.md`)
> "Do not create branches, commit, push, tag, publish, or open pull requests unless the human explicitly asks." (`AGENTS.md`)

The AGENTS.md lines govern agents working on this repository: the human owner must explicitly authorize the branch/commit/PR step.

## Sign-off
None found. CONTRIBUTING.md names no CLA or DCO (verified 2026-12-24 by the research review and re-read for this profile); Apache-2.0 §5 applies (inbound=outbound). A sampled merged commit ("fix(sdk): redact credentials from debug and repr output", PR #2457) carries no Signed-off-by trailer, and a repo-wide code search for "Signed-off-by" returns no hits.

## Acceptance and assignment
- Claims happen by issue comment, not by assignment: on #593, outside user havya7 asked "I would like to work on this. Can I pick this up?" and maintainer toksdotdev answered "yes, feel free to :)" (2026-07-23) — the issue stayed unassigned.
- PRs link the issue they close ("Closes #593" in PR #2140).
- `.github/CODEOWNERS`: `* @appcypher @toksdotdev` — every path reviews back to two maintainers; PR #2140 sits at mergeable_state "blocked" awaiting their review.
- No PR template file exists (`.github/` holds only ISSUE_TEMPLATE/bug_report.md and feature_request.md); recent PRs use a short TL;DR / Description / Test Plan body, matching CONTRIBUTING.md's "clear summary and test plan".

## Commit style
Conventional Commits — "Use [conventional commits][conventional-commits] for commit messages." (`CONTRIBUTING.md`, linking https://www.conventionalcommits.org/en/v1.0.0/). Observed: "fix(sdk): redact credentials from debug and repr output" (PR #2457).

## Pull request template
None found (no PULL_REQUEST_TEMPLATE in repo root or `.github/`). De facto body from recent PRs: TL;DR / Description / Test Plan (PR #2140); small fixes use a one-paragraph summary plus test plan.

## Test command
DEVELOPMENT.md drives checks through `just` (justfile at repo root): `just test-snapshot` for the snapshot suite, `just test-snapshot-live` (and `just test-snapshot-live --layout flat`) for live VM tests; static checks quoted verbatim:
> - `cargo fmt --all --check` — formatting
> - `cargo clippy --workspace --all-targets -- -D warnings` — lints
> - `cargo doc` — documentation builds without warnings
(`DEVELOPMENT.md`)

Solo-contributor burden (from a real outside SDK PR's test plan, #2140): a Rust workspace where unit/snapshot tests and fmt/clippy/doc run locally, but live VM boot tests "requiring `libkrun` + downloaded runtime binaries" were skipped by that contributor locally. No exotic signing or accounts; live-microVM coverage is the hard part outside a Linux box with libkrun.

## Maintainer responsiveness
Two maintainers (@appcypher, @toksdotdev per CODEOWNERS) review and merge outside PRs continuously: in the 20-PR window above, 8 of 10 outside-human PRs merged (median ≈ 3.3 days open→merge), and five outside-human PRs merged 2026-12-17 → 2026-12-24 alone (#2457, #2358, #2387, #2401, #2421). First maintainer review in the pulled sample ranged 23 min to 5.7 d (n=4 formal); bot reviews land in minutes. Maintainers also land small fixes inside contributor PRs (#2421: "btw, i made a minor change to reject malformed hostnames before policy matching."). Caveat: the open queue is 30+ deep with two reviewers, so slow paths exist — PR #2140 has been in review since 2026-11-23 (last updated 2026-12-07).

## Fit and risks
- Scout may pick: design, ci — CONTRIBUTING.md invites feature requests and design/usage conversations in GitHub discussions and Discord; #593 poses design options (a)–(d) to the implementer; the Good First Issue label is applied to a CI issue (#473); AGENTS.md scope includes editing CI files.
- Beta software with breaking changes between minor versions (README: "still **beta software** — expect breaking changes"; 0.5.0 → 0.7.0 → 0.8.1 → releases/v0.9.0 within 2026). Re-verify any issue's API claims against main before starting — #703's text still says "in a future 0.5.0 breaking release" although v0.5.0 shipped months ago.
- Early-stage commercial stewardship: YC-backed, README carries a microsandbox-cloud upsell banner (confirmed by the research review, 2026-12-24); roadmap may tilt toward the cloud product.
- Two CODEOWNERS review everything; with a 30+ open-PR queue, non-urgent PRs can wait (#2140 open since 2026-11-23).
- Heavy bot traffic: Greptile review bot on every PR (greptile.json at root), Mintlify docs bot, Dependabot; one outside author opened ~14 PRs on 2026-12-23/24. Bot confidence comments are not maintainer verdicts.

## First-PR candidates (checked 2026-12-24)
1. **#703 — "Simplify SecretInjection: drop basic_auth and query_params flags"** — OPEN, unassigned, maintainer-filed (toksdotdev), no linked PR, previous claimant released it (2026-08-11): the one clear opening. Caveats: `Breaking Change` label; that claimant judged it "spans the shared Rust/TypeScript wire types, multiple SDKs, proxy behavior, and documentation". Claim by issue comment and agree scope (target release, which SDKs) with maintainers before coding.
2. **#593 — "Expose ergonomic create_with_progress / create_detached_with_progress in the Rust SDK"** — OPEN, unassigned, with detailed acceptance criteria, but NOT free: open PR #2140 (2026-11-23, "Closes #593", in review with both CODEOWNERS, last updated 2026-12-07) already implements it. Viable only if that PR is abandoned — ask in the issue first. (This revises the research review's preliminary "strongest" read, which did not check for linked PRs.)
3. **#473 — "define and enforce max threshold for agentd boot sequence in CI"** — OPEN but assigned to Unique-Usman: excluded.

If #703 proves too broad after scoping and #593 stays claimed, CONTRIBUTING.md's "Ways to Contribute" explicitly invites docs, tests, examples, and packaging improvements — a small docs/test fix in one file is the lowest-risk first PR while the Good First Issue pool refills (3 open today; the weekly scout should re-check the label).

## First-hand use
None found. Neither CONTRIBUTING.md nor AGENTS.md asks a contributor to attest that they personally use the project or to describe their own use case. The owner writes their own account in hq/upstreams.md; Product never does.

## Watchlist entry
    ### superradcompany/microsandbox
    Fork: (owner fills in their fork URL)
    Why I use it: (owner's own words)
    Apache-2.0, no CLA/DCO; Conventional Commits; PR = clear summary + test plan; checks per DEVELOPMENT.md (cargo fmt/clippy/doc, just test-snapshot). Maintainers @appcypher @toksdotdev (CODEOWNERS: all paths). First-PR candidate: #703 — claim by comment, confirm breaking-change scope first. Beta: re-verify APIs on main before starting. Profile: hq/upstreams/superradcompany-microsandbox.md.
