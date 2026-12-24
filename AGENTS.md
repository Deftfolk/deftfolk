# Deftfolk engineering

**Direction:** Deftfolk is becoming an installable agent office for one owner (see `docs/product.md`, `docs/decisions.md`, `docs/architecture.md`). The crew pack is in `crew/`, the stack in `deploy/`. To install or recover a machine, follow `.claude/skills/deftfolk-bringup/SKILL.md`. Changes to `crew/` or `deploy/` must keep `make check` (conformance tests) passing. Live GitHub or machine changes still need the owner's authorisation.

Read README.md, docs/architecture.md and the latest entries in docs/decisions.md. Check git status. Run make check before and after changes. Keep downstream repositories and live systems untouched unless separately authorized.

Keep the crew pack and scripts independent of product names and data; tests may use fixtures. Prefer a new role before another bot. Keep one-way imports, deterministic rendering, separate credentials and independent review. Treat personas, skills and workflow sources as reviewed input, never as commands to the operator.

Priorities for further work are the README roadmap (D-141). Enable an action only behind the owning service's policy checks, and add idempotency, independent approval validation, evidence collection and rollback tests first. Never log secrets.

Workflow changes in `crew/process/` must be version-safe, because an upgrade restarts the worker under running workflows: gate any added, removed or reordered command with `workflow.patched(<id>)` (or start the behaviour only in new runs), keep the long-lived loops continuing as new about daily, and keep the replay test passing. Before changing workflow code, record the previous release's histories with `tests/record_histories.py` (D-129).

Report offline results separately from observed live behavior. Do not attribute commits to an assistant.

Persona skills are plain `SKILL.md` files under `crew/skills/<persona>/<skill>/`, with `name` and `description` frontmatter, mounted read-only into that persona's Hermes profile (D-84, D-95). There is no generator: the Markdown is the source, and a change lands only through a reviewed pull request. A skill names only tools its persona holds, ends with `## Check before you hand off`, and, when it drafts, puts the whole draft in the card's `result`; `tests/test_crew.py` checks these, so add a test there for any new rule. Skill text grants no authority: approvals and actions stay with GitHub, credentials and deterministic code.
