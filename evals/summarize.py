"""Summarise promptfoo results in evals/out/*.json as pass rates per suite and model, plus failures."""
import json
import sys
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent / "out"


def rows(path):
    data = json.loads(path.read_text())
    results = data.get("results", {})
    results = results.get("results", results) if isinstance(results, dict) else results
    for r in results:
        provider = r.get("provider") or {}
        label = provider.get("label") or provider.get("id", "?").rsplit("/", 1)[-1]
        test = r.get("testCase") or {}
        name = test.get("description") or (test.get("vars") or {}).get("task", "")[:50]
        reason = (r.get("gradingResult") or {}).get("reason") or r.get("error") or ""
        yield label, name, bool(r.get("success")), reason


def main():
    files = sorted(OUT.glob("*.json"))
    if not files:
        sys.exit("no results in evals/out")
    table = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    failures = []
    for path in files:
        suite = path.stem
        for label, name, ok, reason in rows(path):
            cell = table[suite][label]
            cell[0] += ok
            cell[1] += 1
            if not ok:
                failures.append((suite, label, name, reason.replace("\n", " ")[:160]))
    models = sorted({m for s in table.values() for m in s})
    print("| Suite | " + " | ".join(models) + " |")
    print("|---|" + "---|" * len(models))
    for suite in sorted(table):
        cells = [f"{table[suite][m][0]}/{table[suite][m][1]}" if table[suite][m][1] else "-" for m in models]
        print(f"| {suite} | " + " | ".join(cells) + " |")
    totals = [sum(table[s][m][0] for s in table) for m in models]
    counts = [sum(table[s][m][1] for s in table) for m in models]
    print("| **total** | " + " | ".join(f"**{t}/{c}**" for t, c in zip(totals, counts)) + " |")
    if failures:
        print("\nFailures:")
        for suite, label, name, reason in failures:
            print(f"- {suite} · {label} · {name}: {reason}")


if __name__ == "__main__":
    main()
