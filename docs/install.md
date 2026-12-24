# Install Deftfolk on a Mac

This guide takes an Apple Silicon Mac you own from an empty machine to a working Deftfolk — chat, crew and GitHub side included — in about an hour.

## Prerequisites

You need all of this before you start; the steps below install or use each one and nothing else:

- **Homebrew** — `brew`, the macOS package manager; it installs the tools in step 2.
- **Podman** — `podman`, which runs the stack in a Linux virtual machine.
- **git** — `git`, from the Xcode Command Line Tools (`xcode-select --install`) or `brew install git`.
- **GitHub CLI** — `gh`, which talks to your GitHub organization.
- **Tailscale** — `tailscale`, which reaches Deftfolk privately from your phone and laptop.
- A **GitHub organization** you own — the crew's record and authority live there.
- An **OpenAI-compatible model endpoint** — any provider with an OpenAI-style API, with an API key and at least two model families so the reviewer is independent of the builder.

## 1. Check your Mac

Steps marked **Owner:** need you in person — installing on your machine, an account, a sign-in, a decision. Everything else is a command to run in Terminal, in order.

Deftfolk runs its whole stack on your Mac, so check that it has room before anything else:

```console
uname -m           # arm64: Apple Silicon
sysctl hw.memsize  # 34359738368 or more (32 GB of memory)
df -h /            # 512 GB or more of storage
```

## 2. Install the tools

**Owner:** install Homebrew if you do not have it yet — every other tool in this step comes through it:

```console
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Install git (macOS ships it with the Xcode Command Line Tools) and the GitHub CLI:

```console
xcode-select --install
brew install gh
```

**Owner:** install Podman, which runs the stack in a Linux virtual machine on your Mac, and start its machine:

```console
brew install podman && podman machine init && podman machine start
```

Check that the machine is running:

```console
podman machine list
```

If another stack already runs in the same Podman machine, leave it alone: Deftfolk only ever touches containers, pods and volumes whose names start with `deftfolk`.

Check that you are signed in to GitHub:

```console
gh auth status
```

If you are not, **Owner:** sign in — the crew's record and authority live in your GitHub organization:

```console
gh auth login
```

Finally, get the Deftfolk working copy — every command from here on runs `deploy/bin/deftfolk` from it:

```console
gh repo clone Deftfolk/deftfolk
cd deftfolk
```

## 3. Create the instance directory and configure

The instance directory holds your configuration and secrets, one install per machine, under your home directory (Podman on macOS cannot see `/tmp`), private to you alone:

```console
export DEFTFOLK_DIR=$HOME/.deftfolk
mkdir -p $DEFTFOLK_DIR/secrets/apps $DEFTFOLK_DIR/secrets/hermes-apps $DEFTFOLK_DIR/config
find $DEFTFOLK_DIR/secrets -type d -exec chmod 700 {} +
```

From the working copy, copy the two example configs in and edit them:

```console
cp deploy/config.example.env $DEFTFOLK_DIR/config.env
cp crew/models.example.json $DEFTFOLK_DIR/config/models.json
```

- In `$DEFTFOLK_DIR/config.env`, set `MM_OWNER_USERNAME` to your GitHub username and `CONNECTED_REPOS` to the space-separated `owner/repo` list of repositories the crew may work on — leave it empty for now; step 8's `connect` keeps it up to date. Leave the other settings as they are.
- In `$DEFTFOLK_DIR/config/models.json`, set `model_base_url` and `model_host` to your endpoint (for example `https://your-endpoint.example/v1`), set every persona's model entry to a model your provider serves — at least two model families, so the reviewer is independent of the builder — and replace the prices under `prices_usd_per_mtok` with your provider's real prices (USD per million tokens). The example ships only a `*` price, gh-aw's median estimate, labelled "estimate, replace with your real prices", so a fresh install meters something instead of halting.

Generate the two passwords the stack needs — created here, never chosen, never leaving the machine — and make every file in `secrets/` readable only by you:

```console
printf 'MM_DB_PASSWORD=%s\nMM_OWNER_PASSWORD=%s\n' "$(openssl rand -hex 16)" "Df-$(openssl rand -hex 10)!" > $DEFTFOLK_DIR/secrets/mattermost.env
openssl rand -base64 32 > $DEFTFOLK_DIR/secrets/restic.pass
find $DEFTFOLK_DIR/secrets -type f -exec chmod 600 {} +
```

If you open a new Terminal later, export `DEFTFOLK_DIR` again first (the tools assume `~/.deftfolk` when it is unset).

## 4. Add your credentials

Three credentials, each one yours to create (**Owner:**), each stored inside the instance directory and nowhere else.

**Owner:** your model endpoint's key. Write two lines to `$DEFTFOLK_DIR/secrets/endpoint.env` — the API key, and the endpoint's base URL:

```text
DEFTFOLK_MODEL_API_KEY=...
DEFTFOLK_MODEL_BASE_URL=...
```

**Owner:** the persona GitHub Apps. Create one GitHub App per persona on your GitHub organization, with exactly the permissions listed for it in `crew/apps.json`, and install each App on **selected repositories only**, never on all repositories. Save each App's `client_id`, `installation_id` and private key as `secrets/apps/<name>.json` and `.pem`, and copy `chief-of-staff.pem` and `pm.pem` into `secrets/hermes-apps/`.

**Owner:** a read-only fine-grained personal access token for the connected repositories — administration, contents, pull requests, commit statuses and checks, all read-only — saved as `secrets/gh-readonly.token`. It is what reads branch protection and statuses; being read-only, it can change nothing.

Files you add under `secrets/` do not pick up the mode automatically; make them readable only by you too:

```console
find $DEFTFOLK_DIR/secrets -type f -exec chmod 600 {} +
```

## 5. Pin a release and bring up the stack

The crew and the stack always run from a pinned release, never from whatever the working copy happens to hold. Pin the latest state of `main`:

```console
deploy/bin/deftfolk upgrade --latest
```

`upgrade --latest` takes the full 40-character SHA of `origin/main` (there is no release tag yet; `upgrade <tag>` or `upgrade <40-character SHA>` work too, never a branch name or a short SHA), refuses anything not reachable from `origin/main`, runs this working copy's conformance tests on the candidate in a clean environment, and pins it under `$DEFTFOLK_DIR/releases/`. From now on, a `git pull` in the working copy changes nothing live; a later `upgrade` applies the new release and rolls back if that fails.

First install: bring the stack up, then wait for Mattermost to answer — run `deploy/bin/deftfolk status` every so often until it prints `mattermost ping: HTTP 200` (the first start takes a few minutes):

```console
deploy/bin/deftfolk up
```

Then create your Mattermost user and hand the crew its configuration:

```console
deploy/bin/deftfolk mattermost-setup
deploy/bin/deftfolk configure
```

Check that the whole stack is healthy:

```console
deploy/bin/deftfolk heartbeat
```

which prints `healthy` (it reports unhealthy while nothing is pinned).

**Owner:** make the stack start itself at login. Copy `deploy/launchd/dev.deftfolk.up.plist` into `~/Library/LaunchAgents`:

```console
cp deploy/launchd/dev.deftfolk.up.plist ~/Library/LaunchAgents/dev.deftfolk.up.plist
```

In the copy, replace `REPO` with the working-copy path (step 2 put it at `deftfolk` under your home directory) and `HOME` with your home directory — and fix `DEFTFOLK_DIR` too if your instance is not `~/.deftfolk` — then load it:

```console
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.up.plist
```

## 6. Sign in and reach Deftfolk from anywhere

**Owner:** set up Tailscale, the private network that reaches the Mac from your phone and laptop (free Personal plan, signed up with your personal identity). On the Mac:

```console
brew install tailscale && sudo brew services start tailscale && sudo tailscale up
```

Publish Mattermost to your tailnet — never to the public internet:

```console
deploy/bin/deftfolk expose
```

`expose` uses `tailscale serve`, never funnel, and prints the HTTPS address of Mattermost on your tailnet.

**Owner:** in the Tailscale admin console, restrict access to your own devices with the ACL and turn on device approval.

**Owner:** open that address — from the Mac itself, `http://127.0.0.1:8065` works too — and sign in to Mattermost with the username from `config.env` and the password from `secrets/mattermost.env` (generated in step 3), then change the password.

## 7. Keep it running and backed up

From here Deftfolk runs on its own: the Mac comes back after a power cut, the containers come back after a restart, and backups and health checks happen without you.

**Owner:** make the Mac always-on — it reboots itself after a power cut and never sleeps — and keep FileVault on:

```console
sudo pmset -a autorestart 1 sleep 0
```

Inside the Podman machine, make the stack come back on its own too: `podman-restart.service` restarts the Deftfolk containers when the machine starts, and linger keeps your user services in it running without a login:

```console
podman machine ssh -- systemctl --user enable --now podman-restart.service
podman machine ssh -- loginctl enable-linger $(whoami)
```

**Owner:** create the backup bucket — any S3- or B2-compatible bucket only you can read; a local path works for testing — and set `RESTIC_REPOSITORY` in `config.env` to it, with the bucket's credentials in a file and `RESTIC_ENV_FILE` in `config.env` pointing at that file. Then take the first backup and check that it succeeds:

```console
deploy/bin/deftfolk backup
```

It archives Hermes's data and the Mattermost and Temporal databases and stores them encrypted with `secrets/restic.pass` (generated in step 3), printing `deftfolk: backup stored in ...` — every run leaves a restorable snapshot in the bucket. When you ever need it, `deploy/bin/deftfolk restore` puts the latest snapshot back; Hermes then restarts with messaging and routines paused until `deploy/bin/deftfolk configure` reconnects the bots.

**Owner:** create a heartbeat check off the Mac — healthchecks.io or a similar service — and set `HEARTBEAT_URL` in `config.env` to its push URL. `deploy/bin/deftfolk heartbeat` pings it only while the whole stack is healthy, so silence means trouble. Then install the job that runs it every five minutes — in the copy, replace `REPO` and `HOME` (and `DEFTFOLK_DIR` if your instance is not `~/.deftfolk`) as in step 5:

```console
cp deploy/launchd/dev.deftfolk.heartbeat.plist ~/Library/LaunchAgents/dev.deftfolk.heartbeat.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.heartbeat.plist
```

## 8. Connect a repository

The crew works on the repositories you connect, one at a time. A repository is ready when it is public — on GitHub Free, branch protection and the owner-only merge rules the crew relies on are unavailable for private repositories — and has an `AGENTS.md` at its root and a CI job named `test` that passes on the default branch.

**Owner:** install the persona GitHub Apps on the repository — selected repositories only, as in step 4.

Preview what connecting would change — labels, workflow files, variables, the pinned Deftfolk HQ issue and branch protection — changing nothing:

```console
deploy/bin/deftfolk plan OWNER/REPO
```

**Owner:** read the plan and confirm you want it. Connect:

```console
deploy/bin/deftfolk connect OWNER/REPO
```

`connect` applies the plan and runs `configure` afterwards, so the crew sees the new repository. Then confirm the repository is ready:

```console
deploy/bin/deftfolk check OWNER/REPO
```

which must exit 0: visibility, `AGENTS.md`, the `test` job, App installations and permissions, the crew's workflows and the secrets all agree with the crew pack.

**Owner:** install the weekly refresh, which re-applies the pinned crew pack to every connected repository and recompiles its workflows before their stop-after expires (edit `REPO`, `HOME` and `DEFTFOLK_DIR` in the copy as in step 5):

```console
cp deploy/launchd/dev.deftfolk.refresh.plist ~/Library/LaunchAgents/dev.deftfolk.refresh.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.refresh.plist
```

Spend is metered against the prices you set in step 3 (`config/models.json`): a persona whose model has no price entry — and no `*` entry — is held, its scheduled jobs skip and nothing is dispatched to it until you add a price. The caps live in `config/spend.json` (`configure` wrote the crew pack's defaults the first time it ran); adjust them there. Look at the meter:

```console
deploy/bin/deftfolk spend report
```

**Owner:** install the job that runs the meter every 15 minutes — it writes the usage ledger Hermes reads and holds a worker over its cap; without it the ledger goes stale (edit the copy as in step 5):

```console
cp deploy/launchd/dev.deftfolk.spend.plist ~/Library/LaunchAgents/dev.deftfolk.spend.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.spend.plist
```

## 9. Stop, resume and verify

The stop switch turns the crew off without touching your data. `deploy/bin/deftfolk stop` stops Hermes and the Temporal worker, disables the crew's agent workflows in every connected repository and cancels the queued runs; runs already going end within their own timeout. Mattermost stays up, so you can keep reading the office while the crew is off:

```console
deploy/bin/deftfolk stop
```

`deploy/bin/deftfolk resume` is the way back: it re-enables the workflows (a worker over its spend cap stays disabled until its window resets), starts Hermes and the worker, and takes the switch off:

```console
deploy/bin/deftfolk resume
```

**Owner:** the final verification — in `#decisions` on Mattermost, ask `@chief-of-staff` and `@pm` who they are; each answers as itself. That is the whole install: the Mac keeps itself running, the backups and heartbeat run on their own, and the crew has a repository to work on.
