# Isolated gateway release

Target the [Hermes gateway source](https://github.com/NousResearch/hermes-agent/tree/a6a705983d77be85fa50121eb5f7768f4f6c321d/plugins/platforms/mattermost) reviewed for this adapter. Verify the exact deployed version, image digest and effective tool configuration separately. The Python commands below prepare files and read metadata. They never relay posts.

## Prepare

From the Deftfolk checkout. `office.deploy --release` and the preflight and fleet commands read and write `.local` inside that checkout:

```sh
umask 077
manifest=examples/altoguarda/product.json
mkdir -p .local/altoguarda
python3 -m office.product "$manifest"
test -e .local/altoguarda/site.json || python3 -m office.deploy "$manifest" > .local/altoguarda/site.json
```

Have the infrastructure owner provision the planned private channels and dedicated bot accounts. The alerts feed is provisioned separately. Complete the template with the bare HTTPS origin, team and owner IDs, provider and model aliases, and actual channel and bot IDs. Never put tokens, provider keys or private data in manifests. Set restrictive ownership and keep the working directory free from untrusted symlinks.

```sh
python3 -m office.fleet "$manifest"
python3 -m office.deploy "$manifest" --release r1
```

Pass **all** registered manifest paths to the fleet check together. It detects repeated bot or channel IDs only across the supplied site records. It cannot discover unlisted deployments. For each bot, independently configure APPROVED_MATTERMOST_ORIGIN and inject its MATTERMOST_TOKEN into the preflight process through a secret manager. Run the check with that identity, for example:

```sh
python3 -m office.preflight "$manifest" altoguarda--product
```

This checks the bot identity and required private memberships. Audit excess permissions and additional memberships separately. A passing check does not verify message delivery.

## Install and operate

The candidate files are under .local/altoguarda/releases/r1. Install each bot directory, including its hidden .env, in its own protected writable HERMES_HOME. Keep templates immutable. Provide one service account, home, scoped model credential and bot token per instance. Run one supervised native gateway per activated identity with the approved runtime. On Podman use separate persistent volumes, nonprivileged services and restricted egress. Keep the host socket, application credentials and unrelated product data inaccessible.

`office.qualify.inspect` checks a rendered release for the read-only skill tree, the skill guard, inline shell off, disabled execution toolsets and the absence of challenge answers. It does not contact a gateway. On a real site, separately verify resolved settings, packaged skills, user and bot denial, permitted DM, explicit channel mention, lookalike name, quoted mention, private-marker isolation, session recovery, quotas and backup restoration. The reviewed adapter uses substring mention matching. Treat accidental activation as a release risk. Compare `hermes tools` with `known_plugin_toolsets` and stop if an unlisted plugin is enabled. No action tools are enabled by this project.

Collect redacted latency, failure, cost and reconnect metrics. Use independently enforced timeouts, alerts and spending ceilings. Pause on duplicate consumers, privacy failures or ambiguous actions. Rotate suspected compromised keys. Restore matching state and configuration on a clean isolated target, verify the original gateway is stopped, then resume one consumer. Never replay external actions automatically.
