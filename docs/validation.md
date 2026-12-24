# Validation kit

Status: draft. This kit tests whether Deftfolk solves a real problem for experienced developers, using what they have done rather than what they say they would do. The success measures it feeds are in [product.md](product.md) (Success measures); the report it relies on is `deftfolk outcomes` (D-143).

## Who to talk to

Ten to fifteen experienced developers who already delegate some coding to agents and keep more than one repository going:

- developers with several side projects or small products, each in its own repository;
- open-source maintainers and regular contributors;
- platform engineers who look after shared tooling across many repositories;
- heavy users of Claude Code, Codex or OpenCode.

Aim for at least three people from each of the first three groups. Exclude friends of the project and anyone who has contributed to it. Record each person's group, number of active repositories and current agent tools before the interview.

## Problem interview (30 minutes, before any demonstration)

Ask about the last time something happened, not about the future. Never ask "would you use this" or "would you pay for this"; answers to hypothetical questions do not predict behaviour.

1. Tell me about the last piece of work you handed to a coding agent. What was it, and what happened next?
2. How long did you spend on it after the agent finished: reading, fixing, re-running, explaining again?
3. When did an agent's change last reach your main branch without you editing it? How often does that happen?
4. In the last month, which repositories went untouched because you had no time? What was waiting in them?
5. How do you decide what an agent is allowed to do in a repository? Has that ever gone wrong? What did you change afterwards?
6. Who or what reviews an agent's change before you merge it today?
7. What have you tried to run agents across more than one repository or more than one model? What made you stop or continue?
8. What did you spend on models and agent tools last month, and who paid?

Note exact numbers and named tools. A problem the person has already spent time or money on counts as evidence; a problem they agree with when prompted does not.

## Feature trials (two weeks, on the person's own repository)

Run these only with people whose interview showed the problem. Install with them; use a repository they actually work in.

| Trial | What the person does | What it tests |
|---|---|---|
| T1 Install and connect | Follows [install.md](install.md) and connects one repository | Install time and where they get stuck |
| T2 Delegate three issues | Writes three small issues and labels them `agent:ready` | Approval to ready-to-merge and to merge, end states |
| T3 Review and merge | Reviews each agent pull request with the Reviewer's verdict, merges or rejects | Merges without owner edits, owner interventions |
| T4 Failure and recovery | Delegates one issue that is likely to fail review | Automatic fix or supersede runs, whether escalation is clear |
| T5 Second repository | Connects another repository and delegates there | Whether work across repositories stays manageable |
| T6 Stop switch | Runs `deftfolk stop` mid-run, then `deftfolk resume` | Trust in the controls |

Do not help during the trial beyond fixing defects. Every time you step in, write down why; that is a finding.

## What to measure

Most figures come from `deftfolk outcomes --days 14 --json`, run at the end of the trial; the rest from the interview and a short exit call.

| Measure | Source |
|---|---|
| Install to first merged agent pull request (hours) | Observed in T1, plus the first `merged_at` in the report |
| Delegated items and end states | `delegated`, `states` (merged, open, stuck, closed-unmerged) |
| Agent pull requests merged without owner edits | `merged_without_owner_edits` |
| Owner interventions per merged pull request | `interventions_per_merged` (comments, commits, re-approvals, manual runs) |
| Approval to ready-to-merge, approval to merge | `hours_to_ready`, `hours_to_merge` (median, p90) |
| Recoveries without the owner | `recoveries` |
| Independent review on the merged head | `reviewed_on_merged_head`, `passed_on_merged_head` |
| Owner minutes per merged pull request | Self-reported at the exit call; compare with the intervention count |
| Repeat use | Issues delegated in week two compared with week one |
| Continued use | Still delegating 30 days after the trial, unprompted (`deftfolk outcomes --days 30`) |
| Willingness to keep it | Exit call: "What would you replace it with if it disappeared tomorrow?" |

The report counts only what GitHub records. It does not see the owner's reading time, local edits that never reach GitHub, or work outside the connected repositories; ask about those directly.

## Scorecard

These are initial decision thresholds chosen for this project to decide whether to continue, change direction or stop. They are not industry benchmarks and should be revised after the first five trials.

| Signal | Continue | Revisit | Stop or change direction |
|---|---|---|---|
| Interviewees with the problem shown by past behaviour | 8 or more of 12 | 5 to 7 | 4 or fewer |
| Trials reaching a merged agent pull request on install day | 70% or more | 40 to 69% | under 40% |
| Merged without owner edits, across all trials | 50% or more | 30 to 49% | under 30% |
| Owner interventions per merged pull request (median) | 1 or fewer | 2 | 3 or more |
| Owner minutes per merged pull request (median, self-reported) | under 10 | 10 to 20 | over 20 |
| Approval to merge (median) | same day | within two days | longer |
| Delegated items stuck or closed unmerged | 25% or fewer | 26 to 40% | over 40% |
| Participants delegating more in week two than week one | 50% or more | 30 to 49% | under 30% |
| Participants still delegating 30 days later | 40% or more | 20 to 39% | under 20% |

Decide on the whole card, not one row. A good result on time and edits with poor continued use means the work is useful but not frequent enough to need an office; poor results on edits and interventions mean the agents are not yet good enough, whatever the interviews said.
