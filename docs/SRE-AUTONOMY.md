# Autonomy: Deftfolk's SRE actions on the shared ladder

Status: **built and tested offline on branch `feat/sre-remediation`; not deployed.** Proposed in D-144 ([decisions.md](decisions.md)).

The levels, guards and roles are defined once, for every stack, in [SRE-CONTRACT.md](SRE-CONTRACT.md), which Deftfolk
carries unchanged. This file maps Deftfolk's actions onto them. The machine-readable copy is the action catalog
`deploy/sre/actions.json`, checked against the code ceilings in `deploy/sre/bridge/sre_actions.py`; `make check` keeps the
two in step (`tests/test_sre_contract.py`).

## Who does what

| Role | Component | Holds |
|---|---|---|
| Investigates and proposes | HolmesGPT (pod `deftfolk-sre` or its OpenShell sandbox) through the bridge's `propose_*` frontend tools (pause mode) | read-only toolsets; no write credential, no Podman socket, no signing key |
| Checks a proposal and queues it | the bridge (`deploy/sre/bridge/sre_bridge.py`) | the `sre` bot token (posts investigations); never the actuator's key or bot |
| Acts | the actuator (`deploy/sre/actuator/sre_actuator.py`, launchd `dev.deftfolk.sre-actuator`, every 60 s) | its own signing key and its own `sre-actuator` bot (plain bot, #ops only) in `secrets/sre-actuator.env`; no crew App key, not the Chief of staff's bot, no GitHub credential at all |
| Decides | the owner, with ✅ or ❌ on the signed card in #ops | the owner's Mattermost account (checked by account ID) |
| Changes deploy state | `deploy/ansible/sre.yml` and the `deploy/ansible/actions/` playbooks, `--check` first | nothing of its own |

The actuator runs on the Mac, not in pod `deftfolk-sre`: every action needs Podman, launchctl or the pinned Ansible, and no
Deftfolk container mounts the Podman socket (D-134). The SRE observer already runs this way.

## Critical decisions here (APPROVE or NEVER-AUTO, always)

The crew's own path (Hermes and its sandbox, the worker, Temporal, Mattermost, the whole pod), anything the crew is in
the middle of (running workflows, cards in progress, gh-aw runs), the crew pack and its scheduled jobs, every piece of
data (Postgres, Mattermost data, the Temporal volume, Hermes' kanban.db and state.db, backups), secrets and App keys,
GitHub authority (merges, approvals, labels, branch protection, App permissions), the stop switch, upgrades and pins,
spend caps, egress and OpenShell policy, persona permissions, the eval-gated SRE agent itself, and any change of an
action's level.

## Actions and their levels

Everything starts at APPROVE. "Candidate" marks the targets that may later graduate to AUTO-NOTIFY; none has.

| Action | Level | Notes |
|---|---|---|
| re-investigate, re-run a probe | AUTO-READ | read-only; the bridge's existing cool-down and daily cap |
| `restart_container` searxng | APPROVE | candidate for AUTO-NOTIFY (stateless); from SearxngDown or ContainerRestarting on deftfolk-searxng; the card lists crew work in flight (the Researcher uses it) |
| `restart_container` temporal-ui | APPROVE | candidate for AUTO-NOTIFY (read-only office view, D-140; exists once that release is pinned); from ContainerRestarting on deftfolk-temporal-ui |
| `restart_pod` deftfolk-sre | APPROVE | candidate for AUTO-NOTIFY (the SRE agent, not the crew); from SreBridgeStalled |
| `restart_observer` sre-observer | APPROVE | candidate for AUTO-NOTIFY (stateless); owner request only (without the observer HolmesGPT cannot investigate) |
| `restart_container` hermes | APPROVE | the crew gateway; its OpenShell sandbox when Hermes runs there (never its stopped container); work-in-flight check |
| `restart_container` worker | APPROVE | the Temporal worker; workflows resume from history; work-in-flight check |
| `restart_container` temporal | APPROVE | the Temporal server; work-in-flight check |
| `restart_container` mattermost | APPROVE | the container only, never its data or Postgres; work-in-flight check |
| `restart_pod` deftfolk | APPROVE | the whole crew pod; Hermes' container is stopped again when it runs in its sandbox; work-in-flight check |
| `configure` crew | APPROVE | `deftfolk configure` from the pinned release; restarts the Hermes gateway; owner request only |
| `pause_cron` PROFILE/JOB | APPROVE | a recurring job of the pinned crew pack; undo = `resume_cron`; owner request only |
| `resume_cron` PROFILE/JOB | APPROVE | undo = `pause_cron`; owner request only |
| `cancel_workflow` WORKFLOW-ID | APPROVE | delivery-, request-, draft- or supervise- only, never the office loop; cannot be undone; owner request only |
| `rerun_ghaw` OWNER/REPO#RUN | APPROVE | listed, never executable: the actuator holds no GitHub credential. The owner runs `gh run rerun RUN --failed --repo OWNER/REPO` |
| `converge_sre` sre | APPROVE | `sre.yml` from the pinned release, `--check` first; no version change; the eval gate still applies; never reloads the actuator itself |
| anything that touches Postgres data, Mattermost data, the Temporal data volume or Hermes state (kanban.db, state.db) | NEVER-AUTO | no card, no automatic path |
| deleting any volume | NEVER-AUTO | |
| restoring a backup | NEVER-AUTO | `deftfolk restore` is the owner's |
| terminating or resetting a Temporal workflow (cancel is APPROVE; terminate and reset are not actions) | NEVER-AUTO | |
| the stop switch, in either direction (deftfolk stop / deftfolk resume) | NEVER-AUTO | while it is on, the actuator refuses everything and only posts |
| crew secrets, GitHub App keys and tokens | NEVER-AUTO | |
| GitHub merges, approvals, approval labels, branch protection and App permissions | NEVER-AUTO | the owner's authority on GitHub (D-13) |
| deftfolk upgrade, or any pin or version change | NEVER-AUTO | D-119 |
| spend caps | NEVER-AUTO | D-128 |
| egress and OpenShell policy | NEVER-AUTO | |
| persona permissions | NEVER-AUTO | |
| changing any action's level | NEVER-AUTO | a reviewed release edits `deploy/sre/actions.json` and the code ceiling `ACTION_LEVELS` |

## The guards, in code (config can only narrow them)

| Guard | Where | Ceiling |
|---|---|---|
| Signed, single-use, expiring card | `sre_actions.new_proposal`, `Actuator.decision` | HMAC-SHA256 over the record; 30-minute expiry; the ledger records `started` before acting and refuses a replayed id |
| Approval verified with Mattermost | `Actuator.decision` | the post is the actuator bot's own, top level in #ops, never edited or deleted, inside its window; ✅ by the owner's account ID after the post and before expiry; ❌ wins |
| Trigger | `Actuator.confirm` | a proposal from HolmesGPT needs a grounded investigation and the named alert firing in Alertmanager (by fingerprint) for ≥ 5 min, with the labels the catalog requires for that target. Free model text never triggers anything |
| Rate limits | `Actuator.rate_limited` | ≤ 1 per action and target per 6 h, ≤ 3 a day, counted from `audit.jsonl` (`SRE_ACTUATOR_MAX_PER_DAY`, `SRE_ACTUATOR_TARGET_HOURS` can only make them stricter) |
| Loop breaker | `Actuator.loop_check` | the same alert again within 1 h of an execution: no more cards for that action and target until `deftfolk sre actions reset ACTION TARGET`; posted to #ops and alerted (SreActionLoopBreaker) |
| Switches | `Actuator.switch_on` | the owner's stop switch, the SRE kill switch, the actuator's own kill switch (`deftfolk sre actions disable`): refuse everything except posting |
| Crew work in flight | `Actuator.crew_work` | running Temporal workflows, Hermes cards in progress, gh-aw runs in progress (read without a credential); listed on the card and again in the outcome; "could not check" is said, never "nothing" |
| Preconditions and rollback | `deploy/ansible/actions/*.yml` | read-only checks run in `--check`; each change block verifies and rolls back in `rescue` |
| Postcondition | `Actuator.postconditions` | the triggering alert resolves within 10 min, else `postcondition-failed`, posted and alerted; never retried |
| Mode | `SRE_ACTUATOR_MODE` | `dry-run` (default: an approved card runs the playbook with `--check` only) or `execute` |

## Evidence and graduation

Evidence comes from `~/.deftfolk/sre/actuator/audit.jsonl` (every proposal, refusal, approval, execution, rollback and
postcondition, with the signed card id and the owner's account ID) and the metric
`deftfolk_sre_action_outcomes_total{action,level,outcome}` (exported by the observer from the actuator's `metrics.json`).

A target graduates from APPROVE to AUTO-NOTIFY only by the contract's rule (§3.7): ≥ 10 approved executions, 0 failed,
0 rolled back, 0 postcondition failures in 30 days for that action and target, then the owner's own change in a reviewed
release: the target's `level` in `deploy/sre/actions.json` and `ACTION_LEVELS` in `deploy/sre/bridge/sre_actions.py`,
together with the AUTO-NOTIFY guards the contract requires (the grounded veto, the 30-minute ❌ undo window, the
deploy-in-progress precondition). No code path changes a level; `make check` fails while any action is not APPROVE.

Evidence today: none. Nothing has been deployed or executed.

## Day 0, 1 and 2

- **Install.** `deftfolk sre mattermost-setup` (creates the `sre-actuator` bot in #ops and stores its token, the #ops
  channel ID and your account ID in `secrets/sre-actuator.env`), then `deftfolk sre eval` (the `propose_*` tools are model
  input, so the eval gate covers the catalog) and `deftfolk sre up` (generates the actuator's signing key once and loads
  its launchd job). It starts in `dry-run`.
- **Use.** Cards appear in #ops. React ✅ or ❌ within 30 minutes. The outcome follows in the card's thread. Ask for a
  card yourself: `deftfolk sre propose restart_container searxng --reason "search is down"`. See everything:
  `deftfolk sre actions`.
- **Turn on execution.** `SRE_ACTUATOR_MODE=execute` in `~/.deftfolk/config.env` once the dry-run cards look right.
  Narrow further with `SRE_ACTUATOR_ACTIONS=restart_container,restart_pod` (a comma list; empty means the catalog).
- **Stop.** `deftfolk sre actions disable` (or the stop switch, or `deftfolk sre disable`); `deftfolk sre uninstall`
  removes the job and keeps its ledger, audit log and secrets.
- **Rotate.** Delete `SRE_ACTUATOR_MM_TOKEN` from `secrets/sre-actuator.env` and run `deftfolk sre mattermost-setup`;
  delete `SRE_ACTUATOR_HMAC_KEY` and run `deftfolk sre up` (open cards then fail their signature check and are refused).
