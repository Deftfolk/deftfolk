# Assumptions register

Status: open. Recorded 2026-12-22.

The design in [architecture.md](architecture.md) rests on the facts below. None is treated as true until it is verified. Each entry says where the claim comes from, which decisions in [decisions.md](decisions.md) depend on it, how it will be verified, and what happens if it is false.

**Evidence levels**

- **Documented**: stated in the project's own documentation, read but not yet tested.
- **Reported**: from a third party or another of the owner's repositories (alt-infra).
- **Unverified**: inferred, or from general knowledge.

**Verification tasks**

- **T5 to T9**: desk research from primary sources.
- **T10 to T16**: spikes on the Mac mini with dummy credentials and a throwaway repository.

## Phase 1 results (desk verification, 2026-12-22)

Results come from reading primary sources: project documentation and source code, and docs.github.com. Nothing was run, so anything marked *live test* still needs a spike. Hermes source was read at tag v1.0.8.

| ID | Verdict | Finding | Source |
|---|---|---|---|
| A-01 | Confirmed | The dispatcher sets `HERMES_HOME` to the assignee's profile and runs the turn with that profile's `.env`, SOUL.md and model. **Workers use the profile's `platform_toolsets.cli`**, not its Mattermost toolsets. | Hermes `hermes_cli/kanban_db_dispatch.py`, `kanban_worker_env.py` |
| A-02 | Confirmed | One gateway serves all profiles by default (`kanban.dispatch_profiles` unset). The "three daemons" wording is legacy. A separate `hermes kanban daemon` would race the gateway. | Hermes `kanban.md`, `kanban-multi-gateway.md` |
| A-03 | Confirmed, with a Mac risk | Board at `/opt/data/kanban.db`, profiles at `/opt/data/profiles/<name>/`, all in one volume by design. **Bind mounts over virtiofs on macOS can corrupt SQLite WAL files**, so use a named Podman volume. | Hermes `kanban_db.py`, `docker.md` |
| A-04 | **Refuted** | No per-actor or per-tool permissions on the board. `kanban` is one all-or-nothing toolset. Any holder can create, link and unblock cards, and can complete cards that are not running. The dashboard grants every action to whoever holds its session token. | Hermes `tools/toolsets.py`, `kanban.md` |
| A-05 | Confirmed | `--completion-contract OWNER/REPO` or a PR URL blocks completion until the required checks pass at the head commit. It calls the **`gh` command-line tool**, using the assignee's own read-only `GH_TOKEN`. | Hermes `kanban_pr_acceptance.py` |
| A-06 | Partly | `kanban.orchestrator_profile` only decides who owns the root card. **There is no `kanban-orchestrator` skill**; orchestration guidance is injected automatically. `auto_decompose` is on by default; turn it off with `kanban.auto_decompose: false` and `auto_subscribe_on_create: false`. | Hermes `kanban.md`, `kanban_decompose.py` |
| A-07 | Confirmed | `hermes backup` takes a consistent full backup while running (not `--quick`, which leaves out the board). Restore with `hermes import`. **The zip contains `.env` files**, so it must be encrypted. | Hermes `backup.py` |
| A-08 | Confirmed | Profile multiplexing is always on. Each profile needs its own `MATTERMOST_TOKEN`; duplicate tokens are refused. | Hermes `multi-profile-gateways.md` |
| A-09 | Confirmed | `mcp_servers.<name>.url`, `headers`, `tools.include` and `tools.exclude`. `${VAR}` resolves from the profile's `.env`, and an unset variable in a remote URL or header fails closed. | Hermes `mcp-config-reference.md` |
| A-10 | Confirmed | `agent.disabled_toolsets` applies to chat, Kanban workers, cron jobs and delegated children. Also disable `computer_use`, `delegation`, `cronjob`, `connections` (it can install MCP servers) and `skills` writes. **Never disable `kanban` for a worker.** | Hermes `tools/toolsets.py`, `cron/scheduler.py` |
| A-11 | Confirmed | The Mattermost adapter denies all users unless `MATTERMOST_ALLOWED_USERS` (user IDs) is set. Mentions are required by default. | Hermes `messaging/mattermost.md` |
| A-36 | Confirmed | Stable **v1.0.8** (2026-12-20). Four published advisories, all fixed at or before 1.0.1. Image `nousresearch/hermes-agent`, amd64 and arm64; data in `/opt/data`; run with `gateway run`; no inbound port needed for Mattermost. | GitHub releases and advisories; Hermes `Dockerfile` |
| A-12 | Confirmed | Pi picks authentication from the model prefix. A custom endpoint works with `model-provider: openai` plus `engine.env.OPENAI_BASE_URL`, with its host added to `network.allowed`. **Threat detection uses Copilot by default**, so another detection engine must be configured (A-41). | gh-aw `reference/engines/pi.md`, `reference/auth.mdx` |
| A-37 | Partly confirmed | The endpoint (the owner's shared model gateway; its URL lives only in `.local`, never in git) is a public HTTPS host and serves chat models with the owner's key. Reaching it from GitHub runners is still to be shown in T14. An earlier sandbox endpoint ran out of token budget. | Live test, 2026-12-22 |
| A-38 | Partly confirmed | `/v1/responses` returns valid responses for all five chat models, so Codex's protocol is served. A real Codex run is still needed (T14). | Live test, 2026-12-22 |
| A-40 | Confirmed, with a condition | All five chat models call a tool and use its result correctly. **Qwen3.8-27B** found a fact hidden in a 134K-token prompt with default settings. **GLM-5.3-flash** accepted 118K tokens but reasoned without answering at default settings; with `reasoning_effort: low` it answered correctly at about 61K tokens. GLM therefore needs an explicit reasoning level (Hermes provider `extra_body`). Embedding model `bge-m3` does not support chat. | Live test, 2026-12-22 |
| A-05 | **Confirmed live (#7)** | The completion contract ran `gh` with the read-only token, resolved the required context `test` from branch protection, verified it passed at the exact PR head commit, and only then let the card complete (`pr_acceptance ok: True`). | Live test, 2026-12-22 |
| A-16 | **Confirmed live (#7)** | A Chief of staff session dispatched `engineer.lock.yml` through `actions_run_trigger`; GitHub records the trigger as `deftfolk-chief-of-staff[bot]`. | Live test, 2026-12-22 |
| A-43 | **Resolved (owner, 2026-12-22)** | The owner uses Deftfolk personally, not as a business, so Tailscale's free Personal plan applies ("only suitable for non-commercial use"; up to 6 users, unlimited user devices, 50 tagged resources). Sign up with a personal identity such as GitHub or Gmail; a custom domain counts as business use. The Standard plan ($8 per user per month) applies if that changes. | tailscale.com/pricing; owner statement |
| A-41 | **Answered (#3)** | With the Pi engine, threat detection always runs on Copilot. Setting `threat-detection.engine.id: codex` with the endpoint's `env` compiles and ran on the owner's endpoint. | Live test, 2026-12-22 |
| A-42 | **Refuted (#5)** | The official Hermes v1.0.8 image has no `gh` tool (`git` is present). A derived image is needed (D-82). | Live test, 2026-12-22 |
| A-39 | Confirmed (documented) | Pi inside gh-aw accepts a custom OpenAI-compatible endpoint through `model-provider: openai` and `engine.env.OPENAI_BASE_URL`. A live run is still needed (T14). | gh-aw `reference/engines/pi.md` |
| A-13 | Confirmed | Codex needs `CODEX_API_KEY` or `OPENAI_API_KEY`. ChatGPT login is unsupported. `model` must be set. | gh-aw `reference/engines/codex.md` |
| A-14 | Confirmed | `safe-outputs.github-app: {client-id, private-key, repositories}` mints tokens scoped to the safe-output operations. A per-output override is possible. | gh-aw `reference/auth.mdx` |
| A-15 | Confirmed for same-repository use | `dispatch-workflow` passes inputs; the target must declare matching `workflow_dispatch.inputs`. | gh-aw `reference/safe-outputs.md` |
| A-16 | Confirmed | An external caller can start a workflow through `workflow_dispatch` with inputs. The caller needs `actions: write`. If `on.roles` is narrowed, App senders must be listed in `on.bots`. | gh-aw `reference/triggers.md`, `pkg/workflow/role_checks.go` |
| A-17 | Confirmed | `create-pull-request.github-token-for-extra-empty-commit: app` triggers CI with the workflow's App identity. | gh-aw `reference/triggering-ci.mdx` |
| A-18 | Confirmed, with limits | Fallback works only within the same provider, and not on authentication errors, rate limits or policy failures. | gh-aw `reference/engines.md` |
| A-19 | Confirmed, with a trap | Label allow lists work. **If `remove-labels.allowed` is omitted, any label can be removed**, so it must always be set. | gh-aw `reference/safe-outputs.md` |
| A-20 | Confirmed, with a trap | `allowed-events` is enforced in code. **If omitted, APPROVE is allowed**, so it must always be set. | gh-aw `actions/setup/js/submit_pr_review.cjs` |
| A-21 | Confirmed | `tools.repo-memory` (a git branch, no expiry) and `tools.cache-memory` (expires after 7 days unused). | gh-aw `reference/repo-memory.md`, `cache-memory.md` |
| A-22 | Confirmed | `observability.otlp.endpoint` exports traces; `gh aw audit` and `gh aw logs` give structured run records. | gh-aw `reference/open-telemetry.mdx` |
| A-23 | **Refuted for this design** | Runners must be Linux with a Docker daemon. macOS is not supported and Podman is never mentioned. | gh-aw `reference/self-hosted-runners.md` |
| A-24 | Confirmed | Hosted jobs stop after 6 hours; a workflow run can last 35 days. | docs.github.com Actions limits |
| A-25 | **Plan-dependent; confirmed live on a public repository** | Rulesets, branch protection and CODEOWNERS enforcement work on public repositories on every plan, and on **private repositories only on Team or higher**. Rulesets cannot limit *who* merges; classic branch protection's push restriction can (*live test*). | docs.github.com rulesets, protected branches, pricing |
| A-26 | **Refuted for private repositories** | Required reviewers on environments work for private repositories only on Enterprise Cloud. Team has environments without required reviewers. | docs.github.com environments |
| A-27 | **Plan-dependent** | Dependabot works everywhere. Secret scanning and CodeQL are free on public repositories; on private repositories they are paid add-ons that require Team. | docs.github.com security features |
| A-28 | **Confirmed live (T13b, 2026-12-22)** | On the sandbox: the engineer App could open a PR but could not push to `main` (409), approve its own PR (422), merge without the owner's review (405), merge with only the reviewer App's approval (405, code-owner review still required), or **merge after the owner approved** (405, push restriction). The reviewer App could not merge (403). The owner's merge succeeded. Note that GitHub *accepts* an APPROVE review from an App, but it does not satisfy code-owner review; gh-aw configuration forbids it anyway (D-57). Earlier desk finding: | An author can never approve their own pull request. Any actor with Contents write can merge once the rules are satisfied, so limiting merging to the owner needs the push restriction (*live test*). Never give an App admin rights or a bypass. | docs.github.com approving with required reviews, rulesets |
| A-29 | Partly confirmed | A per-user LaunchAgent starts the Podman machine **at login**. Containers need `--restart=always` plus `podman-restart.service` inside the VM. FileVault blocks automatic login, so after a power loss the owner unlocks the Mac, locally or over SSH on macOS 26 and later. | Podman `docs/tutorials/macos_autostart.md`; Podman issues |
| A-30 | Refuted (no official arm64 image) | Only amd64 images exist. It runs under emulation, as alt-infra proves. Performance is not measured. | Mattermost knowledge base |
| A-31 | Partly (preview quality) | GPU access from containers through libkrun and Vulkan reaches about 75–80% of native speed; the faster path is a non-upstreamed preview. Running inference natively is recommended. | Red Hat developer articles; krunkit issues |
| A-32 | Confirmed | Hermes rejects models with less than 64K context. Qwen3-Coder-30B-A3B is the most reliable reported local tool caller. 48 GB is enough. | Hermes source and issue #53347; third-party tests |
| A-33 | Confirmed | Organisation Copilot billing needs an organisation repository with centralised billing; otherwise a user-owned fine-grained token. | gh-aw `reference/auth.mdx`, billing |
| A-34 | Confirmed | Consumer subscriptions must not power Hermes or gh-aw; use API keys. | Anthropic consumer terms; OpenAI terms |
| A-35 | Confirmed for Anthropic, OpenAI and Copilot | Retention defaults are 30 days, with zero retention by approval. **For the owner's own OpenAI-compatible endpoint, retention depends on that provider.** | Provider documentation |
| — | New facts | The GitHub MCP server image is multi-architecture and has an HTTP mode on port 8082. restic publishes arm64 images. gh-aw stable is **v1.4.8**. Engines serialise by default (`gh-aw-{engine}` concurrency group). Protected files (including `.github/`) are on by default. `merge-pull-request` exists as an experimental safe output and must never be enabled. | gh-aw and project sources |

## Hermes and Kanban

| ID | Claim | Evidence | Decisions | Verify | If false |
|---|---|---|---|---|---|
| A-01 | A Kanban worker runs with the assigned profile's own SOUL.md, toolsets, model and credentials, not the gateway's defaults. | Unverified: docs hint at it, for example a credential missing from "deploy-bot env". | D-16, D-17, D-32 | T5, T11 | One gateway per profile sharing a board, if supported. Otherwise reconsider the harness. |
| A-02 | One gateway's dispatcher serves cards for all profiles on one board. | Documented in the Kanban tutorial, but the wording is inconsistent ("three daemons"). | D-17 | T5, T11 | Run one dispatcher per profile. |
| A-03 | Profile homes and the board database can share one Podman volume without breaking the rule "one gateway per data directory". | Unverified | D-17, D-35 | T11 | Separate volumes, shared board path. |
| A-04 | Moving a card into work can be limited to the owner. | Unverified. Kanban's scope note says "governance gates remain user-space". | D-17, D-30 | T5, T11 | The GitHub `agent:ready` label stays the only approval. The coordinator checks who applied it, and rulesets act as the backstop. |
| A-05 | PR completion contracts keep a card open until the required GitHub checks pass, and are configurable per card. | Documented, briefly. | D-17, D-25 | T5, T15 | The coordinator polls PR state through the GitHub MCP server. |
| A-06 | An orchestrator profile (`kanban.orchestrator_profile`, `kanban-orchestrator` skill) supports the coordinator role in D-23. | Documented | D-23 | T5, T11 | Implement coordination as the Chief of staff's skills on top of plain Kanban tools. |
| A-07 | The Kanban database can be backed up consistently while the gateway runs, and restored. | Unverified | D-36 | T10, T11 | Stop the gateway briefly for each backup. |
| A-08 | One gateway runs several Mattermost bots, one per profile. | Reported: alt-infra verified profile multiplexing on 2026-12-22 (Hermes v1.0.5). | D-16, D-38 | T12 | One gateway per bot. |
| A-09 | Remote MCP servers are configured with `url`, `headers` and per-server `tools.include` lists. | Documented | D-13, D-32 | T12 | — |
| A-10 | Per-profile `agent.disabled_toolsets` reliably removes terminal, file, code execution and browser tools. | Documented; the existing renderer already uses it. | D-13, D-32 | T11 | Run tool-free profiles in a separate gateway. |
| A-11 | Mattermost access denies everyone by default and allows only listed users. | Documented | D-38 | T12 | — |
| A-44 | A monitor job (`--monitor-script`) offers a changed input again when the agent run it woke fails. | **False, observed** (S-040, 2026-12-24; Hermes v1.0.8, upstream a6a70598): `cron/monitor.py` `check_monitor` persists the new hash "BEFORE the agent runs", and `cron/scheduler_pregate.py` commits the staged hash when the run is admitted, not when it succeeds. A run that then failed (a model endpoint 401) left idea #55 unhandled for good. **Known issue to report upstream:** commit the monitor state only on a successful run, or offer an option for it. | D-151 | Live scenario S-040; offline `tests/test_jobs.py` `FeedbackRetries` | Done (D-151): no job uses a monitor; the job scripts gate themselves (no work wakes nobody) and offer an item again, with backoff, until it leaves its list (`feedback_state.py`). |
| A-36 | The current stable Hermes release (reported as v1.0.8, 2026-12-20) can be pinned, with no unpatched critical advisory. | Reported | D-16, D-40 | T5 | Pin the last safe version, or wait for a fix. |

## gh-aw and coding

| ID | Claim | Evidence | Decisions | Verify | If false |
|---|---|---|---|---|---|
| A-12 | The Pi engine chooses authentication from the model prefix: Copilot by default (a personal token in personal repositories), `anthropic/` with `ANTHROPIC_API_KEY`, and `openai/` or `codex/` with an OpenAI key. | Documented (gh-aw authentication reference). | D-19 | T6, T14 | Use the Claude or Codex engine for the Engineer. |
| A-13 | The Codex engine needs `OPENAI_API_KEY` or `CODEX_API_KEY`. ChatGPT subscriptions are not supported. | Documented | D-20 | T6 | Use a reviewer on another engine with a different-vendor model. |
| A-14 | Safe outputs can run under a separate GitHub App identity for each workflow (the `github-token` option). | Documented as an option. App token creation inside the safe-output job is not yet confirmed. | D-32 | T6, T13 | Shared workflow identity, with persona labels and audit as compensating controls. |
| A-15 | The `dispatch-workflow` safe output hands a named PR from the Engineer to the Reviewer workflow. | Documented as a type; its inputs are not confirmed. | D-25 | T6, T14 | The coordinator starts the Reviewer instead. |
| A-16 | Hermes can start a gh-aw workflow (`workflow_dispatch`) with a token limited to that action, through the GitHub MCP actions toolset or the `gh` command-line tool. | Unverified | D-23, D-25 | T6, T15 | A thin documented step using the `gh` command-line tool inside the Chief of staff's container. |
| A-17 | CI runs on PRs created by agents when the documented CI-trigger token is configured. | Reported | D-31 | T14 | Use a dedicated App token for PR creation. |
| A-18 | `fallback-models` works for the Pi and Codex engines. | Documented for Copilot. Fallback is off by default for custom base URLs. | D-28 | T6 | Manual fallback through configuration. |
| A-19 | `add-labels` and `remove-labels` allow lists restrict each persona to its own transitions. | Documented | D-24, D-25 | T14 | — |
| A-20 | `submit-pull-request-review` can be limited to comment and request-changes, excluding approve. | Documented (`allowed-events`) | D-20 | T14 | Reviewer posts a comment and a status only. |
| A-21 | gh-aw offers memory between runs for personas that need history. | Unverified | D-23 | T6 | History comes from GitHub and Kanban comments. |
| A-22 | gh-aw can export traces (OpenTelemetry) or structured run logs. | Unverified | D-09 | T6 | Correlation IDs plus Actions logs. |
| A-23 | A gh-aw self-hosted runner works inside Podman on macOS. gh-aw requires Linux with Docker and Compose. | Unverified | D-37, D-39 | T8, T16 | The local-model tier serves Hermes bots only, and coding stays on hosted runners. |
| A-24 | GitHub-hosted jobs stop after 6 hours. | Unverified (general knowledge) | D-29 | T7 | Adjust the stage size. |

## GitHub platform

| ID | Claim | Evidence | Decisions | Verify | If false |
|---|---|---|---|---|---|
| A-25 | Rulesets, required reviews and CODEOWNERS enforcement are available for the chosen account and repository visibility. | Unverified: depends on the plan. | D-31 | T7 | Change plan or account type (personal versus the `Deftfolk` organisation), or use public repositories. |
| A-26 | Environments with required reviewers are available on private repositories. | Unverified: depends on the plan. | D-30 | T7 | Gate deployment with a protected branch or tag instead. |
| A-27 | Secret scanning, CodeQL and Dependabot are available for the chosen repositories. | Unverified: depends on the plan. | D-06 | T7 | Fall back to Dependabot plus the Reviewer's checks. |
| A-28 | App identities that are not admins cannot merge when the ruleset requires the owner's review and CODEOWNERS. | Reported: alt-infra uses this pattern. | D-31 | T13 | Tighten the ruleset and remove bypass actors. |

## Podman and the Mac mini

| ID | Claim | Evidence | Decisions | Verify | If false |
|---|---|---|---|---|---|
| A-29 | The Podman machine and its containers start automatically after a reboot or power loss. | Unverified | D-35, D-36 | T8, T10 | A launchd agent, as in alt-infra. |
| A-30 | The official Mattermost image (amd64 only) runs acceptably under emulation on Apple Silicon. | Reported: alt-infra runs it. | D-38 | T12 | A multi-architecture build. |
| A-31 | Containers can use the Mac's GPU through Podman's libkrun provider with RamaLama. | Unverified | D-39 | T16 | Native Ollama through `brew services`, an accepted exception to "all Podman". |
| A-32 | Hermes needs at least 64K context. Reliable tool use needs roughly a 27 to 35B mixture-of-experts model and 32 GB or more of memory. | Documented (context minimum) and reported (model size). | D-39 | T16 | Remote models only for the crew. |

## Models and terms

| ID | Claim | Evidence | Decisions | Verify | If false |
|---|---|---|---|---|---|
| A-37 | The owner's OpenAI-compatible endpoint is reachable from GitHub-hosted runners over HTTPS with an API key, and its host can be added to gh-aw's network allow list. | Unverified | D-37, D-48 | T9, T14 | Coding and review run on a self-hosted runner that can reach the endpoint (A-23), or the endpoint is exposed securely. |
| A-38 | The Codex engine works with the endpoint. Codex may require the Responses API rather than Chat Completions; OpenClaw Enterprise's code assumes this. | Unverified | D-48 | T6, T14 | Use another engine for the Reviewer, or a proxy that translates Chat Completions to the Responses API. |
| A-39 | The Pi engine inside gh-aw accepts a custom OpenAI-compatible base URL and model. | Unverified. Pi alone supports custom providers (`models.json`); gh-aw support is not confirmed. | D-48 | T6, T14 | The Engineer and Release & Growth use Codex. |
| A-42 | The pinned Hermes image contains the `gh` command-line tool that PR completion contracts call (A-05). | Unverified | D-65 | T11 | A minimal derived image that adds `gh`: a configuration file, not custom code. |
| A-43 | Tailscale's free Personal plan covers this use. It is described as non-commercial; if Deftfolk supports a business, a paid plan may be required. | Unverified (owner-provided summary) | D-88 | Before S1 | Choose a paid Tailscale plan, or self-hosted Headscale. |
| A-41 | gh-aw threat detection can run on an engine other than Copilot, using the owner's endpoint. | Unverified | D-57 | T6 follow-up, T14 | Use a Copilot credential for detection only, or accept the gap explicitly. |
| A-40 | Hermes's custom provider (`provider: custom`, `base_url`, `key_env`, `context_length`) works with the endpoint, with reliable tool calling and at least 64K context. | Documented (configuration); tool calling and context depend on the model. | D-48, D-16 | T11 | Choose a model on the endpoint that meets the 64K context and tool-calling requirements. |
| A-33 | A Copilot subscription can power gh-aw through a fine-grained personal token in personal repositories. Organisation billing requires an organisation repository. | Documented | D-19 | T9 | API keys |
| A-34 | Claude and ChatGPT consumer subscriptions cannot power gh-aw. Claude subscriptions may not be used through third-party harnesses. | Documented and reported | D-19, D-20 | T9 | — |
| A-35 | Each model provider in use offers settings that limit data retention. | Unverified | D-09 | T9 | Restrict which repositories and data each persona may send. |
