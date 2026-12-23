# Product-owned work

Deftfolk is an internal product maintained and released independently. Its public contract is the versioned manifest, effective plan, site template and offline work proposal. Its operators own catalog quality, compatibility, validation, rendering and recovery guidance. Each consumer owns its execution services and production support.

## Choose a provider

Use a managed Hermes gateway for a conversational role that needs only the approved skill library. A product with an existing specialist declares the assignment under providers instead. Routing a role externally removes the entire identity from gateway generation. It does not install the provider, add it to channels or copy Deftfolk instructions into it.

| Logical assignment | Altoguarda owner | Expected return | Boundary |
| --- | --- | --- | --- |
| Engineer / implementation | alt-agi, Pi runner | Eligible issue and proposed PR at a revision | Only human-gated fixes in its own repository. Other repositories need their own binding or a human. |
| Analyst / session review and experiment | alt-agi, Hermes analyst | Redacted observation or bounded proposal | No orders, changes to risk limits or experiment execution |
| Platform / incident | alt-infra, HolmesGPT | Read-only investigation and issue reference | No shell access or remediation authority from Deftfolk |
| Platform / release check | alt-infra release owner | Exact digests, health criteria and rollback evidence | Existing product approvals and actuator remain separate |
| Reviewer / evidence, diff and regression | Independent product reviewer | Verdict tied to evidence and revision | Assign a separate authorized human or service before proceeding |

The names in the reference manifest are logical assignments, not discovered endpoints. No outbound requests are sent. Inspect the [Pi runner contract](https://github.com/rrbanda/alt-agi/blob/fc7ec4dd2ee70f5be19562f4ffa9f393f5b88a44/docs/concepts/agent-engineer.md), [operations architecture](https://github.com/rrbanda/alt-infra/blob/2bbc7208f0d420b61986e841afac768076adbb99/README.md) and [action policy](https://github.com/rrbanda/alt-infra/blob/2bbc7208f0d420b61986e841afac768076adbb99/releases/actions.yml) before any integration. The product configuration permits real actions. Never use it as a test target.

## Use the contract

Run these offline from the Deftfolk checkout with a reviewed work reference.

```sh
python3 -m office.handoff examples/altoguarda/product.json incident 1 OPS-42
python3 -m office.handoff examples/altoguarda/product.json delivery 2 ENG-42
```

Steps are one-based. The output is an unauthorized proposal containing a role, expected evidence and symbolic provider. It does not attest that earlier steps completed. The owner must verify scope and eligibility before opening work in the product system. An absent provider, out-of-scope task or missing independent reviewer blocks the handoff. Never fall back to another product or a shared shell.

## Integrate one capability at a time

1. Pin the reviewed platform revision and product manifest. Compile offline. Reject unexpected changes to effective identities or providers.
2. Start with existing read-only incident evidence. Reconcile product, work ID, service principal, timestamp and redacted source reference against the owning record. Verify wrong-product and stale evidence are denied before automating ingestion.
3. For implementation, rely on the product's own issue gate. Collect the resulting PR and immutable revision. Request independent review outside the author identity. Enforce principal separation at runtime even if two symbolic service names differ.
4. Keep dispatch disabled until the product can authenticate requests, check prerequisites and scope, deduplicate attempts, enforce approvals and return verifiable results. No agent may approve a change by posting in chat.

Only build a separate Deftfolk coding worker if maintaining this repository itself creates a recurring measured need. Such a worker would be scoped to this repository with its own review path. It would have no default access to product repositories.
