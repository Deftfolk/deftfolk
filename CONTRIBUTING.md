# Contributing to Deftfolk

Thanks for helping. Deftfolk is built by its own crew (customer zero) and by people, under the same rules.

## Before you start

- Read [AGENTS.md](AGENTS.md), the engineering guide: principles, priorities and how changes are checked.
- Skim [docs/architecture.md](docs/architecture.md) and the latest entries in [docs/decisions.md](docs/decisions.md). A change that alters a decision should add or amend a `D-` entry: decision, evidence, rejected alternatives.
- Persona skills are plain `SKILL.md` files under `crew/skills/`; the rules are in [AGENTS.md](AGENTS.md).

## Making a change

1. Open an issue describing the problem and how we will know it is solved: testable acceptance criteria. The crew's specs use the same shape.
2. Keep pull requests small and focused, with tests.
3. Run `make check` (the conformance and unit tests). The Temporal workflow tests also run when the `temporalio` package is installed; without it they are skipped with a reason.
4. Never commit credentials, model endpoints or personal data. `tests/test_no_leaks.py` checks this.

## What we value

- **Authority outside the model.** Anything that lets an agent act must be enforced by GitHub, credentials or deterministic code, not by a prompt.
- **A thin composition.** Prefer configuring an existing open-source project over writing new code. Prefer a new role over another bot.
- **Honest status.** Claim "proven live" only with a recorded live run. Keep offline results and live observations apart.

## Security

Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).
