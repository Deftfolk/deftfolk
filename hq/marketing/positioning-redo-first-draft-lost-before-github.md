# Positioning: Deftfolk

## For

Builders who work alone: one person with something to sell, GitHub repositories to build it in, access to models, and a Mac, who needs the business run, not just the code written.

## The problem

A builder working alone has two jobs: making the thing and running the business around it — researching what is worth building, positioning it, talking to customers, writing the launch, answering users, and specifying, building, reviewing and shipping. AI tools help with pieces, but nobody runs the whole loop, so the owner is the bottleneck and the only connection between the pieces.

## What they use today

- Agent sessions you drive: powerful, but running them is a job — starting sessions, watching, re-running when a model flakes. They do not work while you are away, do not cover business work, and you decide what ships by watching.
- Hosted autonomous agents: they remove the babysitting, but you trust an autonomous product with your repositories, your voice and your bill, and the product decides what ships, in their cloud, on their models.
- Doing nothing extra: the owner stays the bottleneck, and the loop does not get run.
- Wiring the same open-source parts together yourself: possible, but that is configuration work instead of your product.

## Why this product

- **Agents draft; GitHub only lets you ship.** Authority is enforced outside the model: branch protection, CODEOWNERS, per-agent GitHub Apps, the owner's approval label re-read from GitHub before every dispatch, and independent review on another vendor's model that cannot approve. One stop switch halts all agent work.
- **It covers the business side too.** Research briefs, specs, feedback triage and launch drafts arrive as pull requests under `hq/`; nothing public is sent by an agent — drafts wait for you to merge and publish.
- **It runs where you control it.** On your Mac, with any OpenAI-compatible endpoint, and hard spend caps per persona checked before every run; when a cap is reached, the workflow is disabled on GitHub.

## Message

- One line: Deftfolk is an AI crew for one-person builders that drafts the whole loop — research, specs, code, launch posts — and can only ship what you merge.
- Short description: Deftfolk turns a Mac you own and the models you choose into a small crew that researches, builds, reviews and drafts for a single builder. Every agent's authority is enforced outside the model by GitHub: agents never approve, merge, publish or spend beyond your limits, and every draft — code or copy — waits for you.

## Proof

- Agents never approve, merge, publish or spend beyond your limits, and no prompt can talk them into it (README.md); merge, push and approve attempts are refused and covered by negative tests (docs/acceptance.md, NT-02, NT-05).
- Owner-only approval and merge, the stop switch and injection resistance are built and proven live; two adversarial audits tried to break the controls (README.md; docs/threat-model.md).
- Research briefs and marketing drafts as pull requests, feedback triage and the weekly review are built; first live runs of research and marketing drafts are in progress (README.md).
- Hard spend caps per persona, checked before every dispatch, with the workflow disabled when a cap is reached (README.md; docs/threat-model.md, D-128).

## Not for

- Teams: Deftfolk is built for a single owner (docs/product.md, D-03).
- Anyone who wants agents that ship without approval: work starts only from the owner's `agent:ready` label and only the owner merges; earned autonomy is deferred (docs/product.md).
- A first-time owner without help, today: Deftfolk is alpha and the guided install assumes an expert; the standalone install guide is in progress (README.md).
- Anyone unwilling to send connected repositories' code and docs to a model endpoint: that is Deftfolk's data policy (docs/threat-model.md).

## Open questions

- The success measures in docs/product.md (for example, owner minutes per merged pull request) are targets, not measured results. Any real numbers to quote yet?
- "Cannot go rogue" rests on tests and audits, but the audits record accepted residual risks (for example, a shared endpoint key). Should public copy carry those caveats as the README does?
- No external customer evidence yet; the strongest proof today is Deftfolk running on its own repository. Revisit after an unaided install by a new owner (goal 2, hq/goals.md).

## Sources

- hq/goals.md
- README.md
- docs/product.md
- docs/threat-model.md
- docs/acceptance.md
