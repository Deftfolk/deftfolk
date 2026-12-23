"""Read-only checks for one bot. No token arguments, redirects or message access."""
import argparse
import json
import os
from urllib.request import Request, build_opener, HTTPRedirectHandler
from .product import read, read_plan
from .deploy import checkout_home, validate

PRIVILEGED = {"system_admin", "system_manager", "system_user_manager", "team_admin"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify(site, name, get, plan):
    validate(site, plan)
    bot = site["bots"][name]
    me = get("users/me")
    roles = set(str(me.get("roles", "")).split())
    if (me.get("id") != bot or me.get("username") != name or me.get("is_bot") is not True
            or me.get("delete_at") != 0 or roles & PRIVILEGED):
        raise ValueError("Unexpected bot identity or permissions")
    agents = plan["agents"]
    required = set()
    for alias in agents[name]["channels"]:
        cid = site["channels"][alias]
        required.add(cid)
        channel = get("channels/" + cid)
        if (channel.get("name"), channel.get("id"), channel.get("team_id"),
                channel.get("delete_at")) != (alias, cid, site["team_id"], 0):
            raise ValueError("Channel mismatch")
        if channel.get("type") != "P":
            raise ValueError("Unexpected channel type")
        member = get(f"channels/{cid}/members/{bot}")
        if (member.get("user_id"), member.get("channel_id")) != (bot, cid):
            raise ValueError("Missing membership")
    listed = get(f"users/{bot}/channels")
    found = {item.get("id") for item in listed} if isinstance(listed, list) else None
    if found != required:
        raise ValueError("Unexpected channel membership")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("name")
    args = parser.parse_args()
    plan = read_plan(args.manifest)
    if args.name not in plan["agents"]:
        parser.error("Unknown bot")
    site = read(checkout_home(plan) / "site.json")
    validate(site, plan)
    token = os.environ["MATTERMOST_TOKEN"]
    if not token or site["url"] != os.environ["APPROVED_MATTERMOST_ORIGIN"]:
        raise ValueError("Missing credential or unapproved destination")
    opener = build_opener(NoRedirect())

    def get(path):
        req = Request(site["url"] + "/api/v4/" + path,
                      headers={"Authorization": "Bearer " + token})
        with opener.open(req, timeout=10) as reply:
            return json.loads(reply.read(1024 * 1024))

    verify(site, args.name, get, plan)
    print(args.name, "identity and required memberships verified")


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        raise SystemExit("Preflight failed: " + str(exc)) from None
    except Exception as exc:
        raise SystemExit("Preflight failed: " + type(exc).__name__) from None
