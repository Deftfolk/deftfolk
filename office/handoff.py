"""Prepare an offline proposal. No network, process dispatch or change authority."""
import argparse
import json
import re
from .product import read_plan, require


def propose(plan, workflow, step, work_id):
    require(isinstance(work_id, str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,79}", work_id),
            "Invalid work reference")
    steps = plan["workflows"].get(workflow, [])
    require(type(step) is int and 1 <= step <= len(steps), "Unknown workflow step")
    role, skill, evidence = steps[step - 1]
    service = plan["product_providers"].get(role)
    require(service and skill in service["skills"], "Only product-owned steps can be proposed")
    return dict(apiVersion=plan["apiVersion"], product=plan["product"], work_id=work_id,
                workflow=workflow, step=step, role=role, skill=skill, expected_evidence=evidence,
                provider=service["skills"][skill], revision=None, evidence_digest=None, expires=None,
                status="proposal", authorized=False, executed=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("workflow")
    parser.add_argument("step", type=int)
    parser.add_argument("work_id")
    args = parser.parse_args()
    print(json.dumps(propose(read_plan(args.manifest), args.workflow, args.step, args.work_id),
                     indent=2, sort_keys=True))
