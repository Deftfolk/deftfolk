# Mattermost operating guide

Use a DM for private exploration and one channel thread per shared outcome. In a DM, select the exact bot username. In channels, mention one bot on each turn. The owner is the only allowed sender. Bot messages cannot be used as a delegation mechanism.

Every name has a product prefix. For example, the full reference uses @altoguarda--cto in #altoguarda--engineering. Use the compiled plan for the actual membership. Inactive identities have no generated home.

| Suffix | Purpose | Who responds in the full reference |
| --- | --- | --- |
| decisions | Owner priorities and sanitized summaries | chief-of-staff |
| alerts | Urgent pages and recovery | Separate service publisher only |
| product | Discovery and acceptance | product, growth, cto |
| growth | Market and customer evidence | growth, product |
| business | Restricted finance and administration | operations |
| engineering | Design and implementation handoffs | cto, product |
| review | Independent verification | cto |
| releases | Artifact, health check and rollback | cto |
| ops | Reliability and incident follow-up | cto |

The analyst, engineering worker, independent reviewer and infrastructure capability are owned by the product. A channel with only the CTO is a coordination space. It has no automatic relay to a worker. Product-owned accounts retain their own names and authorization. The compiler rejects a qualified name that is a substring of another qualified name, because the gateway treats a mention as a substring. Check the [handoff rules](providers.md).

Keep decisions and urgent alerts visible. Other channels can be muted. The alert publisher, scheduled briefs and monitoring must be installed separately.

## From a DM to a verified outcome

1. DM Product with a redacted customer problem. Ask for measurable acceptance cases, unknowns and a summary safe to share.
2. Create a work record in the product's issue system. Mention the CTO in engineering with its ID, approved excerpt, target outcome and deadline. Do not assume it can open the link.
3. Open a scoped request in the product repository. With the default tools, implementation and tests are performed outside chat. Attach the exact revision and evidence to the record.
4. Request independent review in the product system and share its evidence in review. Request independent verification of the same revision. Keep open any item without evidence.
5. Bring the product release plan into releases. Share a sanitized decision with the owner. Authorize only in the protected product system. Record the observed result and update the originating thread.

For an incident, acknowledge the alert, open the incident record and obtain a read-only assessment from the product SRE and post a sanitized summary in ops. Acknowledgement never triggers remediation. If chat fails, continue from the underlying system. If a reply goes to the wrong audience, pause that identity, preserve redacted IDs and investigate before restarting.
