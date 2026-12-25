# Install Deftfolk on a Mac

This guide takes an Apple Silicon Mac you own from an empty machine to a working Deftfolk — chat, crew and GitHub side included — and then to a first useful outcome: a change you asked for in chat, built, reviewed and merged in a practice repository (step 10).

**How long.** These are estimates; no new owner has timed an unaided install yet. Steps 1 to 3: about 20 minutes. Step 4 (five GitHub Apps, a token, a practice repository): 30 to 45 minutes, the longest part. Step 5: 15 to 30 minutes, mostly image downloads. Steps 6 to 9: about 30 minutes. Step 10: about an hour of mostly waiting.

**One command checks your progress.** From step 2 on, `deploy/bin/deftfolk doctor` checks the tools, the Podman machine, the configuration and every credential, prints the exact fix for each problem and names the next command to run. It changes nothing, so run it whenever you are unsure. When something fails, see [Troubleshooting](#troubleshooting).

## Prerequisites

You need all of this before you start; the steps below install or use each one and nothing else:

- **Homebrew** — `brew`, the macOS package manager; it installs the tools in step 2.
- **Podman** — `podman`, which runs the stack in a Linux virtual machine.
- **git** — `git`, from the Xcode Command Line Tools (`xcode-select --install`) or `brew install git`. The Command Line Tools also bring make and Python 3.9 or newer, which Deftfolk's own checks use.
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
brew install podman && podman machine init --cpus 4 --memory 8192 && podman machine start
```

Give the machine at least 8 GB of memory: the stack's containers need about 6 GB, and Podman's default machine has only 2 GB. If you already have a machine, resize it with `podman machine stop`, then `podman machine set --cpus 4 --memory 8192` and `podman machine start`.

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
deploy/bin/deftfolk doctor
```

`doctor` now reports the tools as `ok` and lists the instance directory, configuration and credentials as `FAIL`, each with its fix: steps 3 and 4 create them.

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
- In `$DEFTFOLK_DIR/config/models.json`, set `model_base_url` and `model_host` to your endpoint (for example `https://your-endpoint.example/v1`), set every persona's model entry to a model your provider serves — at least two model families, so the reviewer is independent of the builder — and replace the prices under `prices_usd_per_mtok` with your provider's real prices (USD per million tokens). `research_reasoning_effort` (`low`, `medium` or `high`, default `medium`) sets how hard the Researcher reasons; higher costs more against its spend cap. The example ships only a `*` price, gh-aw's median estimate, labelled "estimate, replace with your real prices", so a fresh install meters something instead of halting.

Generate the two passwords the stack needs — created here, never chosen, never leaving the machine — and make every file in `secrets/` readable only by you:

```console
printf 'MM_DB_PASSWORD=%s\nMM_OWNER_PASSWORD=%s\n' "$(openssl rand -hex 16)" "Df-$(openssl rand -hex 10)!" > $DEFTFOLK_DIR/secrets/mattermost.env
openssl rand -base64 32 > $DEFTFOLK_DIR/secrets/restic.pass
find $DEFTFOLK_DIR/secrets -type f -exec chmod 600 {} +
```

If you open a new Terminal later, export `DEFTFOLK_DIR` again first (the tools assume `~/.deftfolk` when it is unset). To make that automatic:

```console
echo 'export DEFTFOLK_DIR=$HOME/.deftfolk' >> ~/.zshrc
```

## 4. Add your credentials

Three credentials, each one yours to create (**Owner:**), each stored inside the instance directory and nowhere else — and, first, a practice repository to install the GitHub Apps on, because GitHub only issues an App's installation ID once the App is installed on at least one repository.

**Owner:** your model endpoint's key. Write two lines to `$DEFTFOLK_DIR/secrets/endpoint.env` — the API key, and the endpoint's base URL (the same URL as `model_base_url` in `config/models.json`):

```text
DEFTFOLK_MODEL_API_KEY=...
DEFTFOLK_MODEL_BASE_URL=...
```

**Owner:** the practice repository, where step 10 asks the crew for its first change. It is public, has an `AGENTS.md` and a CI job named `test`, as every connected repository must (step 8). Create it in your organization, next to the working copy rather than inside it:

```console
cd ~
gh repo create YOUR-ORG/deftfolk-practice --public --clone
cd deftfolk-practice
mkdir -p .github/workflows
```

Create these four files in it. `AGENTS.md`:

```markdown
A tiny Python command for trying Deftfolk. Standard library only.

- Run the tests with `python3 -m unittest -v`.
- Every change keeps the tests passing and adds a test for new behaviour.
```

`greet.py`:

```python
import argparse


def greeting(name):
    return f"Hello, {name}!"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a greeting.")
    parser.add_argument("name")
    args = parser.parse_args(argv)
    print(greeting(args.name))


if __name__ == "__main__":
    main()
```

`test_greet.py`:

```python
import unittest

from greet import greeting


class Greeting(unittest.TestCase):
    def test_greeting(self):
        self.assertEqual(greeting("Ada"), "Hello, Ada!")
```

`test.yml` in the `.github/workflows` folder — the job's id, `test`, is the check name Deftfolk requires:

```yaml
name: ci
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python3 -m unittest -v
```

Push them (if git has never committed on this Mac, first set `git config --global user.name` and `user.email`), check that the run succeeded, and go back to the working copy:

```console
git add .
git commit -m "Practice repository"
git push -u origin HEAD
gh run list --limit 1
cd ~/deftfolk
```

`gh run list` shows the `ci` run as completed and successful after a minute or so; run it again until it does.

**Owner:** the persona GitHub Apps — five of them, named after the personas in `crew/apps.json`: `engineer`, `reviewer`, `release-growth`, `chief-of-staff` and `pm`. For each one, on GitHub open your organization's **Settings → Developer settings → GitHub Apps → New GitHub App** and fill in:

- **GitHub App name:** any name not yet taken on GitHub, for example `your-org-engineer`. Only the file names below must be the persona names.
- **Homepage URL:** any URL, for example your organization's page.
- **Webhook:** clear **Active**. Deftfolk polls GitHub, so no webhook is needed.
- **Repository permissions:** exactly the ones listed for the persona in `crew/apps.json` (`pull_requests` is *Pull requests*, `checks` is *Checks*, and so on); leave everything else at *No access*. Never grant *Administration*.
- **Where can this GitHub App be installed?** *Only on this account.*

Then, on the new App's page:

1. Copy the **Client ID** (it starts with `Iv`), not the numeric App ID.
2. Under **Private keys**, generate a private key; a `.pem` file downloads.
3. Under **Install App**, install it on your organization with **Only select repositories** and pick `deftfolk-practice` — never *All repositories*. The address you land on ends in `/installations/<number>`: that number is the installation ID.

Save the two IDs and the key under the persona's name, for example for the Engineer:

```console
printf '{"client_id": "%s", "installation_id": %s}\n' Iv-CLIENT-ID INSTALLATION-NUMBER > $DEFTFOLK_DIR/secrets/apps/engineer.json
mv ~/Downloads/YOUR-APP-NAME.*.private-key.pem $DEFTFOLK_DIR/secrets/apps/engineer.pem
```

When all five are saved, give Hermes its copy of the Chief of staff's and PM's keys:

```console
cp $DEFTFOLK_DIR/secrets/apps/chief-of-staff.pem $DEFTFOLK_DIR/secrets/apps/pm.pem $DEFTFOLK_DIR/secrets/hermes-apps/
```

**Owner:** a read-only fine-grained personal access token. It is what reads branch protection and statuses; being read-only, it can change nothing. On GitHub open **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**, choose your organization as **Resource owner** (if it is not offered, allow fine-grained tokens in the organization's settings under **Personal access tokens**), **Only select repositories** with `deftfolk-practice`, and these repository permissions, all *Read-only*: Administration, Contents, Pull requests, Commit statuses and Checks. Save the token as `$DEFTFOLK_DIR/secrets/gh-readonly.token`. When you connect another repository later, add it to the token, as you add it to the Apps.

**Page reading for the Researcher (optional, D-145).** The Researcher searches through the private SearXNG in the pod, but SearXNG only searches: it cannot read a page. Without a page-reading backend every brief rests on search-result snippets, labels each claim `[snippet]` and says `Page extraction was unavailable`; Product's answers in `#decisions` still add facts read from GitHub for each public project they name. To let the Researcher read pages, pick one backend in `config.env` and run `deploy/bin/deftfolk configure` (or `up`) afterwards. Deftfolk picks none for you, because each one sends the addresses the Researcher reads to the service you choose:

- `WEB_EXTRACT_BACKEND=firecrawl` with `FIRECRAWL_API_URL=http://host.containers.internal:3002`: a [Firecrawl](https://github.com/firecrawl/firecrawl) you host yourself (AGPL-3.0; its own Compose file starts the API, a browser service and Redis). No key, and no third party sees what is read. Run it outside the Deftfolk pod, on a host or VM that cannot reach your private services: Hermes refuses private addresses before it hands a URL over, but the extractor follows redirects on its own, and inside the pod it would share `127.0.0.1` with Mattermost, Postgres and Hermes.
- `firecrawl` without `FIRECRAWL_API_URL` (Firecrawl's hosted service), `tavily`, `exa`, `parallel` or `keenable`: hosted services. Put the backend's key in `$DEFTFOLK_DIR/secrets/web.env` as one line, for example `TAVILY_API_KEY=...`. That file may hold only `FIRECRAWL_API_KEY`, `TAVILY_API_KEY`, `EXA_API_KEY`, `PARALLEL_API_KEY` or `KEENABLE_API_KEY`, and only the chosen backend's key reaches the Researcher. With no key, Hermes uses the keyless free tier of Firecrawl, Exa, Parallel or Keenable: rate-limited, and the vendor still sees every address read.
- Empty (the default): no page reading.

`configure` refuses any other value, and a `FIRECRAWL_API_URL` without `firecrawl`. Choosing empty again turns page reading off.

Files you add under `secrets/` do not pick up the mode automatically; make them readable only by you too, then check everything so far:

```console
find $DEFTFOLK_DIR/secrets -type f -exec chmod 600 {} +
deploy/bin/deftfolk doctor
```

Go on when `doctor` ends with `0 to fix` and `Next: deploy/bin/deftfolk upgrade --latest`. Warnings may remain: the estimated price, for example, or Tailscale, which step 6 installs.

## 5. Pin a release and bring up the stack

The crew and the stack always run from a pinned release, never from whatever the working copy happens to hold. Pin the latest state of `main`:

```console
deploy/bin/deftfolk upgrade --latest
```

`upgrade --latest` takes the full 40-character SHA of `origin/main` (there is no release tag yet; `upgrade <tag>` or `upgrade <40-character SHA>` work too, never a branch name or a short SHA), refuses anything not reachable from `origin/main`, runs this working copy's conformance tests on the candidate in a clean environment, and pins it under `$DEFTFOLK_DIR/releases/`. From now on, a `git pull` in the working copy changes nothing live; a later `upgrade` applies the new release and rolls back if that fails. It takes a few minutes and prints `deftfolk: pinned main@...` when done.

First install: bring the stack up, then wait for Mattermost to answer — run `deploy/bin/deftfolk status` every so often until it prints `mattermost ping: HTTP 200` (the first start builds the Hermes image and downloads the others: allow 10 to 20 minutes):

```console
deploy/bin/deftfolk up
```

Then create your Mattermost user and hand the crew its configuration:

```console
deploy/bin/deftfolk mattermost-setup
deploy/bin/deftfolk configure
```

`mattermost-setup` creates the private channels `#decisions`, `#team` and `#activity` (and `#cases` with `DEFTFOLK_CASES=1`) and one bot per conversational persona (D-157): the Chief of staff, PM, Researcher, Marketing, Product Engineer, CTO and CMO in `#decisions`, `#team` and `#cases`, and the 21 advisors and 3 case workers, under their titles, in `#team` and `#cases`. Only the Chief of staff, which posts the feed, is in `#activity`, which is muted for you when it is created (D-159). On an install from before D-159 it renames `#crew` to `#team` in place (same channel, members and history; `MM_CHANNEL_CREW` keeps its id), then run `deftfolk configure` so the feed moves to `#activity`. It also disables Mattermost's own AI plugin, keeps threads collapsed and files your sidebar into "Team" and "Feeds" (see the Mattermost layout in [experience.md](experience.md)). Their tokens go to `secrets/mattermost.env`. Running it again adds only missing bots and memberships; it never recreates a bot or replaces a token. All bots answer only when mentioned.

Check that the whole stack is healthy:

```console
deploy/bin/deftfolk heartbeat
```

which prints `healthy` (it reports unhealthy while nothing is pinned).

**Owner:** make the stack start itself at login with `deploy/launchd/dev.deftfolk.up.plist`. Its placeholders `REPO` and `HOME` stand for the working-copy path and your home directory; the `sed` below fills them in (and your `DEFTFOLK_DIR`) as it copies the job into `~/Library/LaunchAgents`, run from the working copy. Then load it:

```console
sed -e "s|REPO/|$PWD/|g" -e "s|<string>HOME|<string>$HOME|g" -e "s|$HOME/.deftfolk|${DEFTFOLK_DIR:-$HOME/.deftfolk}|g" deploy/launchd/dev.deftfolk.up.plist > ~/Library/LaunchAgents/dev.deftfolk.up.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.up.plist
```

Every scheduled job below installs the same way: the same `sed` with its own file name, then `launchctl bootstrap`.

Check where you are: `doctor` should now end with `Next: connect a practice repository` (step 8; do steps 6 and 7 first):

```console
deploy/bin/deftfolk doctor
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

**Owner:** open that address — from the Mac itself, `http://127.0.0.1:8065` works too — and sign in to Mattermost with the username from `config.env` and the password from `secrets/mattermost.env` (generated in step 3), then change the password — and write the new one to `MM_OWNER_PASSWORD` in `secrets/mattermost.env`: every later `upgrade` signs in with it to add new bots, and fails and rolls back if it no longer works.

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

Then install the nightly backup at 03:00, so a backup happens without you:

```console
sed -e "s|REPO/|$PWD/|g" -e "s|<string>HOME|<string>$HOME|g" -e "s|$HOME/.deftfolk|${DEFTFOLK_DIR:-$HOME/.deftfolk}|g" deploy/launchd/dev.deftfolk.backup.plist > ~/Library/LaunchAgents/dev.deftfolk.backup.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.backup.plist
```

**Owner:** create a heartbeat check off the Mac — healthchecks.io or a similar service — and set `HEARTBEAT_URL` in `config.env` to its push URL. `deploy/bin/deftfolk heartbeat` pings it only while the whole stack is healthy, so silence means trouble. Then install the job that runs it every five minutes (without `HEARTBEAT_URL`, it shows a notification on this Mac when the stack is unhealthy):

```console
sed -e "s|REPO/|$PWD/|g" -e "s|<string>HOME|<string>$HOME|g" -e "s|$HOME/.deftfolk|${DEFTFOLK_DIR:-$HOME/.deftfolk}|g" deploy/launchd/dev.deftfolk.heartbeat.plist > ~/Library/LaunchAgents/dev.deftfolk.heartbeat.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.heartbeat.plist
```

## 8. Connect a repository

The crew works on the repositories you connect, one at a time. A repository is ready when it is public — on GitHub Free, branch protection and the owner-only merge rules the crew relies on are unavailable for private repositories — and has an `AGENTS.md` at its root and a CI job named `test` that passes on the default branch.

Start with the practice repository from step 4, `YOUR-ORG/deftfolk-practice`: its Apps and token are already in place, so it needs nothing more. For any other repository, **Owner:** first add it to the five persona Apps' installations — selected repositories only, as in step 4 — and to the read-only token.

The first repository you connect is also the crew's knowledge home: business drafts (research briefs, positioning, designs) arrive there as `[draft]` pull requests under `hq/`. Connecting the practice repository first is fine for a trial; connect the repository you want as the knowledge home first if you already know it.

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

**Owner:** install the weekly refresh, which re-applies the pinned crew pack to every connected repository and recompiles its workflows before their stop-after expires:

```console
sed -e "s|REPO/|$PWD/|g" -e "s|<string>HOME|<string>$HOME|g" -e "s|$HOME/.deftfolk|${DEFTFOLK_DIR:-$HOME/.deftfolk}|g" deploy/launchd/dev.deftfolk.refresh.plist > ~/Library/LaunchAgents/dev.deftfolk.refresh.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.refresh.plist
```

Spend is metered against the prices you set in step 3 (`config/models.json`): a persona whose model has no price entry — and no `*` entry — is held, its scheduled jobs skip and nothing is dispatched to it until you add a price. The caps live in `config/spend.json` (`configure` wrote the crew pack's defaults the first time it ran); adjust them there. Look at the meter:

```console
deploy/bin/deftfolk spend report
```

**Owner:** install the job that runs the meter every 15 minutes — it writes the usage ledger Hermes reads and holds a worker over its cap; without it the ledger goes stale:

```console
sed -e "s|REPO/|$PWD/|g" -e "s|<string>HOME|<string>$HOME|g" -e "s|$HOME/.deftfolk|${DEFTFOLK_DIR:-$HOME/.deftfolk}|g" deploy/launchd/dev.deftfolk.spend.plist > ~/Library/LaunchAgents/dev.deftfolk.spend.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.spend.plist
```

**Optional: react to GitHub at once (D-161).** Without this the crew notices your label, your merge or its own pull request at its next 5-minute poll. With it, GitHub's webhooks wake the waiting workflow within seconds; the poll stays as the safety net. It uses `gh webhook forward`, which relays each connected repository's webhooks over an outbound connection with your own `gh` login (no inbound port), creating a temporary webhook while it runs. GitHub supports it for testing and development only, and one forwarder per repository at a time; if it disconnects, the poll covers. Set `DEFTFOLK_GITHUB_EVENTS=1` in `config.env`, then:

```console
gh extension install cli/gh-webhook
deploy/bin/deftfolk up
deploy/bin/deftfolk events plan
sed -e "s|REPO/|$PWD/|g" -e "s|<string>HOME|<string>$HOME|g" -e "s|$HOME/.deftfolk|${DEFTFOLK_DIR:-$HOME/.deftfolk}|g" deploy/launchd/dev.deftfolk.events.plist > ~/Library/LaunchAgents/dev.deftfolk.events.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.deftfolk.events.plist
```

The webhook secret is generated once in `secrets/github-events.env` (owner-only); `events plan` prints the commands without it. To turn it off, set `DEFTFOLK_GITHUB_EVENTS=0`, run `deploy/bin/deftfolk up` and `launchctl bootout gui/$(id -u)/dev.deftfolk.events`.

## 9. Stop, resume and verify

The stop switch turns the crew off without touching your data. `deploy/bin/deftfolk stop` stops Hermes and the Temporal worker, disables the crew's agent workflows in every connected repository and cancels the queued runs; runs already going end within their own timeout. Mattermost stays up, so you can keep reading the office while the crew is off:

```console
deploy/bin/deftfolk stop
```

`deploy/bin/deftfolk resume` is the way back: it re-enables the workflows (a worker over its spend cap stays disabled until its window resets), starts Hermes and the worker, and takes the switch off:

```console
deploy/bin/deftfolk resume
```

**Owner:** the final verification — in `#decisions` on Mattermost, ask `@chief-of-staff` and `@pm` who they are; each answers as itself. That is the whole install: the Mac keeps itself running, the backups and heartbeat run on their own, and the crew has a repository to work on. `deploy/bin/deftfolk doctor` now ends with `Next: ask @chief-of-staff`.

## 10. First useful outcome

Now give the crew a real task in the practice repository from step 4, from a chat request to a merged pull request. It takes about an hour, most of it waiting; the times below are estimates, not measured on a fresh install. You can watch every step in the office view, the Temporal UI at `http://127.0.0.1:8233`, where the delivery appears as `delivery-YOUR-ORG.deftfolk-practice-<issue>` and shows what it waits on.

1. **Ask (you, 1 minute).** In `#decisions` on Mattermost, mention the Chief of staff — bots answer only when mentioned:

   ```text
   @chief-of-staff in YOUR-ORG/deftfolk-practice, add a --shout option to greet.py that prints the greeting in capital letters
   ```

   *You should see* a reply in the thread within a minute or two, handing the request to Product as a card. The Chief of staff never writes the spec itself.

2. **Spec (Product, 5 to 15 minutes).** Product opens an issue in the practice repository with the problem, 2 to 6 testable criteria, size and priority, labelled `triage:done`. *You should see* a post in `#decisions` with the issue's title and link: "spec ready for your approval. Add `agent:ready` to build."

3. **Approve (you, 2 minutes).** Read the issue. If the criteria are what you want, add the `agent:ready` label yourself, on GitHub or with:

   ```console
   gh issue edit ISSUE-NUMBER --repo YOUR-ORG/deftfolk-practice --add-label agent:ready
   ```

   Only your own label counts, and an edit by anyone else after it voids the approval. To change the spec, edit it before you add the label.

4. **Build (Engineer, 10 to 30 minutes).** Within about five minutes the delivery workflow re-reads your approval, checks the stop switch, the spend caps and concurrency, and dispatches the Engineer. *You should see* an Engineer run on the repository's Actions tab, then a pull request titled `[agent] ...` that closes the issue, with a test for the new option, and the `test` check running on it.

5. **Review (Reviewer, 10 to 20 minutes).** The Reviewer, on another model family, checks the pull request against the approved criteria and posts a review with a verdict and evidence per criterion; if it asks for changes, the Engineer fixes them, up to three rounds. *You should see* "ready to merge: the tests and the review passed." in `#decisions` with the pull request's link.

6. **Merge (you, 5 minutes).** Read the review and the diff, then merge. Only you merge: the crew never does, and branch protection requires the `test` check. *You should see* the issue closed by the merge and the delivery finished in the Temporal UI.

That is the loop the crew repeats for every change: you ask, approve and merge; everything between is the crew's, recorded on GitHub. If a step does not happen in about twice its time, see the next section. The crew's other first tasks — a sourced research brief, a daily brief — are described in the README's scenarios.

## Troubleshooting

Run `deploy/bin/deftfolk doctor` first: it checks everything the install needs and names the next command. `deploy/bin/deftfolk status` shows the pinned release, the containers and Mattermost's answer.

| What you see | Likely cause | Fix |
|---|---|---|
| `deftfolk: no configuration at ...` | A new Terminal without `DEFTFOLK_DIR`, or step 3 skipped | `export DEFTFOLK_DIR=$HOME/.deftfolk` (add it to `~/.zshrc`), or copy the example config as the message says |
| `no crew release pinned` | Step 5's `upgrade --latest` has not run | `deploy/bin/deftfolk upgrade --latest` |
| `conformance tests failed for --latest` | The working copy is older than `main`, or its tests cannot run here | `git pull` in the working copy and retry; the message shows the last lines of the test log |
| `cannot clone ...` during `upgrade` | `gh` is signed out, or no network | `gh auth status`, then retry |
| `up` is slow the first time | It builds the Hermes image and downloads Mattermost, Postgres and Temporal | Wait; 10 to 20 minutes is normal on a first start |
| `status` never shows `mattermost ping: HTTP 200` | The Podman machine has too little memory, or Mattermost is still starting | `doctor` checks the machine's memory; give it 8 GB and run `up` again |
| `owner login failed` from `mattermost-setup` or `upgrade` | You changed the Mattermost password but not `MM_OWNER_PASSWORD` | Write the current password to `MM_OWNER_PASSWORD` in `secrets/mattermost.env` |
| `check OWNER/REPO` fails on `CI check 'test'` | No successful run of a job with the id `test` on the default branch | Push a commit and wait for the run; the job's id must be `test` |
| `check` fails on `App ...: not installed on ...` | The App's installation does not include the repository | Under the App's **Install App** settings, add the repository (selected repositories only) |
| `@chief-of-staff` does not answer | Not mentioned, `configure` not run, or the stop switch is on | Mention the bot; run `deploy/bin/deftfolk configure`; `deploy/bin/deftfolk resume` if stopped |
| No `spec ready` post after 15 minutes | The Temporal worker is stopped or the model endpoint fails | `deploy/bin/deftfolk status`; check the endpoint key with `doctor` |
| `agent:ready was added by ..., not you` | Someone else, or an automation, added the label | Remove the label and add it yourself |
| `spend cap is reached` | A persona's cap or a missing price holds it | `deploy/bin/deftfolk spend report`; add the price or raise the cap in `config/spend.json` |
| `heartbeat` prints `unhealthy` | A container is down or nothing is pinned | `deploy/bin/deftfolk status`, then `deploy/bin/deftfolk up` |
