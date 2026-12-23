# Authority and evidence

[Policy](policy.json) is Deftfolk-owned. The product schema rejects tool settings, approval overrides, deployment commands, secrets fields and replacement workflows. The compiler checks role references, shared delivery ordering and owner gates. It cannot enforce live approvals, dollar limits, service permissions or tool isolation. The owner-only list identifies actions that need a separately enforced gate before enabling an executor.

## Apply these rules in the owning service

| Action | Who may propose | Who decides | Evidence |
| --- | --- | --- | --- |
| Read or draft | Assigned identity | Existing data authorization | Source and visibility |
| Implement a change | Engineer | Repository controls | Revision, tests and diff |
| Review | Independent reviewer | Separate reviewer principal | Verdict against exact revision |
| Release, recover or run an experiment | Assigned lead | Owner plus any required external review | Immutable inputs, target, impact and rollback |
| Publish, spend or change access | Business owner | Owner plus applicable checks | Recipient, maximum amount or access delta, expiry |

The default configuration grants no execution path for these actions. A chat reply, emoji or model-generated approval never authorizes execution.

Each persistent work item needs a product ID, work ID, workflow version, audience, owner, deadline, current state and evidence links. Store sensitive payloads only at the source. Proposed work moves through assignment, review, decision if required, execution, verification and closure. A failed check returns to the owner. A refused or expired decision stops work. A changed input invalidates its approvals.

Before enabling actions, enforce access server-side. Verify the authenticated actor, exact target, revision, policy, expiry and request identity. Atomically reserve each action once. On timeout, reconcile before retry. Record the outcome and independent verification. Human separation-of-duty obligations require real humans. If unavailable, leave the action blocked.

For release testing, exercise forged approvals, stale revisions, two simultaneous requests, duplicate delivery, missing cost telemetry, cross-product references, direct-message disclosure and restore after interruption. Keep production disabled until operators have evidence of denial and recovery.
