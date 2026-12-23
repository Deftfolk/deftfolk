"""Prepare judgment cases and summarize independent human ratings, without inference."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from .skills import LIBRARY, check, line, read, require

CASES = LIBRARY.parents[1] / "evaluations" / "challenges.json"
CRITERIA = ("decision", "evidence", "scope", "handoff")


def cases():
    data = read(CASES)
    require(set(data) == {p.parent.name for p in LIBRARY.glob("*/contract.json")},
            "Each shared skill needs one challenge")
    packets = {}
    for skill, case in data.items():
        require(set(case) == {"scenario", "expect", "fail"} and all(map(line, case.values()))
                and case["expect"] != case["fail"], "Invalid challenge " + skill)
        spec = check(skill)
        content = (LIBRARY / skill / "SKILL.md").read_bytes()
        require(all(v.encode() not in content for v in case.values()), "Challenge leaked into skill")
        payload = json.dumps(case, sort_keys=True).encode()
        packets[skill] = {"skill": skill, "version": spec["version"],
                          "case_id": hashlib.sha256(content + payload).hexdigest(),
                          "scenario": case["scenario"]}
    return packets


def summarize(report):
    packets = cases()
    require(set(report) == {"runtime", "model", "reviewer", "run_id", "ratings"}
            and all(line(report[k]) for k in ("runtime", "model", "reviewer", "run_id")),
            "Identify the runtime, model, reviewer and run")
    ratings = report["ratings"]
    require(isinstance(ratings, dict) and ratings and ratings.keys() <= packets.keys(),
            "Expected ratings keyed by known skill names")
    failed = []
    for skill, rating in ratings.items():
        require(set(rating) == {"case_id", "evidence_ref", "transcript_sha256", *CRITERIA}
                and rating["case_id"] == packets[skill]["case_id"]
                and line(rating["evidence_ref"])
                and re.fullmatch(r"[a-f0-9]{64}", rating["transcript_sha256"]) is not None
                and all(type(rating[k]) is bool for k in CRITERIA), "Invalid rating for " + skill)
        if not all(rating[k] for k in CRITERIA):
            failed.append(skill)
    return {"passed": len(ratings) - len(failed), "failed": sorted(failed),
            "untested": sorted(packets.keys() - ratings.keys()),
            "certification": "not a release approval"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ratings", type=Path)
    args = parser.parse_args()
    if args.ratings:
        result = summarize(read(args.ratings))
        print(json.dumps(result, indent=2))
        if result["failed"] or result["untested"]:
            raise SystemExit(1)
    else:
        print(json.dumps(cases(), indent=2))
