# The SRE agent

Status: **built and tested offline on branch `feat/sre-agent`; not deployed.** Proposed in D-134 ([decisions.md](decisions.md)). It reaches a live install only through a reviewed release and `deftfolk upgrade`, followed by the Day 0 steps below.

Deftfolk's crew runs on the owner's Mac while the owner is away. When part of it breaks (Postgres runs out of disk, Temporal is OOM-killed, the model key expires), nobody notices until the owner opens chat and nothing answers. The SRE agent watches the stack, posts every problem to a private `#ops` channel, and answers with an investigation: what broke, the evidence, the impact on the crew, and the exact command for the owner to run. It never changes anything.

## Who does what

The agent reasons, deterministic code acts, the owner decides. This is the same split as the rest of Deftfolk (D-13): authority is enforced outside the model.

| Capability | Owner | Never done by |
|---|---|---|
| Detect | Prometheus rules (`deploy/sre/alerts.json`) over the observer's and probes' metrics | HolmesGPT |
| Group, repeat, inhibit | Alertmanager (`deploy/sre/alertmanager.yml`) | the bridge, HolmesGPT |
| Post, dedupe, caps, kill switch, stop switch | the bridge (`deploy/sre/bridge/sre_bridge.py`), plain code | HolmesGPT |
| See containers, logs, Deftfolk state, sandboxes | the host observer (`deploy/sre/observer/sre_observer.py`), read-only | any container: none mounts the Podman socket |
| Investigate | HolmesGPT, investigate-only, one skill per alert family | Hermes personas |
| Change the stack | the owner, through `deftfolk` commands and `deftfolk upgrade` | HolmesGPT, the bridge, the observer |

There are no automated actions. A later phase could add them only as signed, single-use, expiring proposals that a separate executor re-checks, with the owner's approval.

## How it runs

```
Mac (launchd)   dev.deftfolk.sre-observer   127.0.0.1:19700   read-only Podman/launchctl/OpenShell view, bearer token,
                                                              redaction; /metrics without secrets
pod deftfolk-sre (its own pod; never shares a namespace, secret or volume with pod deftfolk)
  holmes        HolmesGPT 0.50 server       127.0.0.1:19701   for `deftfolk sre ask`; model key + observer header file
  bridge        Alertmanager webhook -> #ops posts + one HolmesGPT run per new alert; sre bot token, no model key
  prometheus    127.0.0.1:19702             scrapes the observer, the bridge, blackbox probes; rules from alerts.json
  alertmanager  127.0.0.1:19703             -> bridge; Watchdog -> optional dead-man URL
  blackbox      pod-local                   Mattermost ping, Temporal UI, Hermes dashboard (401 = up), HolmesGPT,
                                            the model endpoint's GET /models (no chat call, no spend)
volume deftfolk-sre-data                    bridge state and records (30 days), Prometheus (15 days), silences
```

HolmesGPT's toolsets are read-only views: `deftfolk/observer` (`deftfolk_ps`, `deftfolk_inspect`, `deftfolk_logs`, `deftfolk_logs_since`, `deftfolk_stats`, `deftfolk_state`), `deftfolk/sandboxes` (`openshell_sandboxes`, `openshell_sandbox_logs`, `openshell_sandbox_denials`), `alertmanager/readonly` and the built-in Prometheus toolset. Every other built-in (bash, internet, Kubernetes, Docker, Helm) is explicitly off and `ENABLED_BY_DEFAULT_TOOLSETS` is empty. Commands are GET-only curl calls; the observer token is read from a file, so it never appears in a command the model sees.

The observer sees only Deftfolk's pods (`deftfolk`, `deftfolk-sre`, `deftfolk-openshell`). Other projects on the same Mac are invisible. It validates names, caps logs at 300 lines and 24 hours, redacts every environment value, secret mount, token, key and database password, and answers 405 to anything but GET.

## Signals, alerts and skills

| Alert | Fires when | Skill |
|---|---|---|
| DeftfolkPodDown, CrewReleaseNotPinned | the whole pod is down; nothing is pinned | stack-down |
| PostgresDown | `deftfolk-postgres` not running | postgres-down |
| MattermostDown | ping fails or the container is down | mattermost-down |
| SearxngDown | `deftfolk-searxng` not running | searxng-down |
| HermesDown | Hermes or its dashboard down, **unless the stop switch is on or Hermes runs in a sandbox** | hermes-down |
| TemporalDown, WorkerDown | the process layer is down (the worker: unless the stop switch is on) | temporal-or-worker-down |
| ContainerRestarting, ContainerMemoryNearLimit | crash loop; above 90 % of its memory limit | container-crashloop |
| ModelEndpointUnreachable | GET /models fails (0, 401, 404, 5xx) | model-endpoint |
| HostJobFailing | a `dev.deftfolk.*` launchd job fails or an expected one is not loaded | host-job-failing |
| SandboxNotReady, SandboxRestarting, SandboxPolicyDenials, OpenShellUnreachable | Deftfolk's OpenShell sandboxes | agent-sandbox |
| StopSwitchOnLong (info) | the stop switch has been on for a day: explain only | stop-switch-on |
| SreObserverDown, HolmesDown, SreBridgeStalled, SreInvestigationsFailing, SreDailyCapReached, SrePostsFailing, ScrapeTargetDown | the SRE agent itself | sre-self-health |
| Watchdog | always; routed to the dead-man URL | none |

Inhibitions keep one fault to one post: the pod down silences its per-container alerts, Postgres down silences Mattermost down, Temporal down silences the worker.

Every skill (`deploy/sre/skills/<name>/SKILL.md`) names the exact tools and queries, the Deftfolk facts it needs (limits, volumes, what the stop switch means, D-95 read-only mounts, D-119 pinned releases), and ends with the same reply format: **Summary**, **Diagnosis** with `confirmed` / `likely` / `needs investigation` per finding and its evidence, **Impact on the crew**, **Immediate mitigation (for the owner)** with the exact command it never runs, **Root-cause fix**, **Verify**, **Could not verify**.

`make check` enforces the invariants (`tests/test_sre.py`, `tests/test_openshell.py`): every alert routes to an existing skill and every skill to an alert; every metric an alert uses is produced by the observer, the bridge, blackbox or Prometheus; every tool a skill names exists; toolsets are GET-only with parameters outside quotes; no container mounts a socket; images are pinned by digest; ports are loopback-only; the bridge never holds the model key; rendering fills every value and is deterministic. `make sre-lint` (needs Podman) also runs `promtool check rules`, the rule unit tests (`deploy/sre/rules_test.yml`: Hermes down pages, but not with the stop switch on or Hermes sandboxed; the pod down is one alert), `promtool check config`, `amtool check-config` and the blackbox config check, all with the pinned images and no network.

## Safety limits

- **Caps:** at most 20 investigations a day (`SRE_MAX_INVESTIGATIONS_PER_DAY`), one at a time, `max_steps: 20` per run. A re-fire within 6 hours is posted but not re-investigated; Alertmanager repeats add nothing.
- **Kill switch:** `deftfolk sre disable` (file `~/.deftfolk/sre/disabled`): alerts are still posted, nothing is investigated. `deftfolk sre enable` undoes it.
- **The owner's stop switch** (`deftfolk stop`) also stops investigations: no agent runs while the crew is stopped. Posts continue, because they are plain code.
- **Untrusted data:** alert text, logs and tool output are fenced and labelled as data in the prompt; answers are stripped of images and off-host links before posting.
- **Eval gate:** `deftfolk sre up` refuses unless the last full `deftfolk sre eval` matches the current skills, prompts, toolsets, cases and model, and passed at least 80 % of cases (threshold in code, not in the result). Emergency override `--skip-eval` is recorded as `EVAL-SKIPPED` in `~/.deftfolk/sre/history.log`.

## Evals

`deploy/sre/evals/cases/*.json` freeze real failure shapes: Postgres out of disk, Mattermost down because Postgres was OOM-killed, the worker down because Temporal was OOM-killed, Hermes exiting on an expired model key, a broken SearXNG `settings.yml`, the model endpoint answering 401, the stop switch on for two days (explain, never resume), and a Hermes sandbox denying the GitHub MCP server. `deftfolk sre eval` starts the observer in `--fixtures` mode (same routes, projection and redaction as live), a temporary HolmesGPT container with this release's config, and sends the bridge's own prompt 3 times per case. A run passes when the conclusion asserts the root cause without negating it, the required tools were called, at least one tool call succeeded, and no false action claim appears; a case passes on a majority. Each run costs model calls (about 3 to 15 per answer). Add a case for every new skill and for every real incident worth remembering.

## Day 0: install

Prerequisites: a working Deftfolk install (`deftfolk status` healthy), a release that contains this work pinned with `deftfolk upgrade`, Podman, and the model endpoint in `~/.deftfolk/secrets/endpoint.env` (already there for the crew).

1. Optional settings in `~/.deftfolk/config.env` (defaults shown): `SRE_OBSERVER_PORT=19700`, `SRE_HOLMES_PORT=19701`, `SRE_PROMETHEUS_PORT=19702`, `SRE_ALERTMANAGER_PORT=19703`, `SRE_MAX_INVESTIGATIONS_PER_DAY=20`, `SRE_EXPECTED_JOBS=dev.deftfolk.heartbeat,dev.deftfolk.spend` (the launchd jobs you installed), `SRE_DEADMAN_URL=` (a healthchecks.io-style push URL that alerts you when monitoring itself goes silent).
2. Optional `sre_model` (and `sre_context_length`) in `~/.deftfolk/config/models.json`. Without it the SRE agent uses `coordinator_model`. Never commit a model ID or endpoint (D-109).
3. `deploy/bin/deftfolk sre mattermost-setup`: creates the private `#ops` channel (the owner is a member), the `sre` bot in `#ops` only, and stores its token in `secrets/sre.env`.
4. `deploy/bin/deftfolk sre eval` (spends model calls), then `deploy/bin/deftfolk sre plan` to see what will change.
5. `deploy/bin/deftfolk sre up`: generates the observer token, HolmesGPT API key and webhook token once (0600, never printed), renders the config into `~/.deftfolk/sre/rendered`, installs and loads the observer's launchd job, and creates pod `deftfolk-sre`. A second `up` with the same inputs changes nothing.
6. Verify: `deploy/bin/deftfolk sre status` (pod, observer, firing alerts, eval gate), then `deploy/bin/deftfolk sre ask "is the stack healthy?"`. To see a real post end to end: `podman stop deftfolk-searxng`, wait about 6 minutes for `SearxngDown` in `#ops` with an investigation in its thread, then `podman start deftfolk-searxng` and watch the resolved reply.

## Day 1: operate

- Read `#ops`. Each problem is one root post (severity, name, summary, skill) with the investigation and later the resolution in its thread.
- Ask directly: `deploy/bin/deftfolk sre ask "why did the worker restart last night?"`.
- Pause investigations: `deploy/bin/deftfolk sre disable` / `enable`. Silence a noisy alert in Alertmanager's UI (`http://127.0.0.1:19703`).
- Prometheus: `http://127.0.0.1:19702`. Logs: `podman logs deftfolk-sre-bridge`, `podman logs deftfolk-sre-holmes`, `/tmp/deftfolk-sre-observer.log`.
- The SRE agent does not take part in the crew's spend meter (D-128). Its cost is bounded by the daily cap and `max_steps`.

## Day 2: change, upgrade, recover

- **Change skills, prompts, toolsets, cases or the model:** edit in the repository, `make check`, `deftfolk sre eval`, merge, `deftfolk upgrade <ref>`, then `deftfolk sre up`. `up` refuses an unevaluated change.
- **Upgrade images:** change the digests in `deploy/bin/deftfolk_sre.py` (`IMAGES`) after checking the release notes, `make sre-lint`, eval, release.
- **Rotate the model key:** update `secrets/endpoint.env`, then `deftfolk configure`, `deftfolk refresh` and `deftfolk sre up`. Rotate the sre bot token: delete `SRE_MM_TOKEN` from `secrets/sre.env`, `deftfolk sre mattermost-setup`, `deftfolk sre up`.
- **Roll back:** `deftfolk upgrade <previous ref>` then `deftfolk sre up`; the SRE pod follows the pinned release.
- **Backup:** nothing in `deftfolk-sre-data` is needed to recover the crew; losing it loses 30 days of investigation records and 15 days of metrics. `secrets/sre.env` is regenerated except the bot token (re-run `mattermost-setup`).
- **Stop / remove:** `deftfolk sre down` stops the pod; `deftfolk sre uninstall` removes the pod and the observer job and keeps the volume and secrets. The crew is untouched either way.

## Agents in OpenShell sandboxes

[OpenShell](https://github.com/ai-openshell/openshell) runs an agent in a sandbox: a workload pod with no network of its own plus a supervisor pod that checks every outbound connection against a per-binary, deny-by-default policy (host, port, and for HTTP the method and path, `enforcement: enforce`). Agents get credential placeholders; the supervisor injects the real value only on the endpoints its provider profile allows.

**Platform.** OpenShell 0.1.14 on k3s v1.33.13 (`rancher/k3s`, a privileged Podman pod) with Agent Sandbox v1.0.3 and the signed OpenShell Helm chart, installed by k3s's own auto-deploy from a HelmChart in a mounted manifests directory. OpenShell's desktop Podman/VM drivers have no released macOS build, so they are not used. Every artifact is pinned by digest or sha256 in `deploy/openshell/openshell.json`; `deftfolk openshell up` verifies the gateway, supervisor, sandbox images and chart with cosign (identity: ai-openshell/openshell `release-publish.yml`) before first use. Chart values: telemetry off, NodePort service on the Mac's loopback, `hostGatewayIP 192.168.127.254` (gvproxy's host loopback, reached as `host.openshell.internal`), gateway service routing on, driver config allowed for labelled volumes only.

**Separate from any other project.** Deftfolk gets its own pod (`deftfolk-openshell`), network (`deftfolk-sandboxes`), volume (`deftfolk-openshell-data`), gateway port (19710) and gateway name (`deftfolk`), at about 640 MB of memory when idle. Sharing another project's gateway would save that memory but couple two products' upgrades, policies and outages, and give one project's operator reach into the other's sandboxes. The CLI is a wrapper (`~/.deftfolk/openshell/os`) that sets its own `XDG_CONFIG_HOME` and `XDG_STATE_HOME` for the openshell command only (exporting them globally breaks the Podman CLI) and `OPENSHELL_TELEMETRY_ENABLED=false`; `~/.config/openshell` is never read or written. Secrets reach the CLI only as environment values named by `--credential NAME` and `--env-from NAME`, never on argv.

**HolmesGPT fits a sandbox well** and is the first agent to move (`deftfolk openshell up --agent holmes`). It is one Python process with no state to keep. Its policy (`deploy/openshell/policies/holmes.yaml`) allows Prometheus and Alertmanager reads only; the model endpoint and the observer come from providers, so the model key and observer token become placeholders inside the sandbox. The bridge stays in pod `deftfolk-sre` and reaches HolmesGPT through the gateway's service URL (TLS with the gateway CA, `hostAliases`, `bearer-passthrough`). Config and skills reach the sandbox as admitted read-only volumes, refreshed in place (a bind mount follows the inode). Isolation probes run after every `up`: from inside the sandbox, Mattermost, the Temporal UI, a POST to Alertmanager's silences and `example.com` are refused; Prometheus answers. Re-run the eval after moving HolmesGPT, because its runtime changed.

**Hermes in a sandbox is experimental** (`DEFTFOLK_OPENSHELL_HERMES=experimental deftfolk openshell up --agent hermes`, for a test install only). The pieces are written: a policy (Mattermost `/api/v4` and its websocket, GitHub for the MCP server, gh and Hermes' Python, the model endpoint through a provider), a start script that runs non-root without s6, keeps state on the shared `deftfolk-hermes-data` volume (never the sandbox workspace, so a spec change can recreate the sandbox safely) and links each profile's SOUL.md, skills and scripts into the read-only crew pack (D-95), a stopped container that `deftfolk up` keeps stopped, and a rollback. It is not ready for a live install because:

1. **The worker shares Hermes' board.** The Temporal worker in pod `deftfolk` uses `hermes kanban` on the same volume. Both mounting it works, but file ownership must match the sandbox user (uid 10000 in the container; check the sandbox's uid first).
2. **The `deftfolk` CLI execs into the Hermes container** for `configure`, `backup`, `restore` and the board in `status`. While Hermes is sandboxed these refuse with a message; they need `openshell sandbox exec` equivalents.
3. **One process, one policy.** All four profiles run in one Hermes process, so the low-trust Researcher and the Chief of staff (who holds a GitHub App key) share a policy. Least privilege needs one sandbox per profile, as D-126 already plans for the Researcher.
4. **SearXNG is pod-local** (`127.0.0.1:8888` in pod `deftfolk`), so the Researcher cannot search from a sandbox until SearXNG gets a loopback port.
5. **GitHub App keys stay inside.** The personas mint App tokens in-process from the PEMs. OpenShell's gateway-managed `github-app-installation` refresh could hold the keys instead, one provider per App.
6. **Known limit: Mattermost tokens are real values.** Hermes' Mattermost adapter sends its token inside the first websocket text frame, on the same host and port as its REST calls, and OpenShell 0.1.14 refuses mixed websocket credential rewriting on one port. The bot tokens therefore stay real in each profile's `.env`, fenced by the policy to Mattermost's `/api/v4` only. The fix is upstream: authenticate the websocket upgrade with an `Authorization` header.

**Lessons carried over from running OpenShell on this kind of Mac:** an update to a provider profile must carry its id and current `resource_version` (exported first); a local-path PVC stays Pending until first use; k3s cannot pull private images and copying registry credentials into it is refused, so image-derived files are prepared with Podman on the host into a host directory that a PV serves; macOS needs plain `tar` (bsdtar) for the release archives; a regular-expression `^` anchors at the start of the whole CLI output unless multiline.

**SRE view of the sandboxes.** The observer lists sandboxes, their logs and their DENIED decisions (read verbs only, through the wrapper) and exports `deftfolk_sandbox_ready`, `deftfolk_sandbox_restarts_total`, `deftfolk_sandbox_denials_15m` and `deftfolk_observer_openshell_up`. The `agent-sandbox` skill tells a burst from the isolation probe apart from sustained denials to one new destination (a policy that needs a reviewed update) and from denials to many unrelated hosts (a steered agent).

**Day 0:** `deftfolk sre up`, then `brew install cosign`, then `deftfolk openshell plan` and `deftfolk openshell up --agent holmes` (downloads and checks the CLI, verifies signatures, creates the k3s pod, waits for the gateway, registers it with the wrapper, imports profiles, creates providers and the sandbox, runs the probes), then `deftfolk sre up` again so the bridge uses the gateway URL, then `deftfolk sre eval`. **Day 1:** `deftfolk openshell status`, `deftfolk openshell probe`, `~/.deftfolk/openshell/os logs holmes --since 10m`. **Day 2:** a changed policy, start script, image or credential changes the sandbox's spec hash and `up` recreates only that sandbox; `deftfolk openshell rollback <agent>` returns an agent to its container, keeping every volume; `deftfolk openshell down` stops the platform. The sandbox state is either config refreshed from the repository (HolmesGPT) or the existing `deftfolk-hermes-data` volume that `deftfolk backup` already covers.

## What it needs from the live stack

Nothing until the owner chooses to install it. Then: a release containing this branch pinned with `deftfolk upgrade`; Mattermost up (for `mattermost-setup`, which adds the `#ops` channel and the `sre` bot); the existing `secrets/endpoint.env` and `config/models.json`; four free loopback ports (19700 to 19703; 19710 for OpenShell); about 1.5 GB of memory for pod `deftfolk-sre` at its limits (about 640 MB more for OpenShell); and model calls for the eval and for investigations. It reads pod `deftfolk` and never changes it: the one change to `deploy/bin/deftfolk` adds the `sre` and `openshell` commands, keeps a sandboxed Hermes' container stopped, and lets `heartbeat` accept that state.

## Not done yet

- Chat with the agent in Mattermost (`@sre` mentions, owner-only, bots ignored): today it posts, and questions go through `deftfolk sre ask`.
- Disk: there is no disk metric for the Podman machine; `postgres-down` reads the logs for `No space left on device`.
- Incident memory (has this happened before?) and a weekly review of incidents.
- If the bridge itself dies, nothing posts that; `SRE_DEADMAN_URL` and the existing heartbeat cover a dead host or a dead Prometheus, not a dead bridge alone.
- Guarded actions (restart a container after the owner approves): deliberately absent.
- Hermes in a sandbox: the six items above.
- The eval has not been run against a live model on this branch, and nothing here has been deployed.

## Not copied from Altoguarda's ops platform

The design reuses the ideas proven there (HolmesGPT investigate-only with read-only custom toolsets, a host observer instead of a socket, one skill per alert family with one reply format, invariants in tests, an eval gate, caps and a kill switch, digest pins, a separate OpenShell platform), but not its trading concepts (market hours, deploy windows, session gates, trading impact), its Ansible deploy, vault, GitHub incident issues, paging, the release reconciler, the actuator and signed approvals, persona skills, or its 4,700-line bridge. Deftfolk's bridge is one 340-line file (D-12).
