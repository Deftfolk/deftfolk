"""Outcomes of delegated work, computed from GitHub facts (`deftfolk outcomes`, docs/product.md success measures).

Pure: no I/O, no clock, no model. `deploy/bin/deftfolk_outcomes.py` reads GitHub and passes the facts in; tests pass
fixtures. Identities come from the caller (bot logins from crew/apps.json, the owner's login from the config), so this
module names no product or repository.

What counts, per connected repository, for issues whose first `agent:ready` label by the owner falls in the window:
- end state: `merged` (an agent pull request that closes the issue was merged), `stuck` (open and labelled
  needs:owner), `closed-unmerged` (closed without a merged agent pull request), otherwise `open`;
- owner edits: a commit on the merged pull request whose author is not a crew bot;
- owner interventions per merged item: owner comments (issue after approval, merged pull request), owner reviews other
  than an approval, owner commits, re-approvals (each further `agent:ready` label by the owner) and manual runs
  (an Engineer run for the issue started or re-run by the owner);
- times: approval to ready-to-merge (the Reviewer's first pass on the merged head) and approval to merge;
- automatic recoveries: fix or supersede runs for a merged item not started by the owner;
- independent review: a Reviewer review on the merged head, and whether it passed (D-101).

A repository whose facts could not be read is `unavailable` and makes every total unavailable: never a zero (D-122).
Titles are untrusted: they leave this module only JSON-quoted and truncated (audit A5).
"""
import json
import math
import re
import statistics
from datetime import datetime, timedelta, timezone

READY = "agent:ready"
NEEDS_OWNER = "needs:owner"
CLOSES = re.compile(r"(?i)\b(?:closes|fixes|resolves) #(\d+)\b")
RUN_NAME = re.compile(r"^Engineer #(\d+) (implement|fix|supersede) ?(\d*)$")
PASS_LINE = "Verdict: all criteria met"  # the Reviewer's explicit pass (D-101), as in delivery_state.verdict
AUTOMATION = {"github-actions[bot]"}  # commits written by a crew workflow's own git identity
UNAVAILABLE = "unavailable"


class FactsError(RuntimeError):
    """The facts handed in are malformed: report unavailable, never a partial figure."""


def bot_logins(apps, prefix="deftfolk-"):
    """Role -> GitHub App bot login, one App per persona (D-32). The Engineer and Reviewer must be present."""
    roles = {k: f"{prefix}{k}[bot]" for k in apps if not k.startswith("_")}
    missing = {"engineer", "reviewer"} - roles.keys()
    if missing:
        raise FactsError("crew/apps.json has no " + " or ".join(sorted(missing)))
    return roles


def quoted(text, n=70):
    return json.dumps(" ".join((text or "").split())[:n])


def ts(value):
    if not isinstance(value, str) or not value:
        raise FactsError("missing timestamp")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def login(obj):
    return ((obj or {}).get("login") or "") if isinstance(obj, dict) else ""


def actor(event):
    return login(event.get("actor")) or login(event.get("user"))


def verdict(body):
    lines = [line.strip().strip("*_`> ").strip() for line in (body or "").splitlines()]
    found = [line for line in lines if line.startswith("Verdict:")]
    return found[-1] if found else ""


def owner_approvals(timeline, owner):
    """Times the owner added agent:ready, oldest first. Only the owner's label approves (F2)."""
    return sorted(ts(e["created_at"]) for e in timeline
                  if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == READY and actor(e) == owner)


def in_cohort(issue, owner, start, end):
    first = owner_approvals(issue["timeline"], owner)[:1]
    return bool(first) and start <= first[0] <= end


def agent_prs(pulls, number, engineer):
    """The Engineer's `[agent]` pull requests whose body closes this issue (as delivery_state.agent_prs)."""
    return [p for p in pulls if login(p.get("user")) == engineer and (p.get("title") or "").startswith("[agent] ")
            and any(int(m) == int(number) for m in CLOSES.findall(p.get("body") or ""))]


def runs_for(runs, number):
    out = []
    for run in runs:
        m = RUN_NAME.fullmatch(run.get("display_title") or run.get("name") or "")
        if m and int(m[1]) == int(number):
            out.append((m[2], run))
    return out


def item(issue, pulls, details, runs, owner, bots):
    """One delegated issue's outcome. `details[pr]` holds the merged pull request's timeline and commits."""
    crew = set(bots.values()) | AUTOMATION
    approvals = owner_approvals(issue["timeline"], owner)
    approved = approvals[0]
    prs = agent_prs(pulls, issue["number"], bots["engineer"])
    merged = sorted((p for p in prs if p.get("merged_at")), key=lambda p: p["merged_at"])
    labels = {(lb or {}).get("name") for lb in issue.get("labels") or []}
    state = "merged" if merged else "closed-unmerged" if issue.get("state") == "closed" else \
        "stuck" if NEEDS_OWNER in labels else "open"
    out = {"issue": issue["number"], "title": quoted(issue.get("title")), "state": state,
           "approved_at": approved.strftime("%Y-%m-%dT%H:%M:%SZ"), "pr": None}
    own_runs = [(mode, r) for mode, r in runs_for(runs, issue["number"]) if ts(r["created_at"]) >= approved]
    manual = [r for _, r in own_runs if login(r.get("triggering_actor")) == owner or int(r.get("run_attempt") or 1) > 1]
    issue_comments = [e for e in issue["timeline"] if e.get("event") == "commented" and actor(e) == owner
                      and ts(e["created_at"]) >= approved]
    if not merged:
        out["interventions"] = {"comments": len(issue_comments), "reapprovals": len(approvals) - 1, "reruns": len(manual)}
        return out
    pr = merged[-1]
    facts = details.get(pr["number"])
    if not isinstance(facts, dict) or not isinstance(facts.get("timeline"), list) or not isinstance(facts.get("commits"), list):
        raise FactsError(f"no facts for merged pull request #{pr['number']}")
    head = (pr.get("head") or {}).get("sha") or ""
    if not head:
        raise FactsError(f"merged pull request #{pr['number']} has no head")
    authors = [login(c.get("author")) for c in facts["commits"]]
    owner_commits = sum(a == owner for a in authors)
    reviews = [e for e in facts["timeline"] if e.get("event") == "reviewed"]
    pr_comments = [e for e in facts["timeline"] if e.get("event") == "commented" and actor(e) == owner]
    owner_reviews = [e for e in reviews if actor(e) == owner and (e.get("state") or "").lower() != "approved"]
    on_head = [e for e in reviews if actor(e) == bots["reviewer"] and e.get("commit_id") == head]
    passes = sorted(ts(e["submitted_at"]) for e in on_head
                    if (e.get("state") or "").lower() == "commented" and verdict(e.get("body")) == PASS_LINE
                    and ts(e["submitted_at"]) >= approved)
    merged_at = ts(pr["merged_at"])
    recoveries = [r for mode, r in own_runs if mode in ("fix", "supersede") and r not in manual
                  and ts(r["created_at"]) <= merged_at]
    interventions = {"comments": len(issue_comments) + len(pr_comments) + len(owner_reviews), "commits": owner_commits,
                     "reapprovals": len(approvals) - 1, "reruns": len(manual)}
    interventions["total"] = sum(interventions.values())
    out.update(pr=pr["number"], merged_at=pr["merged_at"],
               owner_edits=any(a not in crew for a in authors), interventions=interventions,
               hours_to_merge=hours(merged_at - approved),
               hours_to_ready=hours(passes[0] - approved) if passes else None,
               recoveries=len(recoveries), reviewed_head=bool(on_head), passed_head=bool(passes))
    return out


def hours(delta):
    return round(delta.total_seconds() / 3600, 1)


def spread(values):
    """Median and p90 (nearest rank) of a list of hours; None when empty."""
    xs = sorted(values)
    if not xs:
        return {"n": 0, "median": None, "p90": None}
    return {"n": len(xs), "median": round(statistics.median(xs), 1), "p90": xs[math.ceil(0.9 * len(xs)) - 1]}


def share(count, of):
    return {"count": count, "of": of, "share": round(count / of, 2) if of else None}


def summarize(items):
    merged = [i for i in items if i["state"] == "merged"]
    states = {s: sum(i["state"] == s for i in items) for s in ("merged", "open", "stuck", "closed-unmerged")}
    totals = [i["interventions"]["total"] for i in merged]
    return {
        "delegated": len(items), "states": states,
        "merged_without_owner_edits": share(sum(not i["owner_edits"] for i in merged), len(merged)),
        "interventions_per_merged": {"mean": round(sum(totals) / len(totals), 2) if totals else None,
                                     "median": spread(totals)["median"],
                                     "without_any": share(sum(t == 0 for t in totals), len(totals)),
                                     **{k: sum(i["interventions"][k] for i in merged)
                                        for k in ("comments", "commits", "reapprovals", "reruns")}},
        "hours_to_ready": spread([i["hours_to_ready"] for i in merged if i["hours_to_ready"] is not None]),
        "hours_to_merge": spread([i["hours_to_merge"] for i in merged]),
        "recoveries": {"runs": sum(i["recoveries"] for i in merged),
                       "merged_after_recovery": sum(i["recoveries"] > 0 for i in merged)},
        "reviewed_on_merged_head": share(sum(i["reviewed_head"] for i in merged), len(merged)),
        "passed_on_merged_head": share(sum(i["passed_head"] for i in merged), len(merged)),
    }


def repository(facts, owner, bots, now, days):
    """One repository's report from its facts: {"repo", "items", "summary"}, or {"repo", "error"} when unreadable."""
    repo = facts.get("repo", "?")
    if facts.get("error"):
        return {"repo": repo, "error": str(facts["error"])}
    try:
        start = now - timedelta(days=days)
        cohort = sorted((i for i in facts["issues"] if "pull_request" not in i and in_cohort(i, owner, start, now)),
                        key=lambda i: i["number"])
        items = [item(i, facts["pulls"], facts["details"], facts["runs"], owner, bots) for i in cohort]
    except (FactsError, KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        return {"repo": repo, "error": f"malformed facts: {type(e).__name__}: {e}"}
    return {"repo": repo, "items": items, "summary": summarize(items)}


def report(repos, owner, bots, now, days):
    """Every repository, and totals across them. Any unavailable repository makes the totals unavailable."""
    results = [repository(f, owner, bots, now, days) for f in repos]
    failed = [r for r in results if "error" in r]
    total = UNAVAILABLE if failed or not results else summarize([i for r in results for i in r["items"]])
    return {"window_days": days, "until": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "owner": owner,
            "repositories": results, "total": total}


def needed(facts, owner, bots, now, days):
    """Merged agent pull requests in the window whose timeline and commits the reader must fetch."""
    start = now - timedelta(days=days)
    out = set()
    for i in facts["issues"]:
        if "pull_request" not in i and in_cohort(i, owner, start, now):
            out |= {p["number"] for p in agent_prs(facts["pulls"], i["number"], bots["engineer"]) if p.get("merged_at")}
    return sorted(out)


def fmt_share(s):
    return f"{s['count']}/{s['of']}" + (f" ({round(100 * s['share'])}%)" if s["share"] is not None else "")


def fmt_spread(s):
    return "none yet" if not s["n"] else f"median {s['median']} h, p90 {s['p90']} h (n={s['n']})"


def summary_lines(s):
    st = s["states"]
    ipm = s["interventions_per_merged"]
    return [
        f"delegated {s['delegated']}: merged {st['merged']}, open {st['open']}, stuck {st['stuck']}, "
        f"closed unmerged {st['closed-unmerged']}",
        f"merged without owner edits: {fmt_share(s['merged_without_owner_edits'])}",
        f"owner interventions per merged item: mean {ipm['mean'] if ipm['mean'] is not None else 'n/a'}, "
        f"none at all {fmt_share(ipm['without_any'])} (comments {ipm['comments']}, commits {ipm['commits']}, "
        f"re-approvals {ipm['reapprovals']}, manual runs {ipm['reruns']})",
        f"approval to ready-to-merge: {fmt_spread(s['hours_to_ready'])}",
        f"approval to merge: {fmt_spread(s['hours_to_merge'])}",
        f"automatic recoveries: {s['recoveries']['runs']} fix/supersede runs, "
        f"{s['recoveries']['merged_after_recovery']} merged items recovered",
        f"Reviewer verdict on the merged head: {fmt_share(s['reviewed_on_merged_head'])}, "
        f"passed {fmt_share(s['passed_on_merged_head'])}",
    ]


def render(rep):
    """Plain text. Titles appear only JSON-quoted; read failures say unavailable with the reason."""
    out = [f"Outcomes of delegated work, last {rep['window_days']} days to {rep['until']} "
           f"(issues approved by {rep['owner']} with {READY}; read from GitHub, no model)"]
    for r in rep["repositories"]:
        out.append("")
        out.append(r["repo"])
        if "error" in r:
            out.append(f"  {UNAVAILABLE}: {r['error']}")
            continue
        out += ["  " + line for line in summary_lines(r["summary"])]
        for i in r["items"]:
            if i["state"] != "merged":
                out.append(f"  - #{i['issue']} {i['state']}, approved {i['approved_at']}: {i['title']}")
    out.append("")
    out.append("All repositories")
    if rep["total"] == UNAVAILABLE:
        out.append(f"  {UNAVAILABLE}: " + ("a repository could not be read" if rep["repositories"]
                                          else "no repositories connected"))
    else:
        out += ["  " + line for line in summary_lines(rep["total"])]
    return "\n".join(out) + "\n"
