# Agent-sandbox projects ready for a first outside contribution

## Recommendation
Start with kubernetes-sigs/agent-sandbox. It is the only candidate with a verified, organized contribution path: a published Contribution Guidelines page on its sigs.k8s.io docs site, a CONTRIBUTING.md referenced from its published Go examples, docs refreshed in late November 2026, and production adoption as an Azure Kubernetes Service cluster extension. Owner profile is unfilled, so ranking leans on readiness over fit; this one suits a Go- and Kubernetes-comfortable contributor. Caveat: page extraction was unavailable this session, so every claim rests on search snippets; licenses and sign-off rules are unverified.

## Candidates

### kubernetes-sigs/agent-sandbox (https://github.com/kubernetes-sigs/agent-sandbox)
- Fit: Kubernetes-native Sandbox custom resource and controller for AI agents (the K8s-SIG foundation option); suits a Go + Kubernetes contributor
- License: unverified
- Sign-off: none found [unverified]
- Contributing guide: Contribution Guidelines page on the docs site [snippet]; CONTRIBUTING.md confirmed via its Go examples page [snippet]
- Good first issues: none found [unverified]
- Activity: install docs updated Nov 27 2026 [snippet]; examples package Dec 17 2026 [snippet]; AKS extension docs Dec 3 2026 [snippet]

### superradcompany/microsandbox (https://github.com/superradcompany/microsandbox)
- Fit: local-first microVM runtime for untrusted workloads including AI agents; suits a Rust/systems contributor or Python/TypeScript SDK contributor
- License: unverified
- Sign-off: none found [unverified]
- Contributing guide: none surfaced [unverified]
- Good first issues: none found [unverified]
- Activity: releases page exists [snippet]; PyPI package updated about Dec 18 2026 ("6 days ago" at search time) [snippet]; npm package exists [snippet]

### e2b-dev/e2b (https://github.com/e2b-dev/e2b)
- Fit: cloud sandbox API giving each agent an isolated machine; suits TypeScript/Python SDK and docs contributors
- License: unverified
- Sign-off: none found [unverified]
- Contributing guide: none surfaced [unverified]
- Good first issues: none found [unverified]
- Activity: org and docs actively maintained, but no dated releases surfaced [snippet]

### kata-containers/kata-containers (https://github.com/kata-containers)
- Fit: lightweight-VM container runtime, the isolation layer many sandboxes build on; suits an experienced Go/Rust systems contributor
- License: unverified
- Sign-off: none found [unverified]
- Contributing guide: none surfaced [unverified]
- Good first issues: none found [unverified]
- Activity: docs site live, shipping legacy Go runtime and runtime-rs side by side [snippet]

### NVIDIA/OpenShell (https://github.com/NVIDIA/OpenShell)
- Fit: vendor runtime for "fleets of autonomous AI agents"; the card's ai-openshell/openshell could not be confirmed — NVIDIA/OpenShell is the only verifiable OpenShell home
- License: unverified
- Sign-off: none found [unverified]
- Contributing guide: none surfaced; only an "OpenShell Developer Guide" exists [snippet]
- Good first issues: none found [unverified]
- Activity: no dated releases surfaced [unverified]

## Evidence
- "Agent Sandbox provides a secure and isolated execution layer to safely deploy autonomous AI agents on Kubernetes" [snippet] (https://agent-sandbox.sigs.k8s.io/)
- "agent-sandbox follows the Kubernetes controller pattern. Users create a Sandbox custom resource, and the controller…" [snippet] (https://github.com/kubernetes-sigs/agent-sandbox)
- "Contribution Guidelines | Agent Sandbox" (Apr 2 2026), opening "As contributors and maintainers of this project, and in the interest of fostering an open and welcoming community, we…" [snippet] (https://agent-sandbox.sigs.k8s.io/docs/contribution-guidelines/)
- "To add or change an example, read CONTRIBUTING.md first." [snippet] (https://pkg.go.dev/sigs.k8s.io/agent-sandbox/examples)
- "The Agent Sandbox cluster extension uses the open-source Kubernetes Agent Sandbox project to manage AI agent…" [snippet] (https://learn.microsoft.com/en-us/azure/aks/agent-sandbox-cluster-extension)
- "E2B is an open-source infrastructure that allows you to run AI-generated code in secure isolated sandboxes in the cloud." [snippet] (https://github.com/e2b-dev/e2b)
- "one Firecracker microVM per session" [snippet] (https://e2b.dev/enterprise)
- "Microsandbox runs untrusted workloads inside fast, local microVMs: AI agents, user code, plugins, CI jobs, dev environments…" [snippet] (https://github.com/superradcompany/microsandbox)
- "OpenShell is the safe, private runtime for fleets of autonomous AI agents" [snippet] (https://github.com/NVIDIA/OpenShell)
- "OpenShell is an open, secure, extensible runtime for agents. It governs agent execution, access, and where inference goes." [snippet] (https://www.nvidia.com/en-us/ai/openshell/)
- "Kata Containers is an open source container runtime, building lightweight virtual machines that seamlessly plug into the containers…" [snippet] (https://katacontainers.io/)
- No snippet surfaced any rule against AI-assisted contributions, but the guides themselves were not readable, so none is cleared.

## Open questions
- Page extraction was unavailable: every claim rests on search snippets.
- ai-openshell/openshell (named on the card) could not be confirmed to exist after 24+ query variants; NVIDIA/OpenShell was evaluated as the only verifiable OpenShell.
- Licenses, CLA/DCO rules and good-first-issue counts are unverified for all five candidates; check each repo on GitHub directly before approaching.
- Daytona (daytona.io) is an active sandbox product whose GitHub repo never surfaced in searches; excluded from the shortlist.

## Sources
- https://github.com/kubernetes-sigs/agent-sandbox
- https://agent-sandbox.sigs.k8s.io/
- https://agent-sandbox.sigs.k8s.io/docs/contribution-guidelines/
- https://pkg.go.dev/sigs.k8s.io/agent-sandbox/examples
- https://learn.microsoft.com/en-us/azure/aks/agent-sandbox-cluster-extension
- https://github.com/superradcompany/microsandbox
- https://pypi.org/project/microsandbox/
- https://microsandbox.dev/
- https://github.com/e2b-dev/e2b
- https://e2b.dev/enterprise
- https://github.com/kata-containers
- https://katacontainers.io/
- https://github.com/NVIDIA/OpenShell
- https://www.nvidia.com/en-us/ai/openshell/
- https://docs.nvidia.com/openshell/home
