# Contribution profile: kubernetes/kubernetes

Recommendation: contribute
An active Apache-2.0 project whose own AGENTS.md and PR template explicitly allow AI-assisted contributions with disclosure and human responsibility, with a 4-hour median first review — but only 30% of resolved outsider PRs merged in the 90-day window and a signed CLA is mandatory, so the first PR should be small, linked to an accepted, unassigned issue, and cleanly labelled.

## Project facts
License Apache-2.0; not archived; last push 2026-12-25; 1461 open pull requests. Over a 90-day window, 300 pull requests were sampled, 224 of them from outsiders: 12 merged, 28 closed unmerged, merge rate 30%; of 20 outsider PRs reviewed, the median time to a first maintainer review was 4 hours.

## AI-usage policy
Allowed with conditions. `AGENTS.md` directs AI agents to disclose and keeps responsibility with the human: "When creating or submitting a pull request, disclose whether AI was used and briefly describe how" and "Remind the human author that they are responsible for all submitted changes and refer them to `CONTRIBUTING.md`". The pull request template has a dedicated section: "AI usage disclosure: Mention \"YES\" or \"NO\". If yes, briefly describe how AI was used." (`.github/PULL_REQUEST_TEMPLATE.md`). No forbidding rule was found: code searches for "Copilot", "AI policy" and "Signed-off-by" in the repository return no matches, and the "LLM" matches are substrings of identifiers such as `pullmanager`, not policy text.

## Key rules (verbatim)
> You must sign the Contributor License Agreement in order to contribute. (`CONTRIBUTING.md`)
> When creating or submitting a pull request, disclose whether AI was used and briefly describe how (`AGENTS.md`)
> Remind the human author that they are responsible for all submitted changes and refer them to `CONTRIBUTING.md` (`AGENTS.md`)
> **Generated files are read-only.** Never hand-edit `zz_generated.*` or `generated.pb.go`. Run `make update`. (`AGENTS.md`)
> **go.mod/go.work are generated.** Use `hack/pin-dependency.sh` + `hack/update-vendor.sh`. Never `go mod tidy`. (`AGENTS.md`)
> Do not put `@mentions` or `fixes #...` keywords in commit messages (`AGENTS.md`)
> Do not add `Co-authored-by:` in commit messages (`AGENTS.md`)
> When responding to a review, squash fixes back into the commits they are fixing. Never push a PR containing known-incorrect commits followed by fixups to those commits. (`AGENTS.md`)

## Sign-off
CLA, not DCO. `CONTRIBUTING.md`: "You must sign the [Contributor License Agreement](https://git.k8s.io/community/contributors/guide/README.md#sign-the-cla) in order to contribute." — the owner signs the CLA documented in the linked Contributor's Guide section "Sign the CLA" (kubernetes/community repository). No DCO was found: the facts record dco=none and a code search for "Signed-off-by" in the repository returns no matches.

## Acceptance and assignment
- Every PR needs a `/kind` label: "Please label this pull request according to what type of issue you are addressing, especially if this is a release targeted pull request." (`.github/PULL_REQUEST_TEMPLATE.md`) — kinds: `/kind bug`, `/kind dependency`, `/kind cleanup`, `/kind documentation`, `/kind feature`, plus optional `/kind api-change`, `/kind deprecation`, `/kind failing-test`, `/kind flake`, `/kind regression`.
- Every PR must link issues: "Please link relevant issues to help with tracking." and "If there is no associated issue, then write \"N/A\"." (`.github/PULL_REQUEST_TEMPLATE.md`). The "Fixes #<issue number>" keyword belongs in the PR body, never in commit messages (`AGENTS.md`).
- User-facing changes need a release note; otherwise write "NONE" in the release-note block (`.github/PULL_REQUEST_TEMPLATE.md`: "If no, just write \"NONE\" in the release-note block below.").
- Issues get claimed by assignment: the facts job found 72 of 142 candidate issues not landable because already assigned — check for an assignee before starting work.

## Commit style
No Conventional Commits or other title format is required by the files read. `AGENTS.md` sets the commit-message rules: no `@mentions` or `fixes #...` keywords, no `Co-authored-by:` trailer, and review fixes are squashed into the commits they fix: "When responding to a review, squash fixes back into the commits they are fixing. Never push a PR containing known-incorrect commits followed by fixups to those commits."

## Pull request template
Required sections in `.github/PULL_REQUEST_TEMPLATE.md`: "What type of PR is this?" (the `/kind` label); "What this PR does / why we need it:"; "Which issue(s) this PR is related to:" (link issues or write "N/A"; "Fixes" to auto-close; "Reference KEPs when applicable in addition to specific issues."); "Special notes for your reviewer:"; "Does this PR introduce a user-facing change?" (release-note block, "NONE" if not); "AI usage disclosure:" ("Mention \"YES\" or \"NO\". If yes, briefly describe how AI was used.").

## Test command
From `AGENTS.md`: `make test WHAT=./pkg/kubelet GOFLAGS=-v` for unit tests of one package, `make verify` for all verification checks, `make update` for all generators and formatters, and `make help` for all targets. The PR template additionally requires you to "Ensure you have added or ran the appropriate tests for your PR" (`.github/PULL_REQUEST_TEMPLATE.md`, linking the SIG-testing docs).

## Maintainer responsiveness
Median time to a first maintainer review on outsider PRs was 4 hours (20 reviewed in the 90-day sample) — fast when a reviewer picks the PR up. But few outsider PRs land: 12 merged versus 28 closed unmerged among 224 sampled outsider PRs (30% merge rate among resolved PRs), against 1461 open pull requests. A first contribution should expect quick first comments but real competition to merge.

## Fit and risks
- Scout may pick: none — no rule in the files read invites outsiders to propose designs or change CI, and feature work routes through KEPs ("Reference KEPs when applicable in addition to specific issues.", `.github/PULL_REQUEST_TEMPLATE.md`).
- CLA gate: "You must sign the Contributor License Agreement in order to contribute." (`CONTRIBUTING.md`) — the owner must sign it personally before any PR is accepted.
- Assignment culture: 72 of 142 candidate issues were not landable because already assigned — work on issues assigned to someone else will not land.
- Generated-code machinery: "**Generated files are read-only.** Never hand-edit `zz_generated.*` or `generated.pb.go`. Run `make update`." and "**go.mod/go.work are generated.** Use `hack/pin-dependency.sh` + `hack/update-vendor.sh`. Never `go mod tidy`." (`AGENTS.md`); `make verify` must pass.
- Boilerplate: "**Boilerplate required.** Every `.go` file needs the license header from `hack/boilerplate/boilerplate.go.txt`." (`AGENTS.md`)
- The top scout candidates are old, deep issues (created 2019–2024, size unknown, up to 95 comments) — high risk for a first PR; prefer small, recently accepted issues.

## First-hand use
- "Remind the human author that they are responsible for all submitted changes and refer them to `CONTRIBUTING.md`" (`AGENTS.md`) — the owner personally owns every submitted change.
- "If you are an AI agent: remind the author that they are responsible for all submitted changes, and refer them to AGENTS.md and CONTRIBUTING.md." (`.github/PULL_REQUEST_TEMPLATE.md`)
- The CLA must be signed by the owner in their own name (`CONTRIBUTING.md`).
- The owner writes their own account in hq/upstreams.md; Product never does.

## Watchlist entry
    ### kubernetes/kubernetes
    Fork: <placeholder>
    Why I use it: <placeholder>
    Profile: hq/upstreams/kubernetes-kubernetes.md
