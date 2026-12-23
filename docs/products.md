# Product contract · deftfolk/v1

The product repository owns one reviewed JSON document. The compiler accepts paths outside its checkout. No product imports or changes to core are required. A minimal manifest for the discovery phase of Altoguarda is shown below.

```json
{
  "apiVersion": "deftfolk/v1",
  "product": "altoguarda",
  "objective": "Understand the reporting needs of portfolio managers.",
  "workflows": ["discovery"]
}
```

Save the document as product.json in a product checkout. From a pinned Deftfolk checkout, run `python3 -m office.product ../alt-engineering/product.json`. This step reads local files only.

## Contract

| Field | Meaning |
| --- | --- |
| apiVersion | Required exact contract version. Unknown fields and duplicate JSON keys fail. |
| product | Required stable lowercase slug. Changing it creates a new identity namespace. |
| objective | Required single line. Every selected identity receives it. Never put customer details or secrets here. |
| workflows | Required nonempty subset of discovery, delivery, commercial and incident. Workflow owners and their reporting chains activate. |
| skills | Additional named procedures with a description and ordered steps. No replacement of a shared skill. |
| add_roles | Active core identity → new role → list of local skills. No new account or tool access. |
| specialists | New identity → core manager, mission and distinct named roles mapped to skill lists. Each specialist needs a workflow assignment. Only managed specialists require a channel. |
| channels | Additional channel → active identities. Shared channel names and the alert feed are reserved. |
| providers | Active role owner → every assigned workflow skill → symbolic service/capability. An external identity is excluded from gateway rendering. Engineer, reviewer and platform require a provider whenever a workflow uses them. |
| workspace | Optional repository, tracker, telemetry, nonnegative budget and forbidden actions. The assignment runner requires it. Paths stay relative to the product checkout. |
| extensions | Additional workflow → ordered triples of owner, skill and evidence. Must finish with a owner decision. No replacement of shared workflows. |

Names use lowercase letters, digits and single hyphens, starting with a letter. The compiled product--name limit is 48 characters. Use a separate reviewed manifest per product. An activated identity inherits its full catalog roles and base channels. Review those grants in the compiled plan before provisioning.

### Add expertise without another bot

Merge the following fields into the minimal document. Product now has a domain procedure and a second workflow. The number of identities stays at two.

```json
{
  "skills": {
    "reporting-gap": {
      "description": "Assess a redacted reporting request",
      "steps": ["Identify the requested field and its source.", "Return a measurable acceptance case and missing information."]
    }
  },
  "add_roles": {"product": {"reporting-specialist": ["reporting-gap"]}},
  "extensions": {
    "reporting-assessment": [
      ["product", "reporting-gap", "Acceptance case with permitted evidence"],
      ["owner", "decision", "Prioritize or decline the proposed change"]
    ]
  }
}
```

### Give a specialist a separate boundary

The [full reference](../examples/altoguarda/product.json) assigns analysis to an existing product-owned Hermes identity. Its session procedure specifies what evidence is expected. Its channels and actual skills remain under product control. The [provider contract](providers.md) shows the separate Pi and HolmesGPT assignments. A new delivery consumer must supply an implementation provider. A specialist with no provider mapping uses a managed gateway and must have an explicit channel.

## Upgrade and reverse a release

1. In the product repository record the exact reviewed Deftfolk commit in a deftfolk.ref file. Use a dedicated checkout at that commit and verify `git rev-parse HEAD`. Pin the product commit and runtime artifact digest separately. The API version alone does not pin implementation behavior.
2. Run the same product manifest against clean old and candidate checkouts. Save both plans privately and compare with `diff -u old.json candidate.json`. Inspect identities, roles, membership, skill digests, manager links, workflow ordering and policy. Review the source diff as well. A compiler change can alter rendering without changing the plan.
3. Run core tests and product-specific acceptance cases. Check all registered product bindings together. Require fresh review for expanded audiences and capabilities. Use a new immutable release directory and a separate qualification environment.
4. Adopt the new pin for one product at a time. Keep the previous plan, pins and recoverable state. To reverse, pause consumers, reconcile pending actions, restore matching versions and state, then repeat privacy and delivery checks. Reverting a configuration never reverses an external side effect.
