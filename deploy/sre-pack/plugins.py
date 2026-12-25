"""Deftfolk's sre-core plugins: its own read-only state for the observer (/v1/deftfolk) and two gauges its
alert rules need. DEFTFOLK_DIR comes from the host job's environment (the collection's sre_extra_env)."""

import json
import os
from pathlib import Path


def _dir() -> Path:
    return Path(os.environ.get("DEFTFOLK_DIR") or Path.home() / ".deftfolk")


def state() -> dict:
    d = _dir()
    stop, pin, agents = d / "switch" / "stopped", d / "crew-current", d / "openshell" / "agents.json"
    return {
        "stop_switch": {"on": stop.is_file(), "since": stop.read_text().strip()[:40] if stop.is_file() else None},
        "crew_release": os.path.basename(os.readlink(pin)) if pin.is_symlink() else None,
        "sandboxed_agents": sorted(k for k, v in json.loads(agents.read_text()).items() if v == "sandbox") if agents.is_file() else [],
        "sre_disabled": (d / "sre" / "disabled").exists(),
    }


def register(r) -> None:
    r.collector("deftfolk", state)
    r.metric("stop_switch_on", lambda: 1 if state()["stop_switch"]["on"] else 0, "1 while the owner's stop switch is on")
    r.metric("crew_release_pinned", lambda: 1 if state()["crew_release"] else 0, "1 while a crew release is pinned")
