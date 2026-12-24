# Open-source landscape: adopt, borrow or build

Status: decided 2026-12-23 (D-111). Four independent evaluations checked each project's current repository and docs. Paperclip, fullsend and OpenHands were also run in throwaway containers without credentials. Key claims were re-checked before this summary.

## The answer in one paragraph

Deftfolk does not need to reinvent its parts: agent runtimes, sandboxed coding agents, research agents, reviewers and chat all exist as maintained open-source projects. None of them ships the whole Deftfolk loop. That loop is a business crew and an engineering crew joined by the spec and the release, with business drafts and code approved the same way, by the owner merging, and authority enforced by GitHub rather than by the tool's own app. The closest projects (Paperclip, Cyber AI Team, Soleur) keep approvals in their own databases. So Deftfolk should stay a thin, opinionated composition and build only the loop, the owner-authority configuration and the business crew's skills.

## Verdicts by layer

| Layer | Decision | What |
|---|---|---|
| Owner authority enforced by GitHub | **Build** (configuration) | Branch protection, CODEOWNERS, App permissions, the Engineer's approval gate. No project does this. This is the core differentiation |
| Agent runtime, schedules, chat front door | **Adopt** (keep) | Hermes Agent with Mattermost. [OpenClaw](https://github.com/openclaw/openclaw) (MIT, Mattermost and GitHub extensions) is the fallback if Hermes stalls |
| Coordination glue | **Keep thin, borrow** | Keep the Hermes board and the facts scripts. Borrow from fullsend: fix budgets, a `needs-human` escalation label, skipping re-review when the diff is unchanged, a kill switch. Borrow from Paperclip: the executor is never the reviewer, low-trust quarantine for agents that read outside input, budget hard stops, goals carried into every task, exportable team templates |
| Engineering loop | **Adopt** (keep gh-aw), **try** PR-Agent | gh-aw stays for the Engineer and Release. [PR-Agent](https://github.com/The-PR-Agent/pr-agent) (MIT, any model) is a candidate to replace the custom Reviewer |
| Research | **Adopt** (Hermes, built in) | Hermes's web, planning and delegation toolsets with a SearXNG backend and its `grounded-citations` skill, in a low-trust Researcher profile (D-116). Deep Agents and GPT Researcher were not needed |
| Marketing | **Borrow** | Skill content from [marketingskills](https://github.com/coreyhaines31/marketingskills) (MIT): copywriting, CRO, SEO |
| Quality skills | **Adopt** (skills) | [Superpowers](https://github.com/obra/superpowers) 7.1.0 (MIT): `test-driven-development`, `writing-good-tests` and `verification-before-completion` for the Engineer, `verification-before-completion` for the Reviewer, and an adapted `brainstorming` for Product (D-117) |
| Design discovery | **Borrow** (method only) | [gstack](https://github.com/garrytan/gstack) office-hours (MIT, Garry Tan; read at commit 225af30): Builder mode, the premise challenge, "what if we do nothing", reuse before building and mandatory alternatives (minimal and ideal), rewritten as Product's `design-discovery` skill. No text copied; the startup diagnostic, YC closing and OpenClaw session and memory steps are left out (D-139) |
| Sales | **Build** (skills only) | Drafts-only prospect research, pipeline and outreach. [OpenOutreach](https://github.com/eracle/OpenOutreach) sends email itself, so borrow only its research approach |
| Self-hosted packaging, any model | **Adopt** (keep) | Podman, Hermes, restic |

## Why not adopt the big three

| Project | Verdict | Deciding reasons |
|---|---|---|
| [Paperclip](https://github.com/paperclipai/paperclip) (MIT, very active) | Borrow | It would replace GitHub as the record with its own Postgres task system, and keep approvals in its own database where board users can bypass them. No Mattermost. Webhooks on localhost pull toward Paperclip Cloud. It does sit above Hermes through an adapter, so it can be reconsidered later |
| [fullsend](https://github.com/fullsend-ai/fullsend) (Apache-2.0, pre-1.0) | Borrow | The model gateway URL can only come from a committed file (its ADR 0137, confirmed hands-on). By default it relies on a hosted token mint and shared Apps, so a third party holds keys that can write to your repositories. Its reviewer approves pull requests. Fast churn |
| [OpenHands](https://github.com/OpenHands/OpenHands) (MIT, very active) | Borrow; its SDK is a future option | Running locally keeps the endpoint off GitHub, but untrusted repository code would run on the owner's Mac near the local keys, with weak default isolation. Its GitHub integration acts as the triggering user and can approve |
| [aidlc-workflows](https://github.com/awslabs/aidlc-workflows) (MIT-0, very active, AWS) | Borrow methods only, not now (2026-12-24) | A staged development lifecycle with an engine and gates for an interactive coding-assistant session. Not adopted: its gates need a live human in the session (a headless Engineer would have to turn them off), its review receipts are repository files anyone with write access can forge, and it keeps its own record in each repository beside GitHub. Worth borrowing later: an edge-case checklist for specs, a failing-first regression test for every fix, and a breakdown of multi-repo work into units with no circular dependencies. A baseline on 2026-12-24 found 0 of 27 Reviewer verdicts caused by spec gaps, so re-check after about 20 Engineer PRs on real work. Assessment: deftfolk-assessment/AIDLC-ASSESSMENT.md (local) |

## The endpoint problem is not solved anywhere

No project runs agents on GitHub-hosted runners against a private model endpoint without exposing the endpoint in a public repository. gh-aw and fullsend both put it in committed files. The ways out remain: private repositories with GitHub Team, a public model provider, an owner-controlled proxy domain, or a hardened local worker (the OpenHands SDK route).
