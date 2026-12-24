# Crew pack

The configuration that defines the Deftfolk crew. Everything here was validated in the Phase 2 spikes ([spike report](../docs/spike-report.md)) and is checked by `tests/test_crew.py` (conformance, T19).

| Path | Contents |
|---|---|
| `personas/<name>/SOUL.md` | Who each persona is and the rules it follows. Installed read-only (D-84) |
| `skills/<persona>/<skill>/SKILL.md` | Each persona's skills, plain Markdown with `name` and `description` frontmatter. Mounted read-only (D-84, D-95) |
| `hermes/profiles.json` | Hermes settings per persona: model, toolsets, GitHub tool allow lists |
| `workflows/<name>.md` | gh-aw workflow sources for the GitHub-side personas. Values in `{{...}}` are filled when a repository is connected |
| `apps.json` | Required GitHub App permissions per persona (D-80) |
| `../deploy/hermes/Containerfile` | Derived Hermes image with `gh` and the GitHub MCP server (D-82, D-86) |

Personas, workflows and this pack require the owner's review (D-34). Agents may propose changes, never apply them.
