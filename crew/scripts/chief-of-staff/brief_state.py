"""Facts for the Chief of staff's daily needs-you brief (S4, F6, D-104).

Prints every delivery in progress with its situation, read from the Temporal delivery workflows (D-124), then what
awaits the owner's decision on GitHub, the HQ issue to comment on, and spend per persona against the owner's caps
(D-128, F14). Read-only. As the brief job's pre-run script it ends with the spend gate: a held Chief of staff writes
no brief (the script-only spend job still tells the owner).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "common"))
import delivery_state as ds  # noqa: E402
import process_status  # noqa: E402

try:
    import spend  # noqa: E402  (crew/scripts/common, mounted beside this folder)
except ImportError:  # the shared meter is missing: spend is unavailable, and the gate holds
    spend = None

HQ_TITLE = "Deftfolk HQ"


def awaiting(repo):
    out = []
    for issue in ds.gh_pages(f"repos/{repo}/issues?state=open&per_page=100"):  # page two must not look like "none"
        if "pull_request" in issue:
            continue
        labels = {l["name"] for l in issue.get("labels", [])}
        if "needs:owner" in labels:
            out.append(f"  decide {issue['html_url']} {ds.quoted(issue['title'])} (needs:owner)")
        elif "triage:done" in labels and "agent:ready" not in labels:
            out.append(f"  approve {issue['html_url']} {ds.quoted(issue['title'])} (specified by the PM; add agent:ready to start)")
    return out


def hq_issue(repo):
    for issue in ds.gh_pages(f"repos/{repo}/issues?state=open&per_page=100&creator={os.environ.get('DEFTFOLK_OWNER', '')}"):
        if issue["title"] == HQ_TITLE and "pull_request" not in issue:
            return f"{repo}#{issue['number']}"
    return "none"


def spend_lines(now=None):
    if spend is None:
        return ["SPEND unavailable: the spend meter is not mounted; every persona is held until it is"]
    return spend.section(now)


def main():
    ds.TOKEN = ds.profile_token()
    print("DELIVERY")
    try:
        lines = [f"  {issue}: {situation}" for issue, situation in process_status.deliveries()]
        print("\n".join(lines) if lines else "  none in progress")
    except RuntimeError as e:
        print(f"  {e}\ntell-owner state-unavailable")
    repos = os.environ.get("DEFTFOLK_REPOS", "").split()
    if not repos:
        print("\n".join(spend_lines()))
        return
    print("AWAITING OWNER")
    try:
        lines = [line for repo in repos for line in awaiting(repo)]
        print("\n".join(lines) if lines else "  none")
        print(f"HQ {hq_issue(repos[0])}")
    except ds.READ_ERRORS as e:
        print(f"  cannot read: {e if isinstance(e, RuntimeError) else 'unexpected response (' + type(e).__name__ + ')'}")
        print("tell-owner state-unavailable")
    print("\n".join(spend_lines()))


def gate():
    """The last line for Hermes: {"wakeAgent": false} when the Chief of staff may not spend (D-128)."""
    if spend is None:
        print('{"wakeAgent": false}')
    else:
        spend.print_gate("chief-of-staff", quiet_when_allowed=True)


if __name__ == "__main__":
    main()
    gate()
