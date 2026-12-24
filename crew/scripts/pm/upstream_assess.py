"""Monitor for the `upstream-assess` job (D-131): the `Upstream: owner/repo` cards waiting in triage for Product, with
each project's read-only facts. See upstream_facts.py; this only selects its --assess mode."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstream_facts  # noqa: E402  (also puts crew/scripts/common on the path)

if __name__ == "__main__":
    upstream_facts.main(["--assess"])
    try:
        import spend
    except ImportError:
        print("SPEND HOLD pm unavailable")
    else:
        spend.print_hold("pm")  # D-128: a stable hold line, so the job wakes when the hold lifts
