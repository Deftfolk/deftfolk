# Deftfolk

**Direction (draft, under review):** Deftfolk is becoming an agent office in a box for one owner who delivers software products. A crew of agents does the work on a Mac mini, and GitHub enforces the owner's authority. Read the [product definition](docs/product.md), the [decision record](docs/decisions.md), the [assumptions to verify](docs/assumptions.md) the [architecture](docs/architecture.md) and the [Phase 2 spike report](docs/spike-report.md). The rest of this README describes the earlier offline compiler, which stays in place until the build phase replaces it.

Define an organization once. A product selects the work it needs, adds domain expertise and inherits the same review rules. The owner stays accountable for decisions across products.

**Implemented today:** a versioned product contract, offline plan compiler, workflow and policy validation, private Hermes configuration rendering, read-only Mattermost checks and cross-product registration checks. Hermes is the default for managed conversations. Products supply their own engineering, analysis and operations providers. See [product-owned work](docs/providers.md). Python runs during preparation and verification. No custom chat relay is required.

**Runtime boundary:** plans describe assignments. `python3 -m office.assign` routes a work item to a shared employee and records evidence. It does not perform a product side effect. Generated gateways can look up skills, with skill editing and isolated execution skills refused. No live deployment, inference, automatic approval or infrastructure change is performed by this repository.

## Skill quality

Each of the 40 shared skills has a versioned procedure, typed worked example, stop conditions and a separate challenge. [Read the skill guide](docs/skill-quality.md) for authoring, output validation, evaluation and compatibility requirements. Use `make skills-check` to verify the catalog. The compiler rejects stale procedures and publishes required capabilities in each plan. No live model or runtime has been certified.

## Start here

Use Python 3.10+ and Make from this directory. The offline commands require no credentials or additional packages.

```sh
make check
make plan
make site
```

The default input is the [Altoguarda reference manifest](examples/altoguarda/product.json). It is a proposed consumer contract, separate from live product configuration. Use `make plan PRODUCT=../alt-engineering/product.json` once the product owns its manifest. The plan prints no site credentials. Treat its product objectives and instructions as internal data.

| Question | Where to look |
| --- | --- |
| How is the system built? | [Architecture (draft)](docs/architecture.md) |
| How do I add a product, skill or specialist? | [Product contract and upgrade procedure](docs/products.md) |
| Who can do what? | [Identities](org/agents.json), [roles](org/roles.json), [skills](org/skills/README.md) |
| What work can a product select? | [Workflow definitions](workflows/catalog.json) and [governance](governance/README.md) |
| How should the owner use Mattermost? | [Operating guide](docs/mattermost.md) |
| How do I prepare an isolated release? | [Infrastructure runbook](infrastructure/README.md) |
| What should the next coding agent implement? | [Engineering handoff](AGENTS.md) |

## One product can grow in place

Start with discovery. This activates Product and Chief of Staff. Selecting delivery adds the technical roles needed to produce and verify changes. A local skill can extend Product without another service. A specialist who needs a distinct audience or data boundary can get a separate identity. A product controls when it adopts a new core revision.

The shared library contains eight identity definitions, 26 specialist roles, 40 skills and four workflows. The Altoguarda reference resolves nine logical roles into five managed Hermes identities and four product-owned assignments. The template includes eight private channels. A separate service owns alert delivery.

The initial shared catalog and gateway tooling were adapted from the owner's MIT-licensed alt-engineering repository at revision f7e5b8cdadb440117f92428725d2d2c487d5bb5e. See [LICENSE](LICENSE).
