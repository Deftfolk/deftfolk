import json
import tempfile
import unittest
from pathlib import Path
from office.catalog import load
from office.product import read_plan
from office.deploy import render, template, validate
from office.preflight import verify, NoRedirect


class Deployment(unittest.TestCase):
    def setUp(self):
        self.plan = read_plan("examples/altoguarda/product.json")
        s = self.site = template(self.plan)
        s.update(url="https://chat.example.org", owner_id="a"*26, team_id="b"*26,
                 provider="custom", model="model")
        for i, group in enumerate(("bots", "channels")):
            for n, key in enumerate(s[group]):
                s[group][key] = str(100*i+n).zfill(26)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "release"

    def test_inventory(self):
        agents, roles = load()
        self.assertEqual((len(agents), len(roles), len(set().union(*roles.values()))),
                         (8, 26, 40))
        self.assertEqual({a["harness"] for a in agents.values()}, {"hermes"})

    def test_isolation(self):
        render(self.site, self.dest, self.plan)
        for name, agent in self.plan["agents"].items():
            home = self.dest / name
            env = dict(line.split("=", 1) for line in (home/".env").read_text().splitlines())
            self.assertNotIn("MATTERMOST_TOKEN", env)
            self.assertEqual(env["MATTERMOST_ALLOWED_USERS"], self.site["owner_id"])
            self.assertEqual(env["MATTERMOST_ALLOWED_CHANNELS"].split(","),
                             [self.site["channels"][c] for c in agent["channels"]])
            self.assertEqual(env["MATTERMOST_ALLOW_BOTS"], "none")
            self.assertEqual(env["MATTERMOST_REQUIRE_MENTION"], "true")
            self.assertEqual(env["MATTERMOST_REPLY_MODE"], "thread")
            cfg = json.loads((home/"config.yaml").read_text())
            self.assertNotIn("memory", cfg)
            self.assertEqual(cfg["skills"], {"guard_agent_created": True, "inline_shell": False})
            self.assertIn("terminal", cfg["agent"]["disabled_toolsets"])
            self.assertEqual(cfg["platform_toolsets"]["mattermost"], ["skills"])
            self.assertEqual((home/"skills").stat().st_mode & 0o222, 0)
            self.assertEqual({p.parent.name for p in home.glob("skills/*/SKILL.md")},
                             set().union(*agent["skills_by_role"].values()))
            self.assertEqual(home.stat().st_mode & 0o077, 0)
        from office.deploy import checkout_home
        from office.product import ROOT
        from office.qualify import inspect, live
        self.assertEqual(inspect(self.dest, self.plan), [])
        self.assertFalse(live()["observed"])
        self.assertEqual(checkout_home(self.plan), ROOT / ".local" / "altoguarda")

    def test_existing_release(self):
        render(self.site, self.dest, self.plan)
        with self.assertRaises(FileExistsError):
            render(self.site, self.dest, self.plan)

    def test_origin(self):
        for url in ("http://chat", "https://x@y", "https://chat?x", "https://x\nKEY=x"):
            with self.assertRaises(ValueError):
                validate(dict(self.site, url=url), self.plan)

    def test_duplicate(self):
        self.site["bots"]["altoguarda--cto"] = self.site["owner_id"]
        with self.assertRaises(ValueError):
            render(self.site, self.dest, self.plan)
        self.assertFalse(self.dest.exists())

    def test_missing_channel(self):
        del self.site["channels"]["altoguarda--engineering"]
        with self.assertRaises(ValueError):
            validate(self.site, self.plan)

    def test_bot_api(self):
        self.assertIsNone(NoRedirect().redirect_request())
        for name, agent in self.plan["agents"].items():
            bot = self.site["bots"][name]
            data = {"users/me": dict(id=bot, username=name, is_bot=True, delete_at=0)}
            for alias in agent["channels"]:
                cid = self.site["channels"][alias]
                data["channels/"+cid] = dict(id=cid, name=alias, type="P", delete_at=0,
                                              team_id=self.site["team_id"])
                member = f"channels/{cid}/members/{bot}"
                data[member] = dict(user_id=bot, channel_id=cid)
            data[f"users/{bot}/channels"] = [data["channels/"+self.site["channels"][alias]]
                                             for alias in agent["channels"]]
            verify(self.site, name, data.__getitem__, self.plan)
            data["users/me"]["roles"] = "team_admin"
            with self.assertRaisesRegex(ValueError, "identity"):
                verify(self.site, name, data.__getitem__, self.plan)
            data["users/me"]["roles"] = ""
            extra = dict(id="c"*26, name="extra")
            data[f"users/{bot}/channels"] = data[f"users/{bot}/channels"] + [extra]
            with self.assertRaisesRegex(ValueError, "membership"):
                verify(self.site, name, data.__getitem__, self.plan)
            data[f"users/{bot}/channels"].pop()
            data[member] = {}
            with self.assertRaises(ValueError):
                verify(self.site, name, data.__getitem__, self.plan)
            data["users/me"]["is_bot"] = False
            with self.assertRaisesRegex(ValueError, "identity"):
                verify(self.site, name, data.__getitem__, self.plan)
