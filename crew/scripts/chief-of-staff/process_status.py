"""Read-only view of the Temporal process layer (D-124) over the local server's HTTP API. Standard library only.

    process_status.py               every running delivery and its situation
    process_status.py request CARD  the progress ledger of one `Request:` card (step, owner persona, state, links)

The brief reuses `deliveries()` and `contributions()`. It never starts, signals or changes a workflow. The server listens on the pod's
localhost only (TEMPORAL_HTTP, default http://127.0.0.1:7243).
"""
import json
import os
import sys
import urllib.parse
import urllib.request

API = os.environ.get("TEMPORAL_HTTP", "http://127.0.0.1:7243")
NAMESPACE = "default"
TIMEOUT = 20


def http(path, query=None):
    url = f"{API}/api/v1/namespaces/{NAMESPACE}/{path}"
    data = json.dumps({"query": {"queryType": query}}).encode() if query else None
    req = urllib.request.Request(url, data=data, method="POST" if query else "GET", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read())
    except (OSError, ValueError) as e:  # URLError, HTTPError, timeouts and bad JSON: an outage, never "nothing running"
        raise RuntimeError(f"process layer unavailable: {type(e).__name__}") from None


MAX_PAGES = 50


def running(workflow_type):
    """Every running workflow of this type, every page: a later page must never look like "none"."""
    q = urllib.parse.quote(f'WorkflowType="{workflow_type}" AND ExecutionStatus="Running"')
    out, token = [], ""
    for _ in range(MAX_PAGES):
        body = http(f"workflows?query={q}" + (f"&nextPageToken={urllib.parse.quote(token, safe='')}" if token else ""))
        if not isinstance(body, dict) or not isinstance(body.get("executions", []), list):
            raise RuntimeError("process layer unavailable: unexpected list")
        out += [e["execution"]["workflowId"] for e in body.get("executions") or []]
        token = body.get("nextPageToken") or ""
        if not token:
            return sorted(out)
    raise RuntimeError("process layer unavailable: too many pages")


def query(workflow_id, name):
    result = http(f"workflows/{urllib.parse.quote(workflow_id, safe='')}/query/{name}", query=name).get("queryResult")
    if not isinstance(result, list) or not result:
        raise RuntimeError("process layer unavailable: no query result")
    return result[0]


def deliveries():
    """(issue, situation) for every running delivery, e.g. ("Org/app#7", "needs the owner: stuck test-failed")."""
    out = []
    for wid in running("DeliveryWorkflow"):
        repo, _, issue = wid.removeprefix("delivery-").rpartition("-")
        out.append((f"{repo.replace('.', '/', 1)}#{issue}", " ".join(str(query(wid, "situation")).split())[:120]))
    return out


def contributions():
    """D-132: every upstream pull request the office watches, as (upstream "owner/repo#N", url, situation, round),
    where `round` is the review round whose reminder is still running, i.e. the maintainers' feedback that waits on the
    owner's push (the ContributionWorkflow settles it when the owner pushes), else 0. Read from the running
    ContributionWorkflow and ReminderWorkflow ids and the `situation` query only; nothing upstream is read here."""
    reminders = running("ReminderWorkflow")
    out = []
    for wid in running("ContributionWorkflow"):
        repo, _, number = wid.removeprefix("contribution-").rpartition("-")
        prefix = "remind-contrib-" + wid.removeprefix("contribution-") + "-"
        rounds = [int(r[len(prefix):]) for r in reminders if r.startswith(prefix) and r[len(prefix):].isdigit()]
        upstream = repo.replace(".", "/", 1)
        out.append((f"{upstream}#{number}", f"https://github.com/{upstream}/pull/{number}",
                    " ".join(str(query(wid, "situation")).split())[:120], max(rounds, default=0)))
    return out


def ledger(card):
    """The rows of one request's ledger. The HTTP API turns empty lists into null, so links default to []."""
    return [{**row, "links": row.get("links") or []} for row in query(f"request-{card}", "ledger") or []]


def main(argv):
    try:
        if argv[:1] == ["request"] and len(argv) == 2:
            rows = ledger(argv[1])
            print("\n".join(f"{r['step']} | {r['owner']} | {r['state']} | {' '.join(r['links']) or '-'}" for r in rows)
                  or "no steps yet")
        else:
            print("\n".join(f"{issue}: {situation}" for issue, situation in deliveries()) or "no deliveries in progress")
    except RuntimeError as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
