# The SRE agent (on sre-core)

Status: **proposed in D-159** ([decisions.md](decisions.md)); running on the owner's Mac from the pinned release. Journey: Deftfolk/skills `journeys/incident.md` (alert, investigation, proposal, owner approval, action, outcome).

Deftfolk's SRE agent is [sre-core](https://github.com/Deftfolk/sre-core), the product-agnostic SRE core of the Deftfolk ecosystem. Deftfolk carries only its **pack**; it does not reimplement the agent. sre-core holds HolmesGPT in an OpenShell sandbox, the chat bridge, the host observer, the actuator and its guards, the Temporal flow, the Ansible collection that installs all of it, the eval gate and the shared contract (`CONTRACT.md`). The rules are sre-core's and are never weakened here: the agent investigates read-only and proposes; only the actuator acts, once, after the owner's reaction on its signed card in `#ops`; a deny wins.

## What Deftfolk supplies

| Where | What |
|---|---|
| `deploy/sre-pack/pack.json` | Deftfolk's facts: pod `deftfolk-sre`, labels `dev.deftfolk.*`, state root `~/.deftfolk-sre`, Mattermost team `deftfolk` and channel `#ops`, bots `sre` and `sre-actuator`, ports 19700 to 19708, budgets, people |
| `deploy/sre-pack/catalog.json` | the actions the owner may approve (restart one container of pod `deftfolk`, restart the pod; APPROVE only) |
| `deploy/sre-pack/plugins.py`, `toolsets/`, `skills/`, `rules/`, `evals/cases/` | Deftfolk's read-only state route, its runbooks, alert rules and frozen incidents (the generic ones are sre-core's) |
| `deploy/sre-pack/sre-core.json` | **the pin**: the attested image digest, its commit, and the collection tarball's sha256 |
| `deploy/bin/deftfolk_sre.py` | `deftfolk sre`, a thin wrapper over sre-core |

`tests/test_sre_pack.py` checks the pin's shape, that every catalog action is APPROVE, and that no secret or model name is in the pack (with `SRE_CORE_DIR` set, also sre-core's conformance check). `tests/test_sre_wrapper.py` checks the wrapper.

## Commands

| Command | What it does |
|---|---|
| `deftfolk sre plan` | verifies the pin's provenance, then sre-core's `install.yml --check --diff` (changes nothing) |
| `deftfolk sre up [--skip-eval]` | `gh attestation verify oci://<image> --repo Deftfolk/sre-core --deny-self-hosted-runners --source-ref refs/heads/main` (refuses on failure), extracts `/opt/sre-core` from the image into `~/.deftfolk-sre/core` (the previous kept as `core.prev`), refuses unless `dist/<collection>` has the pinned sha256, then runs sre-core's `install.yml` with the pack. `--skip-eval` is the owner's emergency override of the eval gate; sre-core records it |
| `deftfolk sre down` / `test` | sre-core's `down.yml` (pod and host jobs stop; data and secrets kept) / `test.yml` (read-only health) |
| `deftfolk sre uninstall` | `down`, then lists what remains: sre-core has no uninstall yet, so removing pods, volumes, launchd jobs and state is manual |
| `deftfolk sre eval` | sre-core's eval of the pack against the pinned image (spends model calls), result in `~/.deftfolk-sre/sre/eval/last.json` |
| `deftfolk sre status` | pod, HolmesGPT sandbox, observer and flow worker jobs, firing alerts, kill switch, last eval |
| `deftfolk sre ask "Q"` | asks HolmesGPT through the gateway (`https://sre--holmesgpt--api.openshell.localhost:19706`, the gateway's CA, connected on 127.0.0.1); investigate-only |
| `deftfolk sre disable` / `enable` | the kill switch `~/.deftfolk-sre/sre/config/disabled`: alerts are still posted, nothing is investigated |
| `deftfolk sre mattermost-setup` | sre-core's chat setup (`sre_core.chatops`) as the Mattermost owner: `#ops`, both bots, the critical webhook, `/sre`; tokens and IDs written to `~/.deftfolk-sre/secrets` |
| `deftfolk sre actions [status]` | the tail of the actuator's audit log (plain fields only) |

Not supported by sre-core yet: owner-triggered proposals (`propose`) and the loop-breaker reset (`actions reset`), tracked in [sre-core#59](https://github.com/Deftfolk/sre-core/issues/59). The commands refuse with that message. The playbooks run with Deftfolk's pinned Ansible (`deploy/ansible/requirements.txt`, D-138). `SRE_ACTUATOR_MODE` in `config.env` chooses `execute` (the default, as installed) or `dry-run`.

## Where state lives

All of it is under the pack's state root, `~/.deftfolk-sre`, never in `~/.deftfolk`: `secrets/` (0600, generated once or written by chat setup, never printed or committed), `core/` (the extracted, verified release) and `core.prev/`, and `sre/` (`config/` rendered config and the kill switch, `actuator/` ledger and `audit.jsonl`, `eval/`, `openshell/` the sandbox gateway's CLI and TLS, logs). The data volume is `deftfolk-sre-data`; the sandbox runs in sre-core's own gateway pod `deftfolk-sre-openshell`, not in Deftfolk's OpenShell ([OPENSHELL.md](OPENSHELL.md)).

## Change and upgrade

- **A new sre-core release:** verify it, update `sre-core.json` (image, commit, collection and its sha256) in a pull request, `make check`, then `deftfolk sre eval` and `deftfolk sre up`. A change to what the model reads (pack skills, toolsets, cases, or the core's) moves the eval gate checksum, so `up` refuses until the eval passes again.
- **Rollback:** pin the previous release; `up` extracts it again (the previous core also stays in `core.prev`).
- **`deftfolk upgrade`** re-runs `deftfolk sre up` after a crew upgrade when the agent is installed (`~/.deftfolk-sre/sre/config` exists). An SRE failure never rolls the crew back.
