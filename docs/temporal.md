# Temporal on PostgreSQL (D-165)

The process layer (D-112, D-124) runs on the official Temporal server backed by PostgreSQL. Until D-165 it ran on `temporal server start-dev` with SQLite, which Temporal documents as being for development and testing only. This page covers what runs on the Mac's Podman pod, how the schema is kept current, how an existing install moves off the dev server, what the move loses, and how backup and rollback work.

## What runs in the pod

| Container | Image (pinned by digest in `deploy/kube/deftfolk.yaml`) | Does |
|---|---|---|
| `postgres` | `postgres` 16 (unchanged) | Mattermost's database and, under their own role `temporal`, the databases `temporal` and `temporal_visibility`. The memory limit is 768 Mi (it was 512 Mi). |
| `temporal` | `temporalio/server` 1.32.4 | Frontend, history, matching and worker services in one process, with 4 history shards. Every port is on `127.0.0.1` in the pod: gRPC on 7233, HTTP on 7243, and the internal services on 7234, 7235, 7239 and 6933 to 6939. The server waits for the schema job's gate and starts with `--allow-no-auth`, because there is no authorizer (T13). |
| `temporal-admin` | `temporalio/admin-tools` 1.32.4 | The schema job, which runs at every pod start, and the `temporal` CLI used by operators and the SRE agent's read-only checks. |
| `temporal-ui` | `temporalio/ui` 2.56.4 (unchanged) | The read-only office view on the host's loopback (D-140). |
| `worker` | the Hermes image (unchanged) | `crew/process/worker.py`, still at `127.0.0.1:7233`. It waits up to about three minutes for the server and the `default` namespace instead of crash-looping. |

Configuration is the ConfigMap `deftfolk-temporal`. Its `temporal.yaml` is the server config, a sprig template that reads only `POSTGRES_PWD`, and `temporal-schema.sh` is the schema job. The password is in the Secret `deftfolk-temporal-db`. `deftfolk` fills that Secret from `secrets/temporal-db.env` (mode 600), which it generates once with `openssl rand -hex 32`. The password never appears in the YAML in git, in an argument or in a log: `up` sends the SQL that sets it to `psql` on stdin.

## Schema: first start and upgrades

Every `deftfolk up` does the following:

1. Plays the pod. The server waits on `127.0.0.1:7299`, the gate.
2. Creates the role and the two databases if they are missing, through `podman exec … psql` as `mmuser` (`deploy/bin/deftfolk_temporal.py sql`). It resets the role's password and privileges every time. The role is `NOSUPERUSER NOCREATEDB NOCREATEROLE`, and it owns only its two databases. `CONNECT` on `temporal`, `temporal_visibility` and `mattermost` is revoked from `PUBLIC`.
3. Runs the schema job in `temporal-admin`. `temporal-sql-tool setup-schema -v 0.0` creates the versioning tables and does nothing once they exist. `update-schema -d …/versioned` then applies every versioned step this admin-tools release ships, and none when the schema is current. The job does both steps for both databases, opens the gate, and registers the `default` namespace with 720 h (30 days) retention once the server answers. The worker still sets the retention at every start (D-129).
4. Waits until `default` exists, at most about three minutes. If it never appears, `up` fails, and `upgrade` rolls back.

**Upgrading Temporal:** change both digests, `temporalio/server` and `temporalio/admin-tools`, to the same release, one minor version at a time, as Temporal requires. The schema job runs before the server starts, so the server never runs against an older schema. `numHistoryShards: 4` is fixed for the life of the database: never change it. Offline, in a throwaway pod, a workflow running on 1.31.7 was still running after the pod was replayed on 1.32.4.

## Moving an existing install (the cut-over)

Workflow state on the SQLite dev server cannot be moved: Temporal has no supported import from SQLite into PostgreSQL. It does not need to be moved. Deliveries read their facts from GitHub, the office scans approvals and the outbox again, and drafts are keyed by card id. `deftfolk up` therefore moves the process layer once, automatically, the first time it runs a release with this change. It recognises the dev server by the image of the live `temporal` container.

1. It stops the worker, so no new dispatch, post or board write is scheduled.
2. It lists the running workflows with the dev server's own CLI and saves the list as `temporal-cutover/<time>-running.json` (mode 700 folder), for audit and comparison.
3. **It refuses while a `DraftWorkflow` runs.** That draft's card is already done, so a fresh office would record it as handled without proposing it. The worker starts again and nothing else changes; run `up` or `upgrade` again once the draft finishes, which usually takes under 20 minutes. `DEFTFOLK_TEMPORAL_CUTOVER=force` moves anyway; check the drafts named in the record by hand afterwards. If the dev server cannot be listed, `up` also refuses without force.
4. It writes the cut-over time to `temporal-cutover/at`, which reaches the worker as `DEFTFOLK_TEMPORAL_CUTOVER`, and replays the pod. Temporal then starts on PostgreSQL, and the worker starts the office again.
5. The office recreates everything still open on its first poll, within minutes:
   - a delivery for each issue labelled `agent:ready`
   - spec announcements and their reminders
   - reminders for `[draft]` pull requests waiting on a merge
   - supervisors for cards that are stuck for a transient reason
   - request and case ledgers
   - contributions

The `deftfolk-temporal-data` volume holding SQLite is kept but no longer mounted, so a rollback finds it exactly as it was at the cut-over.

### Live cut-over steps for the owner

1. Back up first: `deftfolk backup`. The snapshot still has the SQLite copy, because the working copy's `backup` reads the live store.
2. Check the time: no outbox draft should be mid-proposal. `up` refuses if one is.
3. Run `deftfolk upgrade <tag or SHA>` (or `upgrade --latest`). The cut-over is part of its `up`. It takes about a minute more than a normal upgrade: stopping the worker and listing take seconds, and the server was ready about 9 seconds after the pod played (measured offline).
4. Confirm the move:
   - `podman exec deftfolk-temporal-admin temporal workflow list --query 'ExecutionStatus="Running"'` lists the office, one delivery per open approval, and the request and supervisor workflows. Compare it with `temporal-cutover/<time>-running.json`.
   - The office view on `127.0.0.1:8233` still loads.
   - `deftfolk heartbeat` passes.
5. Take a backup again, `deftfolk backup`. It now contains `temporal-postgres/temporal.sql` and `temporal_visibility.sql`.

## What the move loses, and why that is safe

| Lost | Effect | Why it is safe |
|---|---|---|
| Timer positions: each delivery's 5-minute poll, the office's poll, supervisor backoff and reminder timers | Each workflow polls once at start, then every 5 minutes. A supervisor's backoff (5, 15 and 45 minutes, then 2 hours) starts again. | Polls are idempotent reads, and a supervisor re-queues a card only if `check_budget` allows it (D-129). |
| Reminder counters: which of the 24-hour and 72-hour posts was sent | A spec reminder restarts from the move. A `[draft]` pull request's reminder is computed from its creation time, so a long-overdue one gets only the latest stage. A delivery's reminder restarts when it tells the owner again. | A reminder that repeats an earlier post (the same workflow id, channel, key and text) is found by its dedupe key and not posted again (see below). At worst the owner sees one reminder later than the old schedule. |
| Delivery counters: implement, fix and review attempts, the outstanding dispatch, `told` | The caps (2 implement and 3 fix runs per pull request) restart for open deliveries, so in the worst case a pull request gets up to 2 more implement and 3 more fix runs (F-9). A dispatch whose run has not appeared yet is forgotten. | Dispatch re-reads the owner's approval and refuses while an Engineer run is in progress. A run queued at GitHub is active, so no second run starts. The cut-over takes far longer than GitHub's delay in listing a run (seconds), and spend caps still apply (D-128). |
| Office memory: started, announced, drafted, requests and supervised | Rebuilt on the first poll from GitHub labels, cards and config. Existing done outbox cards are recorded silently (`primed`). | This is why a running `DraftWorkflow` holds the move. |
| Contribution memory: seen feedback and round number | The first poll treats every maintainer comment as new. The `Review round:` card's key ends in the newest feedback id, so with no new feedback the board returns the existing card (idempotency key) and no second card is opened. The feed line's round number restarts at 1. | Board idempotency keys. |
| Request and case ledgers | Rebuilt from the board on the first poll. A case re-issues its outbox under the same keys, and thread replies are found by key across the whole thread. | Thread keys (D-158). |
| History of closed workflows (30 days) | It stays in the SQLite volume only, not in the new office view. | GitHub and the board are the record; Temporal's history was kept for debugging (D-129). |

**Posts are not repeated.** Before D-165, an activity looked for its own earlier post only since that activity was first scheduled, which covers a lost response but not a fresh workflow repeating an old post. For the first 4 days after the cut-over, a post also looks back 7 days before it (`activities.dedupe_since`). The dedupe key is the workflow id (`office`, `delivery-<repo>-<n>`, `remind-…`), channel, key and text, so the same decision told again is found and skipped. A new decision, or one whose text changed, is still posted. Thread notices are keyed by issue across the whole thread and were never affected.

**No double dispatch.** Dispatch is checked against GitHub, not against Temporal state. The activity re-reads the approval, matches the outstanding run by id or by name and time, and the rules wait while any Engineer run for the issue is active. The cut-over stops the worker before anything else happens, so the two servers never run together.

## Rollback

`deftfolk upgrade <previous tag>` replays the older pod YAML. That release's `temporal` container runs the dev server on the untouched `deftfolk-temporal-data` volume, and its workflows resume from the state they had at the cut-over. They are stale, as after restoring an older snapshot (F-13). The PostgreSQL databases stay in the Mattermost volume, unused. Upgrading again later resumes them; as a cut-over, it stops the worker and records the dev server's running list again. Remove nothing by hand.

## Backup and restore

`deftfolk backup` dumps both databases with `pg_dump --clean --if-exists` as part of the existing restic snapshot (`temporal-postgres/`). Each dump is one consistent snapshot, so the server does not pause. On a release before D-165, `backup` copies the paused SQLite file as before; the store is read from the live container, so one working copy backs up either. The history is backed up for audit, but it is not needed to recover: GitHub and the board rebuild the workflows.

`deftfolk restore` stops the worker and the server and replays each dump with `psql --single-transaction`, so a failure leaves that database as it was. It then starts the server. A snapshot from the other store (SQLite into PostgreSQL, or the reverse) is not restored: the office rebuilds from GitHub and the board, and `restore` says so.

## Measured (offline, throwaway pods on Podman 6.1, the same images)

| | Dev server (SQLite) | Server on PostgreSQL |
|---|---|---|
| Cold start to SERVING | under 1 s | 8 s from `kube play` on an empty volume (PostgreSQL init 4 s), including the schema job; 9 s for a replay on an existing database |
| Server restart to SERVING | not measured | about 1 s |
| Server memory | 67 MB idle (99 MB live with 17 executions, assessment) | 67 to 78 MB after a few workflows |
| PostgreSQL | none | 57 to 87 MB for the whole container, Temporal's 18 connections included |
| Schema job container | none | under 1 MB idle |

A workflow that started on PostgreSQL, with its worker stopped and a durable timer pending, kept running across a server restart and a pod replay, then completed when a worker returned. These are offline results, not live behaviour.

## Later hosting

Running this on Kubernetes or OpenShift is future work and is not built here. Nothing in this setup blocks it: the server config names no host path and reads its password from the environment, the images are the official non-root ones (the server and the schema tools also ran offline as an arbitrary UID with a read-only root filesystem), and moving to another PostgreSQL changes only `connectAddr` and the Secret.
