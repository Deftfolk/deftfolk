"""Offline compiler for trusted, reviewed product manifests. No runtime actions."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from .catalog import ORG, inventory
from .bindings import bind
from .skills import contract, executes

ROOT = ORG.parent


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate field: " + key)
        obj[key] = value
    return obj


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    require(isinstance(value, str) and value.strip() and value.isprintable(),
            "Expected one non-empty line of reviewed text")
    return value


def slug(value):
    require(re.fullmatch("[a-z][a-z0-9]*(?:-[a-z0-9]+)*", text(value)), "Invalid name")
    return value


def mapping(value):
    require(isinstance(value, dict), "Expected a mapping")
    for key in value:
        slug(key)
    return value


def names(items):
    require(isinstance(items, list) and items, "Expected a non-empty list")
    require(len({slug(i) for i in items}) == len(items), "Duplicate name")
    return items


SECRET = re.compile(
    r"(?i)(api[_-]?key|password|secret\s*[:=]|bearer\s+[a-z0-9]|ghp_[a-z0-9]|sk-[a-z0-9]{8,})")
DELEGATED = {"engineer", "reviewer", "platform"}


def workspace(value):
    require(isinstance(value, dict) and set(value) ==
            {"repository", "tracker", "telemetry", "budget", "forbidden"}, "Invalid workspace")
    repository = text(value["repository"])
    require(".." not in repository.split("/") and not repository.startswith("/"),
            "Workspace repository must be a relative path")
    for key in ("tracker", "telemetry"):
        require(re.fullmatch(r"[a-z][a-z0-9-]{0,47}/[a-z][a-z0-9-]{0,47}", value[key]),
                "Invalid " + key)
    require(type(value["budget"]) is int and value["budget"] >= 0, "Invalid budget")
    forbidden = value["forbidden"]
    require(isinstance(forbidden, list) and len(forbidden) == len(set(forbidden)),
            "Invalid forbidden list")
    for item in forbidden:
        slug(item)
    return dict(repository=repository, tracker=value["tracker"], telemetry=value["telemetry"],
                budget=value["budget"], forbidden=forbidden)


def reject_substrings(labels):
    ordered = sorted(set(labels), key=len)
    for index, left in enumerate(ordered):
        for right in ordered[index + 1:]:
            require(left not in right, "Qualified name is a substring of another: " + left)


def local_skills(specs, reserved):
    result = {}
    for key, spec in specs.items():
        require(key not in reserved and isinstance(spec, dict)
                and set(spec) == {"description", "steps"}, "Invalid or shadowed skill")
        description = json.dumps(text(spec["description"]), ensure_ascii=False)
        steps = spec["steps"]
        require(isinstance(steps, list) and steps, "Missing steps")
        body = "\n".join(f"{i}. {text(s)}" for i, s in enumerate(steps, 1))
        result[key] = f'---\nname: "{key}"\ndescription: {description}\n---\n\n{body}\n'
    return result


def compile_plan(data):
    policy = read(ROOT / "governance/policy.json")
    require(policy["tools"] == ["skills"] and policy["external_execution"] is False,
            "Unsupported execution policy")
    gated = policy["owner_gated_skills"]
    before = policy["owner_before_skill"]
    require(isinstance(gated, dict) and set(gated.values()) <= set(policy["owner_only"])
            and isinstance(before, list) and set(before) <= set(gated), "Unknown owner gate")
    required = {"apiVersion", "product", "objective", "workflows"}
    optional = {"specialists", "channels", "skills", "extensions", "add_roles", "providers",
                "workspace"}
    require(isinstance(data, dict) and required <= data.keys() <= required | optional,
            "Unknown or missing product fields")
    require(data["apiVersion"] == policy["contract"] == "deftfolk/v1", "Unsupported contract")
    product = slug(data["product"])
    objective = text(data["objective"])
    require(SECRET.search(objective) is None, "Objective contains a secret")
    bound = workspace(data["workspace"]) if "workspace" in data else None
    agents = inventory()
    core = set(agents)
    roles = {r for a in agents.values() for r in a["roles"]}
    shared = {s for a in agents.values() for group in a["skills_by_role"].values() for s in group}
    channels = {c for a in agents.values() for c in a["channels"]}
    local = local_skills(mapping(data.get("skills", {})), shared)
    require(all(SECRET.search(body) is None for body in local.values()),
            "Local skill contains a secret")
    used = set()
    for name, spec in mapping(data.get("specialists", {})).items():
        require(name not in core | {"owner"} and isinstance(spec, dict)
                and set(spec) == {"manager", "mission", "roles"}, "Invalid specialist")
        require(slug(spec["manager"]) in core, "Manager must be a core identity")
        assignments = mapping(spec["roles"])
        require(assignments and not roles.intersection(assignments), "Missing or shadowed role")
        roles.update(assignments)
        for items in assignments.values():
            require(set(names(items)) <= shared | local.keys(), "Unknown skill")
            used.update(items)
        agents[name] = dict(harness="hermes", manager=spec["manager"], mission=text(spec["mission"]),
                            channels=[], roles=list(assignments), skills_by_role=assignments)
    for assignee, additions in mapping(data.get("add_roles", {})).items():
        require(assignee in core and mapping(additions) and not roles.intersection(additions),
                "Expected new roles on an existing core identity")
        for key, items in additions.items():
            require(set(names(items)) <= local.keys(), "Additive roles require local skills")
            used.update(items)
            agents[assignee]["roles"].append(key)
            agents[assignee]["skills_by_role"][key] = items
        roles.update(additions)
    require(local.keys() <= used, "Unused local skill")
    for channel, members in mapping(data.get("channels", {})).items():
        require(channel not in channels | set(policy["service_channels"]), "Reserved channel")
        require(set(names(members)) <= agents.keys(), "Unknown channel member")
        for member in members:
            agents[member]["channels"].append(channel)

    def qualify(name):
        # Double hyphen separates product and local name even for compound slugs.
        result = product + "--" + slug(name)
        require(len(result) <= 48, "Qualified name exceeds local naming limit")
        return result

    catalog = read(ROOT / "workflows/catalog.json")
    selected = names(data["workflows"])
    require(set(selected) <= catalog.keys(), "Unknown core workflow")
    extra = mapping(data.get("extensions", {}))
    require(not catalog.keys() & extra.keys(), "Cannot replace a shared workflow")
    flows = {k: catalog[k] for k in selected} | extra
    active = set()
    compiled = {}
    for key, steps in flows.items():
        require(isinstance(steps, list) and len(steps) >= 2, "Incomplete workflow")
        compiled[key] = []
        for step in steps:
            require(isinstance(step, list) and len(step) == 3, "Expected assignee, skill, evidence")
            assignee, skill, evidence = step
            text(evidence)
            if assignee == "owner":
                require(skill == "decision", "Owner decisions only")
                actor = assignee
            else:
                require(slug(assignee) in agents, "Unknown step assignee")
                abilities = agents[assignee]["skills_by_role"].values()
                require(slug(skill) in set().union(*abilities), f"Missing skill {skill} for {assignee}")
                active.add(assignee)
                actor = qualify(assignee)
            compiled[key].append([actor, skill, evidence])
        if key in extra or key in {"delivery", "commercial", "incident"}:
            require(["owner", "decision"] in [s[:2] for s in steps], "Missing owner gate")
        if key in extra:
            require(steps[-1][:2] == ["owner", "decision"], "Proposals must end at owner")
        assignees = [step[0] for step in steps]
        skills_in = [step[1] for step in steps]
        if any(skill in gated for skill in skills_in):
            require("owner" in assignees, "Missing owner gate")
        for skill in before:
            if skill in skills_in:
                at = skills_in.index(skill)
                require(any(assignees[i] == "owner" for i in range(at)),
                        "Owner decision required before " + skill)
                require("reviewer" in assignees[at + 1:], "Recovery requires independent review")
        if "implementation" in skills_in:
            require("reviewer" in assignees and "owner" in assignees, "Missing independent review")
            actor = next(assignee for assignee, skill, _ in steps if skill == "implementation")
            require(assignees.index(actor) < assignees.index("reviewer") < assignees.index("owner"),
                    "Review required before release")
        if key in policy["independent_review"]:
            order = assignees
            require("reviewer" in order and "owner" in order, "Missing independent review")
            if key == "delivery":
                require(order.index("engineer") < order.index("reviewer") < order.index("owner"),
                        "Review required before release")

    # Include the reporting chain, never all organizational positions by default.
    for assignee in list(active):
        while agents[assignee]["manager"] != "owner":
            assignee = agents[assignee]["manager"]
            active.add(assignee)
    require(set(data.get("add_roles", {})) <= active, "Inactive role assignee")
    require(agents.keys() - core <= active, "Specialist needs a workflow assignment")
    for members in data.get("channels", {}).values():
        require(set(members) <= active, "Channel includes inactive identity")
    providers = mapping(data.get("providers", {}))
    for name in sorted(DELEGATED & active):
        require(name in providers, name + " requires a product-owned provider")
    for name in sorted(active):
        owned = {s for group in agents[name]["skills_by_role"].values() for s in group}
        if any(executes(contract(skill)) for skill in owned if skill in shared):
            require(name in providers, "Isolated skill requires a product-owned provider for " + name)
    require(not set(providers) & set(data.get("add_roles", {})), "Cannot render roles for external providers")
    for members in data.get("channels", {}).values():
        require(not set(members) & providers.keys(), "Product providers manage their own channel access")
    output = {}
    for key in sorted(active):
        agent = agents[key]
        require(agent["channels"] or key in providers, "Missing channel for " + key)
        agent["channels"] = [qualify(c) for c in agent["channels"]]
        if agent["manager"] != "owner":
            agent["manager"] = qualify(agent["manager"])
        output[qualify(key)] = agent
    reject_substrings(output)
    active_skills = {s for a in output.values() for group in a["skills_by_role"].values() for s in group}
    digests = {k: hashlib.sha256((ORG / "skills" / k / "SKILL.md").read_bytes()).hexdigest()
               for k in sorted(active_skills & shared)}
    requirements = {}
    for skill in sorted(active_skills & shared):
        spec = contract(skill)
        requirements[skill] = {k: spec[k] for k in ("version", "mode", "capability")}
    managed, external = bind(output, compiled, providers, qualify)
    local_digests = {key: hashlib.sha256(local[key].encode()).hexdigest() for key in sorted(local)}
    return dict(apiVersion=policy["contract"], product=product, objective=objective,
                shared_skill_digests=digests, shared_skill_requirements=requirements,
                local_skill_digests=local_digests, workspace=bound,
                workflows=compiled, agents=managed, product_providers=external, policy=policy, local_skills=local,
                service_only=[qualify(c) for c in policy["service_channels"]])


def read_plan(path):
    return compile_plan(read(path))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    print(json.dumps(read_plan(parser.parse_args().manifest), indent=2, sort_keys=True))
