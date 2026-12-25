# Threat model, data policy and runbooks

Status: v1 (T20, issue #13). Built on the controls proven in Phase 2 ([spike-report.md](spike-report.md)). Tests referenced as `NT-xx` are in [acceptance.md](acceptance.md).

## Assets

| Asset | Why it matters |
|---|---|
| The owner's repositories and their `main` branches | The product itself |
| The owner's authority: approve, merge, publish, deploy | The one thing agents must never hold |
| Credentials: App private keys, model key, read-only token, Mattermost tokens | Each grants a slice of access |
| Private code and plans sent to the model endpoint | Confidentiality |
| The Kanban board and Hermes memory | Coordination state; could be poisoned |
| The Mac mini | Runs the control plane and holds credentials |

## Trust boundaries

1. **Owner** (trusted) ↔ everything else.
2. **Hermes gateway** (Mac mini): the coordinator and PM. Holds App keys for issue and dispatch access, never code-write access.
2a. **Temporal process layer** (same pod, D-124): the dev server and the worker. The worker holds only the Chief of staff App's key and ids, as single read-only files, and of the Hermes data volume only the board (read-write) and the profiles (read-only) (D-150); the server holds workflow state that can be rebuilt from GitHub and the board (T13).
3. **gh-aw runs** (GitHub runners): agents run read-only in a sandbox with an egress allow list; writes go through separate safe-output jobs.
4. **GitHub**: enforces authority (branch protection, CODEOWNERS, App permissions).
5. **Model endpoint** (third party): receives prompts and code.
6. **Untrusted input**: issue and PR text, comments, anything written by people other than the owner.

## Threats and controls

| # | Threat | Controls | Verified by |
|---|---|---|---|
| T1 | Prompt injection makes an agent merge, publish or leak | No identity can merge (branch protection push restriction); writes only through allow-listed safe outputs; threat detection on every gh-aw run; untrusted-input rules in every persona | NT-02 to NT-06, NT-17, NT-18, NT-20 |
| T2 | An agent widens its own permissions | Workflows, personas, skills and `.github/` need owner review (CODEOWNERS); persona and skill files are read-only to the gateway; conformance tests block widening | NT-08, NT-13, NT-20 |
| T3 | Someone else approves work | Approval is the owner's `agent:ready` label; the coordinator checks it; branch protection is the backstop | NT-01, NT-16, NT-17 |
| T4 | Gateway compromise (Hermes advisories exist) | Gateway holds no code-write credential; only the coordinator holds Kanban tools; tool allow lists; pinned image; no published ports; Tailscale owner-only ACL | NT-09, review of App permissions |
| T5 | App key theft from the Mac | Keys mounted read-only, each container only the keys it uses: Hermes the Chief of staff and PM keys, the worker the Chief of staff key as one file (D-135, D-150); App installations limited to selected repositories; App permissions minimal; rotation runbook | NT-14; `tests/test_process.py` `Platform.test_worker_sees_only_the_chief_of_staff_key` |
| T6 | Secret leakage in logs, PRs or memory | Secrets only in gitignored files, Podman mounts and GitHub secrets; gh-aw redacts logs; personas forbid writing secrets; backups encrypted | NT-05, NT-19 (no token in errors), log review |
| T7 | Poisoned memory or board | Board is not an authority boundary; memory writes limited; periodic memory review; board rebuildable from GitHub | Weekly review; NT-19 (an unreadable board or GitHub is reported, never read as "nothing to do") |
| T8 | Runaway cost or process loops | Timeouts, concurrency limits, per-persona caps, process budget, scheduled re-checks instead of busy loops | NT-15, AT-14 |
| T9 | Supply-chain compromise (images, gh-aw, actions, skills) | Pinned digests and versions; checksum-verified binaries; no marketplace skills; updates as reviewed PRs with evaluations and a sandbox canary | Release gate |
| T10 | Data sent to the model endpoint | Data policy below; connect only repositories the owner accepts sending | Policy review |
| T11 | Loss of the Mac | Nightly encrypted offsite backups; restore drill; GitHub holds all work state | AT-16 |
| T12 | Exposure of Mattermost or the dashboard | Never published to the internet; Tailscale `serve` with owner-only ACL; no `funnel` | AT-01 |
| T13 | Misuse of the process layer (Temporal, D-124): terminating the office, resetting histories, or starting a workflow whose post appears as the Chief of staff | Temporal holds no authority: every dispatch re-reads the owner's approval on GitHub, and nothing in it can merge or approve. The server's gRPC (7233), HTTP (7243) and internal service ports listen on the pod's loopback only. It runs on PostgreSQL under its own role, `temporal` (D-165). That role is not a superuser, owns only the `temporal` and `temporal_visibility` databases, and cannot connect to Mattermost's: `CONNECT` is revoked from `PUBLIC`. Its password is generated once into `secrets/temporal-db.env` (mode 600) and reaches the pod only through the `deftfolk-temporal-db` Secret, never the worker, an argument or a log. The office view is a separate, pinned Temporal UI container with every write action off (`TEMPORAL_DISABLE_WRITE_ACTIONS` and the per-action switches); its server answers terminate, cancel, signal, reset, update, batch and start with 405, not just hidden buttons; it has no login, so it is published on the host's loopback only (D-140, F-7). Owner posts carry a dedupe key, so a retry never posts twice (D-140, F-3). **Residual:** any process inside the pod (Hermes and its agents share the pod network) can reach the gRPC API with no authentication and do everything the UI refuses. Mattermost's database owner (`mmuser`, a superuser) can read Temporal's databases, and one PostgreSQL is one failure domain for chat and workflows (D-165). On Kubernetes or OpenShift, Temporal must run in its own pod behind a NetworkPolicy that admits only the worker, with mTLS and an authorizer, and the UI behind the cluster's sign-in. | `tests/test_process.py` `Platform.test_the_office_view_is_read_only`; `tests/test_temporal_store.py` (loopback ports, Secret wiring); the 405 answers were probed on the pinned images (offline, throwaway pod) |

## Data policy

| Data | May go to the model endpoint | Notes |
|---|---|---|
| Code and docs of connected repositories | Yes | Only repositories the owner connects |
| Issue and PR text | Yes, labelled untrusted | |
| Secrets, keys, tokens, `.env` files | **Never** | gh-aw blocks reads of secret files; personas forbid it |
| Personal data of users (emails, names in feedback) | Minimise | Summarise rather than copy where possible |
| Owner's private notes in Hermes memory | Only to the owner's profiles | Not shared across products |

The endpoint's retention policy must be known before production (D-71). The current endpoint is a test sandbox.

## Runbooks (outline)

| Runbook | Covers |
|---|---|
| Install | Bring-up, human checkpoints, Tailscale, App creation, first health check |
| Connect a repository | Readiness check, protection, workflows, secrets, refusal rules |
| Stop and resume | Stop switch; what stops, what drains; how to resume |
| Rotate credentials | Model key, App private keys, read-only token, Mattermost tokens; order and verification |
| Revoke one persona | Suspend its App, remove its token and Mattermost bot, block its cards |
| Upgrade | Hermes, gh-aw, engines, images: pin, evaluate, canary on the sandbox, roll out, roll back |
| Recover | Restore from backup with messaging off, verify, switch over |
| Power loss on the Mac mini | Unlock FileVault, confirm services, reconcile the board with GitHub |

## Audit, 2026-12-23: accepted residual risks

The first adversarial audit (D-108) fixed what it found, except for these, which are accepted for v1:

- **The Chief of staff's `actions_run_trigger` tool can also rerun or cancel runs and delete run logs.** The tool allow-list works per tool, not per method. Reruns of an Engineer run pass through its approval gate again, and cancelling only delays work. Deleted logs lose evidence, but run names and records remain. Revisit if the MCP server can restrict methods.
- **The Engineer job can reach the model endpoint with the model key in its environment.** A hijacked run could exfiltrate the key through the allowed endpoint host. The key is a separate, rotatable endpoint key (#24).
- **The owner's Mattermost password is passed to `mmctl` on the command line during `mattermost-setup`** and is briefly visible to local processes. This is a single-user machine.
- **Memory is still available in chat sessions.** Only scheduled jobs lose it (A4). The periodic memory review in T7 is a manual task.

## S8 hardening, offline (D-122)

The injection, authority and chaos suites (NT-17 to NT-20) run in `make check`. These residual risks remain:

- **Model-written posts can still echo a mention or a link** taken from a quoted title. Only the script-only feed neutralises them. Restricting channel-wide mentions for the bot accounts in Mattermost would close this; it is a live setting and has not been verified.
- ~~**Comments are not covered by the approval check.**~~ Fixed by the second audit (D-118): the builders work from the approved text in a file, the PM is trusted nowhere, and the Engineer refuses an issue that anyone but the owner or the builder Apps commented on after the approval.
- **The Chief of staff or the PM commenting on an approved issue now blocks the Engineer** until the owner removes and re-adds `agent:ready`. This is deliberate: a crew App that reads outsiders must not be able to add text after the approval.
- **An edit made in the same second as the approval label** is not treated as later, in both the facts script and the Engineer gate.
- **The Engineer chooses the `Closes #N` line in its pull request.** An injected issue could make it name another issue, which would then complete that issue's card on merge. The owner still reviews and merges.

## Spend caps, offline (D-128)

Caps per persona are enforced by the Temporal worker's dispatch check (`check_budget`), by `deftfolk spend` disabling an over-cap worker's workflow on GitHub, by the Hermes pre-run gate, and per run by gh-aw's `max-ai-credits`. The prices, caps and usage ledger are read-only mounts in the Hermes and worker containers. These residual risks remain:

- **The endpoint key is shared by every persona,** so the provider enforces no cap per persona. Spend between two meter reads (15 minutes for the workers), a gh-aw run already in flight (bounded by its per-run cap), owner conversations in Mattermost, and Researcher or Marketing card work (Hermes runs the cards; the Temporal worker gates only their drafts) can pass a cap. Separate keys per persona with endpoint-side limits would close this.
- **The per-run cap counts only priced models.** AWF leaves unpriced usage out of its total, so a model missing from `prices_usd_per_mtok` is not bounded per run; the meter then reports that persona as unavailable and holds it.
- **A held persona whose spend is unavailable stays held,** including after a GitHub outage that outlasts the ledger's two-hour freshness: the brief and the spend job say why.

## Credential isolation, B0 live scenario tests (D-150)

The live tests of 2026-12-24 found the worker could read every App key and the whole Hermes data volume. Fixed: the worker mounts the Chief of staff's key and ids as single read-only files, the board folder read-write and the profiles folder read-only; Marketing and the Researcher have a home channel. These residual risks remain, observed on the live stack or read from the pinned Hermes image:

- **The worker reads every profile's `state.db`.** The spend meter reads each Hermes persona's `state.db` before a dispatch (D-128), and a single-file mount of a live SQLite database misses its journal. Since D-160 it reads only the Chief of staff's `.env` (its own settings, the same Secret file Hermes reads); the other profiles' `.env` files are Secret mounts in the Hermes container only, and the copies an older `configure` left in the volume are moved by `deftfolk up` to a root-owned `0700` folder at the volume root, outside the profiles mount. The worker is Deftfolk's own pinned code, with no model and no untrusted input in its process; it cannot write any of these files. A usage ledger written on the Hermes side, like the gh-aw ledger, would let it drop the profiles mount.
- **One Hermes gateway serves every profile, so the low-trust Researcher and Marketing run in the process that holds the PM and Chief of staff keys** (`/run/deftfolk`) and every profile's `.env`. Neither profile holds terminal, file, code-execution or browser tools (D-116, enforced by `tests/test_crew.py`), so a model cannot read them through a tool; a gateway compromise (T4) or a tool bug that reads files would. Narrowing this needs the low-trust profiles in a second Hermes container without the keys mount, with the board shared; that is not done.
- **Resolved (D-160): profile `config.yaml` and `.env` were writable by the runtime user.** `configure` now renders both on the Mac and the pod mounts each as a single read-only file, the settings from the ConfigMap `deftfolk-profiles` and the `.env` from the Secret `deftfolk-profile-env`. The kernel refuses a write whatever the ownership: `hermes config set` fails with `EROFS`, and the start hook's re-own of `profiles/` fails on these files and carries on (verified in a throwaway pod from the pinned image). What remains: the Secret files are mode `0444` inside the Hermes container, because Podman ignores `fsGroup` and mounts them root-owned; every process there already runs as uid 10000, which owned the old `0600` files, so nothing new can read them. Podman keeps the Secret's content in a named volume on the Podman machine's disk, as it does the other Secrets in the pod YAML. In Kubernetes, use `fsGroup: 10000` and `0440`.
- **The Hermes dashboard answers some read-only routes without sign-in.** Hermes hard-codes a public list (`hermes_cli/dashboard_auth/public_paths.py`): `/api/status` (version, gateway state, and each profile's platform connection state), `/api/health`, the config defaults and schema, model metadata and the dashboard themes and plugins. `/api/cron/fire` is also listed and checks its own signed token. Deftfolk cannot change the list without patching Hermes, so the dashboard is published on the host's loopback only (`hostIP: 127.0.0.1`, checked by `tests/test_process.py`) and never through `tailscale serve`; everything else answers 401 without the owner's sign-in (D-130).
