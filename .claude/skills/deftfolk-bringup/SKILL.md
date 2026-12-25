---
name: deftfolk-bringup
description: Install and start the Deftfolk stack on a Mac (Podman, Hermes, Mattermost) with human checkpoints. Use when asked to install, set up, bring up, rebuild or recover Deftfolk on a machine.
---

# Bring up Deftfolk on a Mac

Follow these steps in order. **Stop at every "Owner:" step** and wait for the owner. Never run destructive commands on containers, pods or volumes that do not start with `deftfolk`. Never print secrets.

## 1. Check the machine
- Apple Silicon, at least 32 GB memory, 512 GB disk (D-46). Run `sysctl hw.memsize`, `df -h /`.
- Podman installed and its machine running with at least 8 GB of memory: `podman machine list`. If missing: **Owner:** `brew install podman && podman machine init --cpus 4 --memory 8192 && podman machine start` (an existing small machine: `podman machine set --cpus 4 --memory 8192` while stopped).
- After cloning, and whenever unsure: `deploy/bin/deftfolk doctor` checks tools, config and credentials, prints the fix for each failure and the next command. It changes nothing and never prints secret values.
- `gh` signed in: `gh auth status`. If not: **Owner:** `gh auth login`.
- If other stacks run in the same Podman machine, leave them alone (D-51).

## 2. Create the instance directory
- `export DEFTFOLK_DIR=$HOME/.deftfolk` (any path under `$HOME`; Podman on macOS cannot see `/tmp`).
- `mkdir -p $DEFTFOLK_DIR/secrets/apps $DEFTFOLK_DIR/secrets/hermes-apps $DEFTFOLK_DIR/config && chmod 700 $DEFTFOLK_DIR/secrets`.
- Copy `deploy/config.example.env` to `$DEFTFOLK_DIR/config.env`; set `MM_OWNER_USERNAME` and `CONNECTED_REPOS`.
- Copy `crew/models.example.json` to `$DEFTFOLK_DIR/config/models.json`; set the endpoint URL and host, and replace the estimate prices with your provider's (USD per million tokens, D-128). The example ships only a `*` price, gh-aw's median estimate, so a fresh install runs; it is labelled "estimate, replace with your real prices".
- Generate passwords: `printf 'MM_DB_PASSWORD=%s\nMM_OWNER_PASSWORD=%s\n' "$(openssl rand -hex 16)" "Df-$(openssl rand -hex 10)!" > $DEFTFOLK_DIR/secrets/mattermost.env` and `openssl rand -base64 32 > $DEFTFOLK_DIR/secrets/restic.pass`. Set mode 600 on every file in `secrets/`.

## 3. Owner: credentials
- **Owner:** put the model endpoint key in `$DEFTFOLK_DIR/secrets/endpoint.env` as `DEFTFOLK_MODEL_API_KEY=...` (and `DEFTFOLK_MODEL_BASE_URL=...`).
- **Owner:** create the persona GitHub Apps with the permissions in `crew/apps.json`, installed on **selected repositories only**. Save each App's `client_id`, `installation_id` and private key as `secrets/apps/<name>.json` and `.pem`. Copy `chief-of-staff.pem` and `pm.pem` into `secrets/hermes-apps/`.
- **Owner:** create a read-only fine-grained token (administration, contents, pull requests, commit statuses, checks: read) for the connected repositories, saved as `secrets/gh-readonly.token` (D-87).

## 4. Start and configure
- Pin the release (D-119): `deploy/bin/deftfolk upgrade --latest` pins the full 40-character SHA of `origin/main` (there is no release tag yet; later, `upgrade <tag>` or `upgrade <40-character SHA>` work too, never a branch name or short SHA). It refuses anything not reachable from `origin/main`, runs this working copy's tests on the candidate in a clean environment, pins it under `$DEFTFOLK_DIR/releases/`, and on an existing install also runs `up`, `mattermost-setup`, `configure` and `refresh`, rolling back on failure. The crew and the stack (`up`, `configure`, `connect`, `refresh`, `mattermost-setup`) always run from the pinned release, so a `git pull` here changes nothing live; `DEFTFOLK_CREW_REF=worktree` is for development only.
- First install only: `deploy/bin/deftfolk up`, then wait until `deploy/bin/deftfolk status` shows `mattermost ping: HTTP 200`.
- First install only: `deploy/bin/deftfolk mattermost-setup`, then `deploy/bin/deftfolk configure`.
- Check: `deploy/bin/deftfolk doctor` reports `0 to fix` before `upgrade`; `deploy/bin/deftfolk heartbeat` prints `healthy` (it reports unhealthy while nothing is pinned).
- **Owner:** install `deploy/launchd/dev.deftfolk.up.plist` (starts the Podman machine and the stack at login): replace `REPO` and `HOME`, and edit `DEFTFOLK_DIR` if the instance is not `$HOME/.deftfolk`.
- **Owner:** install the other scheduled jobs the same way: `dev.deftfolk.heartbeat.plist` (health every 5 minutes; set `HEARTBEAT_URL` in config.env for an off-machine monitor, otherwise it alerts on this Mac), `dev.deftfolk.backup.plist` (nightly encrypted backup at 03:00), `dev.deftfolk.refresh.plist` (weekly workflow refresh) and `dev.deftfolk.spend.plist`.

## 5. Owner: access from phone and laptop
- **Owner:** Tailscale on the free Personal plan with a personal identity (D-97). Mac mini: `brew install tailscale && sudo brew services start tailscale && sudo tailscale up`.
- `deploy/bin/deftfolk expose` (tailscale serve, never funnel). **Owner:** restrict access to your devices in the Tailscale ACL, turn on device approval.
- **Owner:** sign in to Mattermost (username from `config.env`, password from `secrets/mattermost.env`), then change the password and write the new one to `MM_OWNER_PASSWORD` in `secrets/mattermost.env` (`upgrade` re-runs `mattermost-setup`, which signs in with it).

## 6. Owner: always-on and backups
- **Owner:** `sudo pmset -a autorestart 1 sleep 0`; keep FileVault on (D-60).
- Inside the Podman machine: `podman machine ssh -- systemctl --user enable --now podman-restart.service` and `podman machine ssh -- loginctl enable-linger $(whoami)`.
- **Owner:** create the backup bucket and set `RESTIC_REPOSITORY` (and `RESTIC_ENV_FILE` with its credentials) in `config.env`. Run `deploy/bin/deftfolk backup` once and confirm it succeeds.
- **Owner:** create a heartbeat check (healthchecks.io or similar), set `HEARTBEAT_URL`, and install `deploy/launchd/dev.deftfolk.heartbeat.plist` (edit `REPO`, `HOME` and `DEFTFOLK_DIR` in it, as for every plist here).

## 7. Connect a repository
- The repository must be public on GitHub Free (D-75) and have `AGENTS.md` plus a CI job named `test` that passes on the default branch.
- **Owner:** install the persona Apps on that repository (selected repositories only).
- `deploy/bin/deftfolk plan OWNER/REPO`; show the owner the planned changes. **Owner:** confirm.
- `deploy/bin/deftfolk connect OWNER/REPO` (it runs `configure` afterwards, so the crew sees the repository), then `deploy/bin/deftfolk check OWNER/REPO` exits 0.
- **Owner:** install `deploy/launchd/dev.deftfolk.refresh.plist` (weekly refresh, D-99), with `REPO`, `HOME` and `DEFTFOLK_DIR` edited.
- **Owner:** set a price for every model in `config/models.json` (`prices_usd_per_mtok`, see `crew/models.example.json`) and check the caps in `config/spend.json` (configure writes the crew pack's defaults once). A missing price holds that persona: with no entry for its model and no `*` entry, its scheduled jobs skip and nothing is dispatched to it until you add one (D-128). Then run `deploy/bin/deftfolk spend report` and install `deploy/launchd/dev.deftfolk.spend.plist` (every 15 minutes), with `REPO`, `HOME` and `DEFTFOLK_DIR` edited: without it the gh-aw usage ledger goes stale and the brief shows the workers' spend as unavailable.

## 7b. Contribute upstream (optional, D-132)
For any public project the owner does not control, once the Open-source Maintainer has assessed it and the owner wants to go ahead (D-167; no approval list):
- **Owner:** fork the project into the Deftfolk organisation (GitHub: Fork, owner `Deftfolk`, copy only the default branch), enable Issues in the fork's settings, and enable Actions on the fork's Actions tab (GitHub disables workflows in new forks).
- **Owner:** make sure the persona Apps reach the fork: with "All repositories" nothing is needed (connect prints a warning, D-132); with selected repositories, add the fork to the Engineer, Reviewer, Chief of staff and PM Apps. The PM App needs `pull_requests: write` to post explainers; accept the permission update if GitHub asks.
- `deploy/bin/deftfolk plan Deftfolk/<repo> --upstream <owner>/<repo>`; show the owner the changes (a `deftfolk/base` branch made the default, `main` left as the upstream mirror). **Owner:** confirm, then `deploy/bin/deftfolk connect Deftfolk/<repo> --upstream <owner>/<repo>` and `deploy/bin/deftfolk check Deftfolk/<repo>`.
- Optional, only from that project's own rules: edit `$DEFTFOLK_DIR/config/upstreams.json` for its acceptance label (`accepted_label`), whether an issue must be assigned to the owner (`require_assignee`) and the paths it does not take from outsiders (`forbidden_paths`). None is set by default (D-167).
- The owner proposes work with `deploy/bin/deftfolk contribute publish|push|reply` using their own `gh` login, and sees progress with `deploy/bin/deftfolk contribute status`.

## 8. Verify
- Ask `@chief-of-staff` and `@pm` in `#decisions` who they are; both answer as themselves.
- `deploy/bin/deftfolk stop` then `deploy/bin/deftfolk resume`.
- Report what was done, what the owner still has to do, and anything that failed, with the command output.
