"""Build private, credential-free Hermes homes. Never relay chat messages."""
import argparse
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from .catalog import ORG
from .product import ROOT, read, read_plan
from .skills import executes

PIN = "a6a705983d77be85fa50121eb5f7768f4f6c321d"
DISABLED_TOOLSETS = ["browser", "computer_use", "cronjob", "debugging", "file", "kanban",
                     "memory", "terminal", "web"]


def template(plan):
    agents = plan["agents"]
    names = sorted({c for a in agents.values() for c in a["channels"]})
    return dict(url="", team_id="", owner_id="", provider="", model="",
                bots=dict.fromkeys(agents, ""), channels=dict.fromkeys(names, ""))


def validate(site, plan):
    spec = template(plan)
    if not isinstance(site, dict) or site.keys() != spec.keys():
        raise ValueError("Invalid site fields")
    for key in ("bots", "channels"):
        if not isinstance(site[key], dict) or site[key].keys() != spec[key].keys():
            raise ValueError("Missing or unexpected " + key)
    ids = [site["team_id"], site["owner_id"], *site["bots"].values(),
           *site["channels"].values()]
    if (not all(isinstance(v, str) and re.fullmatch("[a-z0-9]{26}", v) for v in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("Missing, duplicate or malformed Mattermost IDs")
    url = site["url"]
    if not isinstance(url, str) or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", url):
        raise ValueError("Use a bare HTTPS Mattermost origin")
    if urlsplit(url).port == 0:
        raise ValueError("Invalid port")
    for k in ("provider", "model"):
        if not isinstance(site[k], str) or not re.fullmatch(r"[\w./:-]+", site[k]):
            raise ValueError("Invalid " + k)


def checkout_home(plan):
    return ROOT / ".local" / plan["product"]


def render(site, dest, plan):
    validate(site, plan)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Choose a new release directory")
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stage = Path(tempfile.mkdtemp(dir=dest.parent))
    try:
        agents = plan["agents"]
        for name, a in agents.items():
            home = stage / name
            home.mkdir(mode=0o700)
            channels = ",".join(site["channels"][c] for c in a["channels"])
            env = dict(MATTERMOST_URL=site["url"], MATTERMOST_ALLOWED_USERS=site["owner_id"],
                       MATTERMOST_ALLOWED_CHANNELS=channels, MATTERMOST_REPLY_MODE="thread",
                       MATTERMOST_REQUIRE_MENTION="true", MATTERMOST_ALLOW_ALL_USERS="false",
                       MATTERMOST_ALLOW_BOTS="none", MATTERMOST_FREE_RESPONSE_CHANNELS="")
            (home / ".env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
            (home / ".env").chmod(0o600)
            cfg = {"model": {"provider": site["provider"], "default": site["model"]},
                   "skills": {"guard_agent_created": True, "inline_shell": False},
                   "agent": {"disabled_toolsets": DISABLED_TOOLSETS},
                   "platform_toolsets": {"mattermost": ["skills"]},
                   "known_plugin_toolsets": {"mattermost": DISABLED_TOOLSETS}}
            (home / "config.yaml").write_text(json.dumps(cfg, indent=2) + "\n")
            (home / "config.yaml").chmod(0o444)
            (home / "hermes.pin").write_text(PIN + "\n")
            (home / "hermes.pin").chmod(0o444)
            roles = a["skills_by_role"]
            instructions = [f"You are @{name}. {a['mission']}", "Report to " + a["manager"] + ".",
                            "Use the relevant specialist role below. Ask when scope is unclear.",
                            "Keep private conversations private. Never claim an action without evidence.",
                            "Return your result, evidence, blockers and next decision. Propose handoffs only."]
            if plan:
                instructions.insert(1, "Product objective: " + plan["objective"])
            for role, skills in roles.items():
                instructions.append(f"- {role}: " + ", ".join(skills))
            (home / "SOUL.md").write_text("\n".join(instructions) + "\n")
            (home / "SOUL.md").chmod(0o444)
            for skill in set().union(*roles.values()):
                spec = plan["shared_skill_requirements"].get(skill)
                if spec and executes(spec):
                    raise ValueError("Refusing to render an executing skill into a chat home")
                folder = home / "skills" / skill
                folder.mkdir(parents=True)
                target = folder / "SKILL.md"
                if skill in plan["local_skills"]:
                    target.write_text(plan["local_skills"][skill], encoding="utf-8")
                else:
                    shutil.copyfile(ORG / "skills" / skill / "SKILL.md", target)
                target.chmod(0o444)
            skill_root = home / "skills"
            for folder in skill_root.rglob("*"):
                if folder.is_dir():
                    folder.chmod(0o555)
            skill_root.chmod(0o555)
        stage.rename(dest)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("--release")
    args = parser.parse_args()
    plan = read_plan(args.manifest)
    base = checkout_home(plan)
    if args.release is None:
        print(json.dumps(template(plan), indent=2))
    else:
        if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]*", args.release):
            parser.error("Invalid release name")
        render(read(base / "site.json"), base / "releases" / args.release, plan)
