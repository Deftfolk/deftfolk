"""Compile repository-owned definitions into an offline inventory."""
import json
from .skills import check, read
from pathlib import Path

ORG = Path(__file__).resolve().parents[1] / "org"
BUSINESS = {"chief-of-staff", "cto", "growth", "operations", "product"}
TECH = {"engineer", "reviewer", "platform"}


def load(root=ORG):
    agents, roles = [read(root / f"{name}.json")
                     for name in ("agents", "roles")]
    if set(agents) != BUSINESS | TECH:
        raise ValueError("Unexpected identity set")
    assigned = []
    for name, entry in agents.items():
        expected = "hermes"
        manager = "cto" if name in TECH else (
            "owner" if name == "chief-of-staff" else "chief-of-staff")
        if (entry["harness"] != expected or entry["manager"] != manager
                or not entry["mission"] or not entry["channels"] or not entry["roles"]):
            raise ValueError(name)
        assigned.extend(entry["roles"])
    if sorted(assigned) != sorted(roles) or not all(roles.values()):
        raise ValueError("Every specialist needs one assignee and skills")
    skills = {s for group in roles.values() for s in group}
    if skills != {p.parent.name for p in (root / "skills").glob("*/SKILL.md")}:
        raise ValueError("Missing or orphan skill")
    for key in skills:
        check(key, root / "skills")
    return agents, roles


def inventory():
    agents, roles = load()
    return {name: {**entry, "skills_by_role": {r: roles[r] for r in entry["roles"]}}
            for name, entry in agents.items()}


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2))
