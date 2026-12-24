"""Spend alerts for #decisions (D-128, F14): a script-only scheduled job, so it costs no model call and still speaks
when the Chief of staff itself is over its cap and writes no brief.

It posts one plain sentence when a persona goes near a cap (warn), over a cap, or unavailable, and when it comes back
from over or unavailable. It remembers what it last said in the profile's own home; empty output posts nothing. The
text is fixed wording, persona names and numbers only.
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
try:
    import spend  # noqa: E402
except ImportError:
    spend = None

CONFIG_KEY = "_config"
LOUD = ("warn", "over", "unavailable")


def alerts(budgets, config_problem, seen, tz):
    """(lines to post, the new remembered state)."""
    lines, now_state = [], {}
    if config_problem:
        now_state[CONFIG_KEY] = config_problem
        if seen.get(CONFIG_KEY) != config_problem:
            lines.append(f"Spend: caps unavailable ({config_problem}). Every persona is held until it is fixed.")
        return lines, now_state
    if seen.get(CONFIG_KEY):
        lines.append("Spend: caps are readable again.")
    for b in budgets:
        now_state[b.persona] = b.state
        before = seen.get(b.persona, "ok")
        if b.state == before:
            continue
        if b.state in LOUD or before in ("over", "unavailable"):  # leaving warn for ok is not news
            lines.append(spend.alert_text(b, tz))
    return lines, now_state


def main(now=None):
    path = os.path.join(os.environ.get("HERMES_HOME") or "/tmp", "spend_alerts.json")
    try:
        seen = json.load(open(path, encoding="utf-8"))
        seen = seen if isinstance(seen, dict) else {}
    except (OSError, ValueError):
        seen = {}
    if spend is None:
        lines, state = alerts([], "the spend meter is not mounted", seen, None)
    else:
        now = now or datetime.now(timezone.utc)
        tz = spend.local_tz()
        try:
            spend.load_config(spend.default_paths()[0])
            problem = ""
        except RuntimeError as e:
            problem = str(e)
        lines, state = alerts([] if problem else spend.check_all(now, tz=tz), problem, seen, tz)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except OSError:
        pass
    if lines:
        print("\n".join(lines))


if __name__ == "__main__":
    main()
