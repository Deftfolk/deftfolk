# Deftfolk

**An AI crew that runs your product while you're away, and cannot go rogue.**

Your agents draft. GitHub only lets *you* ship.

[![check](https://github.com/Deftfolk/deftfolk/actions/workflows/check.yml/badge.svg)](https://github.com/Deftfolk/deftfolk/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

Deftfolk turns a Mac you own and the models you choose into a small, self-organising crew for one builder:

- a **business side** that researches what is worth building, writes specs, hears from users and drafts the launch;
- an **engineering side** that builds, independently reviews and releases;
- a **Chief of staff** you talk to in chat, who breaks your requests into work and brings back only the decisions that need you.

Every agent's authority is enforced *outside* the model: by GitHub branch protection, scoped credentials, deterministic workflows and hard budget caps. Agents never approve, merge, publish or spend beyond your limits, and no prompt can talk them into it.

---

## Why Deftfolk

Coding agents are powerful, but running them is still a job. You start sessions, watch them, re-run them when a model flakes, decide what to build next, and remember to tell anyone it shipped. At best you can supervise a handful of sessions before the context switching wins. Hosted "AI company" products remove the babysitting by asking you to trust an autonomous system with your repositories, your voice and your bill.

Deftfolk takes a third path:

| | Agent sessions you drive | Hosted autonomous agents | **Deftfolk** |
|---|---|---|---|
| Works while you're away | No | Yes | **Yes** |
| Who decides what ships | You, by watching | The product | **You, enforced by GitHub** |
| Covers business work too | No | Sometimes | **Yes: research, specs, feedback, launch drafts** |
| Runaway cost | Your problem | Credits run out | **Hard caps per agent, checked before every run** |
| Where it runs, which models | Your machine | Their cloud, their models | **Your Mac, open-weight models on an endpoint you control** |
| What it does when unsure | Asks you, constantly | Guesses | **Asks once, with options, in a decisions-only inbox** |

## How it works

```
  You ── chat ──► Chief of staff ── cards ──► Product · Researcher · Marketing
   │              (orchestrates, never         (each owns its work and checks
   │               does their work)             it before handing it on)
   │                                                     │ drafts and specs
   │ approve with one label, merge                       ▼
   └────────────────────────────► GitHub ◄──── Engineer · Reviewer · Release
                         (the record, and the authority)   (sandboxed GitHub Actions)
                                    ▲
                                    │ reads approvals, dispatches work, retries, escalates
                              Temporal workflows (deterministic: no model decides what runs)
```

- **You talk, the Chief of staff orchestrates.** It turns a request into briefed cards for the persona that owns each piece, tracks them, and replans when something stalls. It never writes the spec, the research or the copy itself.
- **Each persona is self-sufficient.** Product sharpens a question and hands it to the Researcher, then checks the brief that comes back. Marketing reads its own sources. Their drafts arrive as pull requests under `hq/`, and you accept one by merging it.
- **Work starts only from your approval.** A spec becomes work when *you* add `agent:ready`. Before every dispatch, the process layer re-reads that approval from GitHub, so an edit or an outsider's comment since you approved stops it. The Engineer reads exactly the text you approved, nothing else.
- **Independent review.** The Reviewer runs on a different vendor's model, checks every acceptance criterion and cannot approve. Only you merge.
- **Nothing to chase.** `#decisions` holds only what needs you, each item with options; everything else goes to a quiet `#crew` feed. A short brief every morning, a review against your goals every Monday.

## Models: self-hosted and open-weight

Deftfolk runs on **open-weight models served from an endpoint you control**: your own inference server or a private model service. It speaks the OpenAI-compatible API, so any server that does (vLLM and others) works. No model provider is built in, and your code and documents go only to the endpoint you choose.

Each role gets a model chosen for it, and **the Reviewer is always a different model family from the Engineer**, so no model ever grades its own work. On GitHub, the Engineer and Reviewer each fall back within their own side when a model is unavailable, and never onto the other side's model. The chat personas' fallback is configured but not yet applied by the installer. A typical setup, the one Deftfolk itself runs on:

| Role | Model | Fallback |
|---|---|---|
| Engineer | GLM (`glm-53-flash`) | Nemotron (`nemotron-cascade-2-30b`) |
| Reviewer | Qwen (`qwen38-27b`) | Gemma (`gemma4`) |
| Chief of staff, Product, Researcher, Marketing | GLM (`glm-53-flash`) | Qwen (`qwen38-27b`) |

Models are set per install in your local configuration, never in the repository. Swap in any models your endpoint serves; keep the builder and the reviewer on different families.

## You stay in charge

- **Authority outside the model.** Branch protection, CODEOWNERS and per-agent GitHub Apps with minimal permissions mean no agent identity can merge, push to your default branch or approve. Conformance tests check this, and two adversarial audits tried to break it ([threat model](docs/threat-model.md)).
- **Spend caps.** Daily and monthly caps per persona, metered from token counts at prices you set, checked before every dispatch and scheduled job; when a cap is reached the worker's workflow is disabled on GitHub. They are admission checks on estimates, not provider-enforced limits: chat and work already running are not capped, and all personas share one model key ([D-128](docs/decisions.md)).
- **One stop switch.** `deftfolk stop` halts all agent work and keeps chat available. `resume` brings it back.
- **Low-trust readers.** The persona that reads the web holds no write access of any kind. Drafts from untrusted sources reach you only as pull requests.
- **Safe upgrades.** The crew runs from a pinned, reviewed release, never from the working tree it edits. `deftfolk upgrade` tests a release before switching to it, and rolls back if applying it fails.
- **Yours.** Everything runs on your Mac and in your GitHub account. Credentials live on your machine and in GitHub secrets, never in a repository. (On GitHub Free, your model endpoint's address and model names do appear in generated workflow files; see [D-113](docs/decisions.md).)

## Status

**Alpha.** Deftfolk runs live on its own repository and a sandbox, and is becoming its own first customer. It is not yet ready for a first-time owner without help.

| Capability | Built | Proven live |
|---|---|---|
| Owner-only approval and merge, stop switch, injection resistance | ✅ | ✅ |
| Request → spec → build → independent review → merge | ✅ | ✅ (including through the Temporal process layer) |
| Chief of staff orchestration; self-sufficient personas | ✅ | 🟡 routing and handoffs seen live |
| Feedback triage, weekly review, daily brief, release drafts | ✅ | ✅ |
| Research brief and marketing drafts as pull requests | ✅ | ✅ (merged into `hq/`) |
| Spend caps (admission checks on estimates) | ✅ | 🟡 held workers live; the GitHub disable and re-enable cycle is partly exercised |
| Model fallback and retries | 🟡 GitHub workers only | ⏳ awaiting a live outage |
| Reminders for waiting decisions, persona-card supervisor | ✅ | ⏳ awaiting a real wait or outage |
| Encrypted backups and a timed restore drill | ✅ | ✅ (restore and reconnect in about 4 minutes) |
| Guided install in about an hour | 🔨 install guide in progress | ❌ |
| Sales drafts, office view | Planned | — |

Every claim above is backed by a test, a recorded live run, or a decision in [docs/decisions.md](docs/decisions.md). The [acceptance tests](docs/acceptance.md) say what "proven" means.

## Get started

**You need:**
- an Apple Silicon Mac (an always-on Mac mini is ideal) with Podman;
- a GitHub organization;
- an OpenAI-compatible model endpoint, with two model families so the reviewer is independent.

**Install.** Follow [the install guide](docs/install.md): a working Deftfolk on an Apple Silicon Mac you own, in about an hour, stopping at every step that needs you. Experts can instead hand the [bring-up guide](.claude/skills/deftfolk-bringup/SKILL.md) to a coding agent and ask it to *install Deftfolk*; it stops at each owner checkpoint, such as creating the crew's GitHub Apps.

**Day to day:**

```sh
deploy/bin/deftfolk status               # crew release, containers, board
deploy/bin/deftfolk connect owner/repo   # give the crew a repository
deploy/bin/deftfolk upgrade --latest     # test, then switch to the latest reviewed release
deploy/bin/deftfolk spend report         # spend per persona against its caps
deploy/bin/deftfolk stop | resume        # the stop switch
deploy/bin/deftfolk backup | restore     # encrypted backups
```

The Temporal web UI on `http://127.0.0.1:8233` shows every piece of work in progress and what it is waiting on.

## Built on

Deftfolk is a thin composition of proven open-source projects, plus the glue that makes them one accountable crew:

| Layer | Project |
|---|---|
| Personas, chat gateway, work board | [Hermes Agent](https://github.com/NousResearch/hermes-agent) |
| Engineer, Reviewer, Release (sandboxed) | [GitHub Agentic Workflows](https://github.com/github/gh-aw) |
| Durable orchestration | [Temporal](https://github.com/temporalio/temporal), self-hosted in the pod |
| Chat | [Mattermost](https://mattermost.com), self-hosted |
| Private web search for research | [SearXNG](https://github.com/searxng/searxng) |
| Quality skills | [Superpowers](https://github.com/obra/superpowers) |
| Record and authority | GitHub |
| Runtime and backups | Podman, restic |

## Roadmap

1. **Prove it:** complete live runs of every flow, a timed restore drill, and an unaided install by a new owner.
2. **Bring your own engine:** choose another gh-aw engine for the Engineer, with the Reviewer always kept on a different model family.
3. **Nothing to chase:** reminders and escalation for waiting decisions, plus recovery when a persona's work is interrupted.
4. **Sales drafts** and a richer **office view**.

The why behind each step is in [docs/product.md](docs/product.md).

## Learn more

| | |
|---|---|
| What it is and why | [Product definition](docs/product.md) |
| What using it is like | [Experience design](docs/experience.md) |
| How it works | [Architecture](docs/architecture.md) |
| How it stays safe | [Threat model](docs/threat-model.md) · [Security policy](SECURITY.md) |
| Every decision and why | [Decision record](docs/decisions.md) |
| Prior art we compared | [Landscape](docs/landscape.md) |
| Contributing | [CONTRIBUTING.md](CONTRIBUTING.md) · [Engineering guide](AGENTS.md) |

> This repository also contains an earlier, offline organisation compiler (`office/`, `org/`, `workflows/`, `governance/`, `examples/`). The running crew does not use it; it will be retired or folded in ([products.md](docs/products.md)).

## License

[MIT](LICENSE)
