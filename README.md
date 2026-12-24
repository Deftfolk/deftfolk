# Deftfolk

**Your own crew of AI agents, for everything it takes to run what you build.**

Deftfolk gives one person a small, capable crew for both halves of the work: a business side (product, marketing, sales) that works out what is worth doing and tells the world, and an engineering side (engineer, reviewer, release) that builds and ships it, with a chief of staff running the week. You tell them what you want in chat. They turn it into work, do it, check each other, and come back only when they need your decision. Nothing important happens without your approval.

It runs on a Mac you own, with the AI models you choose, and uses GitHub as the record of everything the crew does.

> **Status: early.** The crew works end to end on a test project: requests become specs, approved specs become reviewed pull requests, releases get drafted, and a weekly review and daily brief arrive in chat. Deftfolk is now becoming its own first customer. Expect rough edges, and an install that still needs some care.

## Who it is for

A builder working alone, or nearly alone, who has more to do than hours in the day: writing the product, hearing from users, deciding what comes next, shipping it and telling people about it. Deftfolk is for that whole loop, not only the coding part of it.

## What it is like to use

You talk to your crew in **Mattermost**, you decide in **GitHub**, and you never have to go looking for what needs you.

- **"We need a way to export reports."** The chief of staff picks it up and the product manager writes it up as a clear spec with testable criteria. It shows up in your brief, ready for you to approve (a direct *spec ready* message is coming next).
- **You approve it** with one label in GitHub. The engineer builds it with tests; a reviewer running on a different company's model checks every criterion. If something fails, they fix it between themselves.
- **"Ready to merge"** arrives with the evidence. You merge. Done.
- **"Should we add team accounts?"** Product researches it (who needs it, how others do it, effort and risk) and comes back with a sourced recommendation, before anyone writes code *(coming next)*.
- **"What's blocked?"** gets a straight answer with links, any time.
- **A user reports a bug.** The product manager sorts it, links related issues and drafts a reply for you to post.
- **"Release v1.2."** You get a draft release and an announcement ready to publish.
- **Every morning,** a short brief lists only what needs you. **Every Monday,** a review of the week against your goals, with proposed priorities.

The goal is that your Mattermost inbox (`#decisions`) holds only things that need you, with everything else in a quiet activity feed; that split is the next piece of work. See [the experience design](docs/experience.md).

## The crew

Two sides, joined by two handoffs. The **business side** works out what is worth doing and tells the world. The **engineering side** builds it and ships it. The **spec** carries work from business to engineering; the **release** carries it back.

| Side | Member | What they do for you | Status |
|---|---|---|---|
| Both | **Chief of staff** | Your single point of contact. Routes what you ask to the right side, follows it through, briefs you daily, escalates with options | Working |
| Business | **Product** | Researches whether an idea is worth building, writes clear specs, sorts user feedback, runs the weekly review against your goals | Working; research coming next |
| Business | **Marketing** | Positioning, launch plans and release announcements, as drafts you merge and publish | Built; live test pending |
| Business | **Sales** | Who to sell to, a pipeline of prospects, outreach and follow-up drafts you send | Planned |
| Engineering | **Engineer** | Builds one approved change at a time, with tests | Working |
| Engineering | **Reviewer** | Checks each change independently, on a different vendor's model. Cannot approve | Working |
| Engineering | **Release** | Drafts release notes from what merged | Working |

Business work lives as plain documents in a private HQ repository and arrives as drafts, so you approve it the same way as code: by merging. Nothing that speaks for you, such as a post, an email or a reply, is sent by an agent.

## You stay in charge

- **Only you approve, merge and publish.** GitHub enforces this, not the agents' instructions. No agent identity can merge or push to your main branch, and that is tested.
- **The crew checks itself.** Work starts only when you approved it and nobody changed it since. The reviewer is a different model from the builder.
- **One command stops everything.** `deftfolk stop` halts all agent work and keeps your chat available.
- **Your data and keys stay yours.** Everything runs on your Mac and in your GitHub account. Credentials live only on your machine and in GitHub secrets, never in a repository. On GitHub Free, the model endpoint's address and model names do appear in the generated workflow files of connected repositories (D-113).

How the safety works, and what was tested: [threat model](docs/threat-model.md), [acceptance tests](docs/acceptance.md), [decision record](docs/decisions.md).

## Get started

You need a Mac (an always-on Mac mini is ideal), Podman, a GitHub organization, and an OpenAI-compatible model endpoint.

Installation is guided: open this repository in Claude Code and ask it to *install Deftfolk*. It follows the [bring-up guide](.claude/skills/deftfolk-bringup/SKILL.md) and stops at each step that needs you, such as creating the crew's GitHub Apps.

The operator commands, once installed:

```sh
deploy/bin/deftfolk status            # is everything running?
deploy/bin/deftfolk connect owner/repo # give the crew a repository to work on
deploy/bin/deftfolk stop | resume      # the stop switch
deploy/bin/deftfolk backup | restore   # encrypted backups
```

## What is built from

Deftfolk is mostly configuration of proven open-source tools, with a small amount of glue:

- [Hermes Agent](https://github.com/NousResearch/hermes-agent) runs the chief of staff and the business crew, their schedules and the work board.
- [GitHub Agentic Workflows](https://github.com/github/gh-aw) runs the engineer, reviewer and release lead in sandboxed GitHub Actions.
- [Mattermost](https://mattermost.com) is the chat, self-hosted.
- GitHub holds the record and enforces your authority. Podman runs it all on your Mac; restic keeps encrypted backups.

## Learn more

| | |
|---|---|
| What it is and why | [Product definition](docs/product.md) |
| What using it is like | [Experience design](docs/experience.md) |
| How it works | [Architecture](docs/architecture.md) |
| How it stays safe | [Threat model](docs/threat-model.md) |
| Every decision and why | [Decision record](docs/decisions.md) |
| Contributing | [Engineering guide](AGENTS.md) |

This repository also contains an earlier, offline organisation compiler (`office/`, `org/`, `workflows/`, `governance/`, `examples/`). It is not used by the running crew and will be retired or folded in; see [products.md](docs/products.md) for what it does.

## License

[MIT](LICENSE).
