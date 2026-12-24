# First upstream for agent-sandbox contributions

## Recommendation
Build. Run the first upstream-contribution assessment against **microsandbox** (https://github.com/superradcompany/microsandbox), with **e2b-dev/E2B** as fallback. microsandbox is the candidate whose visible evidence best fits a self-hosting solo operator: a local-first microVM runtime aimed exactly at agent sandboxing, with Python and TypeScript SDKs and a package published days before research date. The heavyweights (gVisor, Firecracker) and product repos (openai/codex, E2B) look less realistic for a first outside PR on the evidence available. Caveat: licenses, CLAs and starter-issue labels never surfaced via the available search tool, so the contribution profile must verify them on GitHub before any fork work.

## The problem and who has it
An experienced solo developer who runs self-hosted AI coding agents wants one open-source agent-sandbox project (containers, microVMs, OS-level sandboxes, egress controls) to assess as a first upstream: actively maintained, welcoming to outside contributors, realistic for a solo PR, real user base, workable license/CLA.

## Evidence
- E2B is "open-source infrastructure that allows you to run AI-generated code in secure isolated sandboxes in the cloud" [snippet] (https://github.com/e2b-dev/e2b)
- E2B markets "an isolated machine for every AI agent … In our cloud or your AWS" [snippet] (https://e2b.dev/)
- E2B's enterprise page promises "one Firecracker microVM per session, egress you control" [snippet] (https://e2b.dev/enterprise)
- microsandbox is "a local-first microVM runtime for untrusted workloads: AI agents, user code, plugins, package installs, CI jobs" [snippet] (https://docs.microsandbox.dev/getting-started/introduction)
- microsandbox advertises "Open-source microVM sandboxes for AI agents and untrusted code", running locally on macOS, Linux and Windows [snippet] (https://microsandbox.dev/)
- microsandbox's Python SDK on PyPI shows "6 days ago", i.e. recent release activity [snippet] (https://pypi.org/project/microsandbox/)
- A microsandbox TypeScript SDK exists on npm [snippet] (https://www.npmjs.com/package/microsandbox)
- gVisor is "an open-source container sandbox developed by Google" [snippet] (https://en.m.wikipedia.org/wiki/GVisor)
- gVisor's site titles it "The Sandbox Kernel for Agents" and stresses least-privilege syscall filtering [snippet] (https://gvisor.dev/)
- Firecracker is "open source virtualization technology" "purpose-built for creating and managing secure, multi-tenant container" workloads — the layer beneath sandbox products [snippet] (https://github.com/firecracker-microvm/firecracker)
- Codex CLI is OpenAI's coding agent that "runs locally on your computer" [snippet] (https://github.com/openai/codex)
- Daytona markets "Secure Infrastructure for Running AI-Generated Code"; its GitHub repo page never surfaced in search results [snippet] (https://www.daytona.io/)

## Alternatives and competitors
- e2b-dev/E2B — largest visible ecosystem and enterprise traction; cloud-first; broad repo surface makes a first PR's landing spot less obvious.
- gVisor / Firecracker — deep systems projects under Google-scale and hyperscaler stewardship; no first-timer onboarding evidence surfaced in search.
- openai/codex — sandboxing is one module of a fast-moving corporate product repo.
- Daytona, vercel/sandbox, Kata Containers — considered, but their repo pages did not surface in search results, so unverifiable here.

## Value, effort and risks
- Value: an early merged PR buys working knowledge of, and influence in, the sandbox layer a self-hosted agent stack depends on; microsandbox's local-first scope matches how the target user runs agents.
- Effort: one assessment fork plus contribution profile; modest.
- Risks: user-base size is unproven for microsandbox (no independent adoption numbers surfaced for any candidate); the repo sits under the superradcompany org and a managed-cloud upsell, suggesting early-stage commercial stewardship; every license/CLA/contributor-process fact is unverified.

## Open questions
- Page extraction was unavailable: every claim rests on search snippets.
- Page extraction failed: https://github.com/e2b-dev/E2B
- Page extraction failed: https://github.com/superradcompany/microsandbox
- Page extraction failed: https://github.com/vercel/sandbox
- Page extraction failed: https://github.com/daytonaio/daytona
- Page extraction failed: https://github.com/openai/codex
- Licenses, CLA/DCO status, CONTRIBUTING guides and "good first issue" labels did not surface for any candidate; verify directly on GitHub in the fork phase.

## Sources
- https://github.com/e2b-dev/e2b
- https://e2b.dev/
- https://e2b.dev/enterprise
- https://docs.microsandbox.dev/getting-started/introduction
- https://microsandbox.dev/
- https://pypi.org/project/microsandbox/
- https://www.npmjs.com/package/microsandbox
- https://en.m.wikipedia.org/wiki/GVisor
- https://gvisor.dev/
- https://github.com/firecracker-microvm/firecracker
- https://github.com/openai/codex
- https://www.daytona.io/
