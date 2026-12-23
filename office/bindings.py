"""Resolve product-owned work as references only. No dispatch or credentials."""
import re


def bind(agents, workflows, providers, qualify):
    required = {}
    for steps in workflows.values():
        for assignee, skill, _ in steps:
            if assignee != "owner":
                required.setdefault(assignee, set()).add(skill)

    external = {}
    for local, mapping in providers.items():
        assignee = qualify(local)
        if assignee not in required or not isinstance(mapping, dict) or set(mapping) != required[assignee]:
            raise ValueError(f"Bind every active skill exactly once for {local}")
        for ref in mapping.values():
            if not isinstance(ref, str) or not re.fullmatch(
                    r"[a-z][a-z0-9-]{0,47}/[a-z][a-z0-9-]{0,47}", ref):
                raise ValueError("Use a symbolic service/capability reference")
        external[assignee] = {"manager": agents[assignee]["manager"], "skills": dict(mapping),
                           "mission": agents[assignee]["mission"]}

    for assignee, skills in required.items():
        if "implementation" in skills and assignee not in external:
            raise ValueError("Implementation requires a product-owned provider")
    authors = set()
    reviewers = set()
    for steps in workflows.values():
        assignees = [assignee for assignee, _, _ in steps]
        skills = [skill for _, skill, _ in steps]
        if "implementation" in skills and qualify("reviewer") not in assignees:
            raise ValueError("Implementation requires independent review")
        local_authors = set()
        local_reviewers = set()
        for assignee, skill, _ in steps:
            if assignee not in external:
                continue
            service = external[assignee]["skills"][skill].split("/")[0]
            if skill == "implementation":
                authors.add(service)
                local_authors.add(service)
            if assignee == qualify("reviewer"):
                reviewers.add(service)
                local_reviewers.add(service)
        if local_authors & local_reviewers:
            raise ValueError("Implementation and review need distinct providers")
    if authors & reviewers:
        raise ValueError("Implementation and review need distinct providers")
    if not set(agents) - external.keys():
        raise ValueError("A gateway plan needs at least one managed identity")
    return {k: v for k, v in agents.items() if k not in external}, external
