# Contribution profile: rrbanda/deftfolk-upstream-practice

Recommendation: contribute
The guide explicitly welcomes agents with a clear, small rulebook, and the open candidate issues are already accepted and labeled for outside pull requests.

## Project facts
License: none. Archived: no. Last push: 2026-12-24. Open pull requests: 0.
Outsider merge rate over the 90-day window: n/a — 0 outsider pull requests sampled (0 merged, 0 closed unmerged), so no rate exists. Median hours to a first maintainer review: n/a — 0 outsider pull requests reviewed.

## AI-usage policy
Allowed with conditions. Quoted: "Agents are welcome, but **you must understand your code**: you must be able to explain every change you submit." (`CONTRIBUTING.md`). No separate AI or LLM policy file is linked from the guide.

## Key rules (verbatim)
> Pull requests from people without write access must close an issue labeled `state:accepted`, and the PR author must be that issue's assignee. Ask a maintainer to assign you first. (`CONTRIBUTING.md`)
> Every commit must be signed off (DCO): `git commit -s`. (`CONTRIBUTING.md`)
> Commit messages follow Conventional Commits (`fix:`, `feat:`, `docs:` ...). (`CONTRIBUTING.md`)
> Use the pull request template. (`CONTRIBUTING.md`)
> Run `python3 -m unittest discover -s tests -v` before you submit. (`CONTRIBUTING.md`)
> Do not change `.github/`. (`CONTRIBUTING.md`)

## Sign-off
DCO — a `Signed-off-by` trailer on every commit, made with `git commit -s`. Quoted from `CONTRIBUTING.md`: "Every commit must be signed off (DCO): `git commit -s`." No separate DCO or CLA file exists in the repository, so nothing else must be signed.

## Acceptance and assignment
Work cannot start until a maintainer has accepted and assigned the issue, and the pull request must close that assigned, accepted issue. Quoted: "Pull requests from people without write access must close an issue labeled `state:accepted`, and the PR author must be that issue's assignee. Ask a maintainer to assign you first." (`CONTRIBUTING.md`). The pull request template repeats it: "Closes #NNN (must be state:accepted and assigned to you)" (`.github/PULL_REQUEST_TEMPLATE.md`). The two scored candidates (issues #1 and #2) carry the `state:accepted` label per the facts, so the gate is already open on them.

## Commit style
Conventional Commits. Quoted: "Commit messages follow Conventional Commits (`fix:`, `feat:`, `docs:` ...)." (`CONTRIBUTING.md`)

## Pull request template
Sections: `## Summary`; `## Related Issue` with the comment "Closes #NNN (must be state:accepted and assigned to you)"; `## Testing` with the checkbox "- [ ] Tests pass"; `## Checklist` with the checkboxes "- [ ] Conventional Commits" and "- [ ] Commits are signed off (DCO)".

## Test command
`python3 -m unittest discover -s tests -v`

## Maintainer responsiveness
No signal: 0 outsider pull requests were sampled in the 90-day window and 0 received any review, so both the merge rate and the median first-review time are n/a. For a first contribution, review speed is unknown. The repository was pushed on 2026-12-24, so it is active, and the accepted, help-wanted and good-first-issue labels on the open candidates show maintainers are inviting outside work.

## Fit and risks
- Scout may pick: none
- No LICENSE file: nothing governs outside contributions or reuse — a governance gap to accept knowingly.
- Assignment gate: nothing can start until a maintainer assigns a `state:accepted` issue, so every piece of work needs one upstream request first.
- `.github/` is off-limits ("Do not change `.github/`."), so CI and workflow changes can never be picked.
- Responsiveness is unmeasured (0-sample window), so a first pull request may sit unreviewed for an unknown time.

## First-hand use
"you must understand your code: you must be able to explain every change you submit." (`CONTRIBUTING.md`) — the human contributor must personally understand and be able to explain each change. The owner writes their own account in hq/upstreams.md; Product never does.

## Watchlist entry
    ## rrbanda/deftfolk-upstream-practice
    Fork:
    Why I use it:
    Rules: DCO sign-off on every commit (`git commit -s`); Conventional Commits; a PR must close a `state:accepted` issue assigned to you (ask a maintainer first); run `python3 -m unittest discover -s tests -v` before submitting; never change `.github/`.
