"""Route a work item to a shared employee and record evidence. No product side effects."""
import argparse
import json

from .employees import PROFILES, profile
from .evidence import FIELDS, digest, parse_time
from .product import read_plan, require, workspace as bind_workspace


def envelope(plan, workflow, step, bound):
    bind_workspace(bound)
    steps = plan["workflows"].get(workflow, [])
    require(type(step) is int and 1 <= step <= len(steps), "Unknown workflow step")
    assignee, skill, evidence = steps[step - 1]
    shape = profile(assignee)
    provider = None
    external = plan["product_providers"].get(assignee)
    if external:
        provider = external["skills"].get(skill)
    action = plan["policy"]["owner_gated_skills"].get(skill)
    require(action not in bound["forbidden"], "Forbidden action")
    return dict(employee=assignee, harness=shape["harness"], tools=list(shape["tools"]),
                writes=shape["writes"], provider=provider, skill=skill, expected_evidence=evidence,
                repository=bound["repository"], telemetry=bound["telemetry"], executed=False,
                side_effects="blocked")


def reduce(plan, state, event, bound, now):
    bind_workspace(bound)
    require(isinstance(event, dict) and set(FIELDS) <= set(event), "Incomplete evidence")
    require(isinstance(event["revision"], str) and event["revision"].strip(), "Invalid revision")
    require(isinstance(event["summary"], str) and event["summary"].strip(), "Invalid summary")
    require(isinstance(event["sources"], list) and event["sources"], "Invalid sources")
    require(type(event.get("owner_decision")) is bool, "Invalid owner decision")
    require(event["source"] in {"product-system", "chat"}, "Unknown evidence source")
    require(event["source"] != "chat", "Chat is not a decision")
    require(event["product"] == plan["product"], "Cross-product evidence")
    require(parse_time(event["expires"]) > parse_time(now), "Stale evidence")
    require(event["digest"] == digest(event), "Evidence digest mismatch")
    require(type(event["cost"]) is int and event["cost"] >= 0, "Invalid cost")
    steps = plan["workflows"].get(event["workflow"], [])
    step = event["step"]
    require(type(step) is int and 1 <= step <= len(steps), "Unknown workflow step")
    assignee, skill, _ = steps[step - 1]
    action = plan["policy"]["owner_gated_skills"].get(skill)
    require(action not in bound["forbidden"], "Forbidden action")
    if skill == "decision":
        require(event["owner_decision"] is True and event["source"] == "product-system",
                "Owner decisions are recorded in the product system")
    if state is None:
        state = dict(product=plan["product"], work_id=event["work_id"], workflow=event["workflow"],
                     spent=0, steps={}, status="open", side_effects="blocked")
    require(state["work_id"] == event["work_id"] and state["workflow"] == event["workflow"],
            "Evidence is for a different assignment")
    current = state["steps"].get(str(step))
    if current:
        require(current["digest"] == event["digest"], "Changed input invalidates the step")
        return state
    require(step == len(state["steps"]) + 1, "Out of order")
    require(state["spent"] + event["cost"] <= bound["budget"], "Budget exceeded")
    state["spent"] += event["cost"]
    state["steps"][str(step)] = dict(digest=event["digest"], revision=event["revision"],
                                     summary=event["summary"], source=event["source"], skill=skill,
                                     employee=assignee)
    state["status"] = "complete" if step == len(steps) else "open"
    state["side_effects"] = "blocked"
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    plan = read_plan(parser.parse_args().manifest)
    print(json.dumps(dict(product=plan["product"], executed=False, side_effects="blocked",
                          employees=sorted(PROFILES), managed=sorted(plan["agents"]),
                          workspace=plan["workspace"]), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
