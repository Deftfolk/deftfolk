"""Offline checks for a rendered release. A live site is never contacted from here."""
import json
from pathlib import Path

from .deploy import DISABLED_TOOLSETS, PIN


def inspect(release, plan):
    problems = []
    root = Path(release)
    for name in plan["agents"]:
        home = root / name
        if not home.is_dir():
            problems.append(name + " missing")
            continue
        cfg = json.loads((home / "config.yaml").read_text())
        if cfg.get("platform_toolsets", {}).get("mattermost") != ["skills"]:
            problems.append(name + " toolset")
        if cfg.get("skills") != {"guard_agent_created": True, "inline_shell": False}:
            problems.append(name + " skill guard")
        if "memory" in cfg:
            problems.append(name + " memory flag")
        if cfg.get("agent", {}).get("disabled_toolsets") != DISABLED_TOOLSETS:
            problems.append(name + " disabled toolsets")
        if cfg.get("known_plugin_toolsets", {}).get("mattermost") != DISABLED_TOOLSETS:
            problems.append(name + " plugin inventory")
        if (home / "hermes.pin").read_text().strip() != PIN:
            problems.append(name + " pin")
        if (home / "skills").stat().st_mode & 0o222:
            problems.append(name + " writable skills")
        for skill in home.glob("skills/*/SKILL.md"):
            if skill.parent.name in {"implementation", "restore"}:
                problems.append(name + " packaged " + skill.parent.name)
            if skill.stat().st_mode & 0o222:
                problems.append(name + " writable " + skill.parent.name)
        if list(home.rglob("challenges.json")):
            problems.append(name + " answer key")
    return problems


def live():
    return {"observed": False, "reason": "No isolated site was contacted"}
