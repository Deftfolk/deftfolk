"""Deftfolk SRE remediation (docs/SRE-AUTONOMY.md, D-144), tested before any action is enabled: the catalog and code
ceilings, independent approval validation (a signed card re-verified with Mattermost, single use, expiring, the owner's
account ID only), idempotency and at-most-once execution, evidence (audit log, outcomes metric), the guards (Alertmanager
confirmation, rate limits, loop breaker, switches, crew work in flight, postcondition), the bridge's propose_* frontend
tools, and every remediation playbook's check, verify and rollback against stub podman, hermes, temporal and launchctl.

Nothing here touches Podman, Mattermost, Alertmanager, GitHub or launchd: the actuator's I/O is a fake, and the playbook
runs use stubs in a scratch HOME."""
import datetime as dt
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SRE = ROOT / "deploy" / "sre"
ANSIBLE = ROOT / "deploy" / "ansible"
sys.path[:0] = [str(SRE / "bridge"), str(SRE / "actuator"), str(SRE / "observer"), str(ROOT / "deploy" / "bin"), str(Path(__file__).parent)]
import sre_actions as sa  # noqa: E402
import sre_actuator as act  # noqa: E402
import sre_bridge as br  # noqa: E402
import sre_observer as obs  # noqa: E402
import deftfolk_ansible as da  # noqa: E402
from test_ansible import ANSIBLE_PLAYBOOK, need  # noqa: E402

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

OWNER, OTHER, BOT, CHANNEL = "o" * 26, "x" * 26, "b" * 26, "c" * 26
KEY = "k" * 64
TOKEN = "actuator-bot-token-" + "t" * 20
T0 = dt.datetime(2026, 12, 24, 3, 0, tzinfo=dt.timezone.utc)
PACK = {"profiles": {"pm": {"jobs": [{"name": "feedback", "schedule": "x"}, {"name": "welcome", "repeat": 1}]}}}


def ms(t: dt.datetime) -> int:
    return int(t.timestamp() * 1000)


class FakeIO(act.IO):
    """Mattermost, Alertmanager, GitHub, podman and the playbook runner, in memory."""

    def __init__(self) -> None:
        self.t = T0
        self.posts: dict[str, dict] = {}
        self.reactions: dict[str, list] = {}
        self.alerts: list[dict] = []
        self.queued: list[dict] = []
        self.plays: list[tuple] = []
        self.play_rc = {True: 0, False: 0}
        self.on_play = None
        self.mm_down = False
        self.am_down = False
        self.workflows = [{"execution": {"workflowId": "office"}, "type": {"name": "OfficeWorkflow"}},
                          {"execution": {"workflowId": "delivery-o.r-7"}, "type": {"name": "DeliveryWorkflow"}}]
        self.cards = [{"id": "c12", "assignee": "researcher", "status": "running", "title": "Research: [x](http://evil) @all"},
                      {"id": "c13", "assignee": "pm", "status": "done", "title": "done"}]
        self.runs = {"workflow_runs": [{"path": ".github/workflows/engineer.lock.yml"}, {"path": ".github/workflows/ci.yml"}]}

    def now(self):
        return self.t

    def run(self, argv, timeout=120, input=None):
        out, rc = "", 0
        if argv[:3] == ["podman", "exec", act.BRIDGE_CONTAINER]:
            out, self.queued = json.dumps(self.queued), []
        elif "temporal" in argv and "list" in argv:
            out = "\n".join(json.dumps(w) for w in self.workflows)
        elif "kanban" in argv:
            out = json.dumps(self.cards)
        else:
            rc = 1
        return subprocess.CompletedProcess(argv, rc, out, "")

    def http(self, method, url, token="", body=None, timeout=15):
        import urllib.error
        if "/api/v2/alerts" in url:
            if self.am_down:
                raise urllib.error.URLError("down")
            return self.alerts
        if url.startswith("https://api.github.com/"):
            assert not token, "the actuator never sends a GitHub credential"
            return self.runs
        assert token == TOKEN, "Mattermost is only called with the actuator's own bot token"
        if self.mm_down:
            raise urllib.error.URLError("down")
        path = url.split("/api/v4", 1)[1]
        if path == "/users/me":
            return {"id": BOT}
        if method == "POST" and path == "/posts":
            pid = f"{len(self.posts) + 1:026d}"
            self.posts[pid] = {"id": pid, "user_id": BOT, "channel_id": body["channel_id"], "root_id": body.get("root_id", ""),
                               "message": body["message"], "props": body.get("props") or {}, "create_at": ms(self.t),
                               "edit_at": 0, "delete_at": 0}
            return self.posts[pid]
        m = re.fullmatch(r"/posts/([0-9a-z]+)/reactions", path)
        if m:
            return self.reactions.get(m.group(1), [])
        m = re.fullmatch(r"/posts/([0-9a-z]+)", path)
        if m:
            return self.posts.get(m.group(1))
        raise AssertionError(f"unexpected Mattermost call {method} {path}")

    def playbook(self, play, extra, check, env=None):
        self.plays.append((play, dict(extra), check))
        self.env = env
        if self.on_play:
            self.on_play(play, extra, check)
        return self.play_rc[check], f"PLAY RECAP localhost ok=3 changed={0 if check else 1} token {TOKEN}"

    # helpers
    def react(self, post_id, user=OWNER, emoji="white_check_mark", at=None):
        self.reactions.setdefault(post_id, []).append({"post_id": post_id, "user_id": user, "emoji_name": emoji,
                                                       "create_at": ms(at or self.t), "delete_at": 0})

    def fire(self, name="SearxngDown", fp="aaaaaaaaaaaaaaaa", since_min=10, **labels):
        self.alerts.append({"fingerprint": fp, "labels": {"alertname": name, **labels},
                            "startsAt": sa.stamp(self.t - dt.timedelta(minutes=since_min)), "status": {"state": "active"}})

    def cards_posted(self):
        return [p for p in self.posts.values() if p["props"].get(act.PROPOSAL_PROP)]

    def thread(self, root):
        return [p["message"] for p in self.posts.values() if p["root_id"] == root]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / "pack.json").write_text(json.dumps(PACK))
        self.io = FakeIO()
        self.cfg = act.load_config(self.dir, env={"CONNECTED_REPOS": "owner/app", "STOP_DIR": str(self.dir / "switch")})
        env = mock.patch.dict(os.environ, {"STOP_DIR": str(self.dir / "switch")})
        env.start()
        self.addCleanup(env.stop)
        self.a = self.actuator()

    def actuator(self, **cfg):
        c = act.load_config(self.dir, env={"CONNECTED_REPOS": "owner/app", **cfg})
        return act.Actuator(c, self.io, {"SRE_ACTUATOR_HMAC_KEY": KEY, "SRE_ACTUATOR_OWNER_ID": OWNER,
                                         "SRE_ACTUATOR_CHANNEL": CHANNEL, "SRE_ACTUATOR_MM_TOKEN": TOKEN}, pack=self.dir / "pack.json")

    def state(self):
        return act.load_state(self.a.state_path)

    def audit(self):
        return act.audit_records(self.a.cfg.state)

    def events(self):
        return [r["event"] for r in self.audit()]

    def propose(self, action="restart_container", target="searxng", human=True, **req):
        st = self.state()
        out = self.a.propose(st, {"action": action, "target": target, "reason": "search is down", **req}, human=human)
        act.save_state(self.a.state_path, st)
        return out

    def queue(self, action="restart_container", target="searxng", alertname="SearxngDown", fp="aaaaaaaaaaaaaaaa", tools_ok=2, **extra):
        self.io.queued.append({"action": action, "target": target, "reason": "killed at machine stop", "evidence": "deftfolk_inspect: exit 137",
                               "alertname": alertname, "fingerprint": fp, "tools_ok": tools_ok, **extra})

    def card(self):
        cards = self.io.cards_posted()
        self.assertEqual(len(cards), 1)
        return cards[0]

    def approve_and_run(self, action="restart_container", target="searxng"):
        verdict, pid = self.propose(action, target)
        self.assertEqual(verdict, "posted", pid)
        card = [c for c in self.io.cards_posted() if c["props"][act.PROPOSAL_PROP] == pid][0]
        self.io.t += dt.timedelta(minutes=1)
        self.io.react(card["id"])
        self.a.cycle()
        return pid, card


class Catalog(unittest.TestCase):
    def setUp(self):
        self.cat = sa.load_catalog(SRE / "actions.json")

    def write(self, mutate):
        cat = json.loads((SRE / "actions.json").read_text())
        mutate(cat)
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        self.addCleanup(os.unlink, f.name)
        f.write(json.dumps(cat))
        f.close()
        return Path(f.name)

    def test_catalog_matches_the_code_ceilings(self):
        self.assertEqual(set(self.cat["actions"]), set(sa.CEILING))
        plays = {a["playbook"] for a in self.cat["actions"].values()} - {None, "sre.yml"}
        self.assertEqual(plays, set(da.ACTION_PLAYS), "one playbook per state-changing action, each runnable by the actuator")
        for name, a in self.cat["actions"].items():
            self.assertTrue(a["summary"] and a["undo"], name)

    def test_the_catalog_can_only_narrow(self):
        refusals = [
            lambda c: c["actions"].update(delete_volume={"playbook": "actions/x.yml", "targets": {"x": {"level": "APPROVE"}}}),
            lambda c: c["actions"]["restart_container"]["targets"].update(postgres={"level": "APPROVE", "crew_work": True, "alerts": {}}),
            lambda c: c["actions"]["restart_pod"]["targets"].update({"deftfolk-openshell": {"level": "APPROVE", "crew_work": False, "alerts": {}}}),
            lambda c: c["actions"]["restart_container"].update(playbook="actions/other.yml"),
            lambda c: c["actions"]["rerun_ghaw"]["targets"]["*"].update(alerts={"WorkerDown": {}}),
            lambda c: c["actions"]["restart_container"]["targets"]["searxng"].update(candidate="NEVER-AUTO"),
            lambda c: c["actions"]["restart_container"]["targets"]["searxng"].update(alerts=["SearxngDown"]),
        ]
        for i, mutate in enumerate(refusals):
            with self.assertRaises(sa.PolicyError, msg=i):
                sa.load_catalog(self.write(mutate))
        narrowed = sa.load_catalog(self.write(lambda c: c["actions"].pop("cancel_workflow")))
        with self.assertRaises(sa.PolicyError):
            sa.validate(narrowed, "cancel_workflow", "delivery-o.r-1")

    def test_targets_are_validated(self):
        pack = Path(tempfile.mkdtemp()) / "p.json"
        pack.write_text(json.dumps(PACK))
        self.assertEqual(sa.validate(self.cat, "pause_cron", "pm/feedback", pack=pack), ("pause_cron", "pm/feedback"))
        for action, target in (("pause_cron", "pm/welcome"), ("pause_cron", "pm/../x"), ("resume_cron", "chief/feedback"),
                               ("cancel_workflow", "office"), ("cancel_workflow", "delivery-x;rm -rf /"),
                               ("restart_container", "postgres"), ("restart_container", "deftfolk-postgres"),
                               ("restart_pod", "deftfolk-openshell"), ("restart_volume", "x"), ("rerun_ghaw", "owner/app#12")):
            with self.assertRaises(sa.PolicyError, msg=(action, target)):
                sa.validate(self.cat, action, target, pack=pack)
        self.assertEqual(sa.validate(self.cat, "cancel_workflow", "delivery-owner.app-7"), ("cancel_workflow", "delivery-owner.app-7"))
        with self.assertRaises(sa.PolicyError):
            sa.validate(self.cat, "restart_container", "searxng", enabled={"restart_pod"})

    def test_frontend_tools_mirror_the_catalog(self):
        tools = {t["name"]: t for t in sa.frontend_tools(self.cat)}
        self.assertEqual(set(tools), {"propose_restart_container", "propose_restart_pod"}, "owner-only actions are not offered")
        for t in tools.values():
            self.assertEqual(t["mode"], "pause")
            params = t["parameters"]
            self.assertFalse(params["additionalProperties"])
            self.assertEqual(set(params["required"]), {"target", "reason", "evidence"})
            action = t["name"][len(sa.TOOL_PREFIX):]
            want = sorted(k for k, s in self.cat["actions"][action]["targets"].items() if s["alerts"])
            self.assertEqual(params["properties"]["target"]["enum"], want)
            self.assertIn("never run", t["description"].lower())
        self.assertEqual(tools["propose_restart_pod"]["parameters"]["properties"]["target"]["enum"], ["deftfolk", "deftfolk-sre"])

    def test_tool_requests_are_checked_like_their_schema(self):
        ok = sa.tool_request(self.cat, "propose_restart_container", {"target": "searxng", "reason": "r", "evidence": "e"})
        self.assertEqual((ok["action"], ok["target"]), ("restart_container", "searxng"))
        for name, args in (("propose_restart_container", {"target": "postgres", "reason": "r", "evidence": "e"}),
                           ("propose_restart_container", {"target": "searxng", "reason": "r", "evidence": "e", "level": "AUTO-NOTIFY"}),
                           ("propose_restart_observer", {"target": "sre-observer", "reason": "r", "evidence": "e"}),
                           ("propose_configure", {"target": "crew", "reason": "r", "evidence": "e"}),
                           ("restart_container", {"target": "searxng", "reason": "r", "evidence": "e"}),
                           ("propose_restart_container", {"target": "searxng", "reason": "", "evidence": "e"})):
            with self.assertRaises(sa.PolicyError, msg=(name, args)):
                sa.tool_request(self.cat, name, args)

    def test_alerts_must_carry_the_labels_the_target_needs(self):
        self.assertTrue(sa.alert_allows(self.cat, "restart_container", "searxng", {"alertname": "SearxngDown"}))
        self.assertTrue(sa.alert_allows(self.cat, "restart_container", "worker", {"alertname": "ContainerRestarting", "container": "deftfolk-worker"}))
        self.assertFalse(sa.alert_allows(self.cat, "restart_container", "searxng", {"alertname": "ContainerRestarting", "container": "deftfolk-worker"}))
        self.assertFalse(sa.alert_allows(self.cat, "restart_container", "searxng", {"alertname": "PostgresDown"}))
        self.assertFalse(sa.alert_allows(self.cat, "restart_pod", "deftfolk", {"alertname": "PostgresDown"}))

    def test_signature_covers_every_decided_field(self):
        p = sa.new_proposal(KEY.encode(), self.cat, "restart_container", "searxng", "r", {"kind": "owner"}, T0)
        self.assertTrue(sa.verify(KEY.encode(), p))
        self.assertEqual(sa.parse_ts(p["expires_at"]) - sa.parse_ts(p["created_at"]), dt.timedelta(minutes=30))
        for field, value in (("target", "hermes"), ("action", "restart_pod"), ("level", "AUTO-NOTIFY"), ("expires_at", "2027-01-01T00:00:00Z"),
                             ("trigger", {"kind": "alert"}), ("reason", "other")):
            self.assertFalse(sa.verify(KEY.encode(), {**p, field: value}), field)
        self.assertFalse(sa.verify(b"other-key", p))
        self.assertFalse(sa.verify(b"", p))


class Approval(Base):
    """Independent approval validation: the card is re-verified with Mattermost, used once, and expires."""

    def test_owner_card_then_approval_runs_once_in_dry_run(self):
        pid, card = self.approve_and_run()
        self.assertIn("restart container `deftfolk-searxng`", card["message"])
        self.assertIn(":white_check_mark:", card["message"])
        self.assertEqual(card["channel_id"], CHANNEL)
        self.assertEqual(self.io.plays, [("actions/restart_container.yml", {"action_target": "searxng", "action_id": pid}, True)],
                         "dry-run runs the playbook with --check only")
        self.assertEqual(self.state()["done"][pid]["status"], "dry-run")
        self.assertIn("dry-run", self.io.thread(card["id"])[-1])
        ev = self.events()
        self.assertLess(ev.index("started"), ev.index("dry-run"), "started is recorded before acting")
        started = next(r for r in self.audit() if r["event"] == "started")
        self.assertEqual(started["decided_by"], OWNER)

    def test_execute_mode_runs_check_then_apply(self):
        self.a = self.actuator(SRE_ACTUATOR_MODE="execute")
        pid, card = self.approve_and_run()
        self.assertEqual([c for _, _, c in self.io.plays], [True, False])
        self.assertEqual(self.state()["done"][pid]["status"], "executed")
        self.assertIn(":white_check_mark: **executed**", self.io.thread(card["id"])[-1])

    def test_a_failed_check_never_applies(self):
        self.a = self.actuator(SRE_ACTUATOR_MODE="execute")
        self.io.play_rc[True] = 2
        pid, _ = self.approve_and_run()
        self.assertEqual([c for _, _, c in self.io.plays], [True])
        self.assertEqual(self.state()["done"][pid]["status"], "failed")

    def test_idempotent_a_second_cycle_and_a_replayed_card_do_nothing(self):
        verdict, pid = self.propose()
        card = self.card()
        original = self.state()["open"][pid]
        self.io.react(card["id"])
        for _ in range(3):
            self.a.cycle()
        self.assertEqual(len(self.io.plays), 1, "an approval is used once")
        st = self.state()
        st["open"][pid] = original                          # the same signed card presented again
        st["open"]["act-0000000000000000"] = {**original, "proposal": {**original["proposal"], "id": "act-0000000000000000"}}
        act.save_state(self.a.state_path, st)
        self.a.cycle()
        self.assertEqual(len(self.io.plays), 1, "a replayed or relabelled card never runs")
        self.assertIn("replay-refused", self.events())
        self.assertEqual(self.state()["done"]["act-0000000000000000"]["status"], "refused", "a new id breaks the signature")

    def test_expired_card(self):
        self.propose()
        card = self.card()
        self.io.t += dt.timedelta(minutes=31)
        self.io.react(card["id"])                      # after expiry
        self.a.cycle()
        self.assertEqual(self.io.plays, [])
        self.assertEqual(list(self.state()["done"].values())[0]["status"], "refused")
        self.assertIn("30 minutes", self.io.thread(card["id"])[-1])

    def test_unanswered_card_expires_and_is_refused(self):
        self.propose()
        self.io.t += dt.timedelta(minutes=10)
        self.a.cycle()
        self.assertEqual(self.state()["done"], {}, "pending inside the window")
        self.io.t += dt.timedelta(minutes=21)
        self.a.cycle()
        self.assertEqual(list(self.state()["done"].values())[0]["status"], "refused")

    def test_approval_from_a_non_owner_never_counts(self):
        self.propose()
        card = self.card()
        self.io.react(card["id"], user=OTHER)
        self.io.react(card["id"], user=BOT)
        self.a.cycle()
        self.assertEqual(self.io.plays, [])
        self.assertEqual(self.state()["done"], {})
        self.io.t += dt.timedelta(minutes=31)
        self.a.cycle()
        self.assertEqual(self.io.plays, [])

    def test_wrong_emoji_and_deny(self):
        self.propose()
        card = self.card()
        self.io.react(card["id"], emoji="+1")
        self.a.cycle()
        self.assertEqual(self.state()["done"], {})
        self.io.react(card["id"], emoji="x")
        self.io.react(card["id"])
        self.a.cycle()
        self.assertEqual(self.io.plays, [], "a deny wins")
        self.assertIn("denied", self.io.thread(card["id"])[-1])

    def test_reaction_before_the_post_or_on_a_tampered_post_is_refused(self):
        self.propose()
        card = self.card()
        self.io.react(card["id"], at=T0 - dt.timedelta(minutes=5))
        self.a.cycle()
        self.assertEqual(self.state()["done"], {}, "a reaction older than the card does not count")
        for change, why in (({"edit_at": 1}, "edited"), ({"user_id": OTHER}, "bot"), ({"root_id": "r" * 26}, "top-level"),
                            ({"channel_id": OTHER}, "top-level"), ({"props": {}}, "id")):
            with self.subTest(change=change):
                saved = dict(self.io.posts[card["id"]])
                self.io.posts[card["id"]].update(change)
                d = self.a.decision(self.state()["open"][card["props"][act.PROPOSAL_PROP]]["proposal"], card["id"], self.io.t)
                self.assertEqual(d.state, "invalid")
                self.assertIn(why, d.why)
                self.io.posts[card["id"]] = saved

    def test_a_tampered_record_fails_its_signature(self):
        self.propose()
        card = self.card()
        st = self.state()
        pid = card["props"][act.PROPOSAL_PROP]
        st["open"][pid]["proposal"]["target"] = "hermes"
        act.save_state(self.a.state_path, st)
        self.io.react(card["id"])
        self.a.cycle()
        self.assertEqual(self.io.plays, [])
        self.assertIn("signature", self.io.thread(card["id"])[-1])

    def test_mattermost_down_waits_and_never_decides(self):
        self.propose()
        self.io.mm_down = True
        report = self.a.cycle()
        self.assertTrue(any("waiting" in r for r in report))
        self.assertEqual(self.state()["done"], {})


class Triggers(Base):
    """A non-human trigger: grounded, confirmed in Alertmanager, allowed by the catalog. Free model text never acts."""

    def test_bridge_proposal_with_a_firing_alert_posts_a_card(self):
        self.io.fire()
        self.queue()
        self.a.cycle()
        card = self.card()
        self.assertIn("alert `SearxngDown`", card["message"])
        self.assertIn("confirmed firing in Alertmanager", card["message"])
        self.assertIn("Evidence: deftfolk_inspect: exit 137", card["message"])

    def test_model_text_alert_with_no_alertmanager_match_is_refused(self):
        self.queue(alertname="SearxngDown", fp="bbbbbbbbbbbbbbbb")        # nothing firing at all
        self.io.fire(name="SearxngDown", fp="cccccccccccccccc")
        self.queue(alertname="SearxngDown", fp="dddddddddddddddd")        # something else fires, not this one
        self.a.cycle()
        self.assertEqual(self.io.cards_posted(), [])
        refusals = [p["message"] for p in self.io.posts.values() if "Not proposed" in p["message"]]
        self.assertEqual(len(refusals), 2)
        self.assertTrue(all("no firing alert" in m for m in refusals))

    def test_a_bridge_request_can_never_claim_to_be_the_owner(self):
        self.queue(alertname="", fp="", trigger="owner", kind="owner")
        self.a.cycle()
        self.assertEqual(self.io.cards_posted(), [])
        self.assertIn("proposal-refused", self.events())

    def test_alert_name_labels_age_and_grounding_are_all_checked(self):
        cases = [
            (dict(name="PostgresDown", fp="1111111111111111"), dict(alertname="PostgresDown", fp="1111111111111111"), "does not allow"),
            (dict(name="ContainerRestarting", fp="2222222222222222", container="deftfolk-worker"),
             dict(alertname="ContainerRestarting", fp="2222222222222222"), "does not allow"),
            (dict(name="SearxngDown", fp="3333333333333333", since_min=2), dict(fp="3333333333333333"), "less than 5 minutes"),
            (dict(name="WorkerDown", fp="4444444444444444"), dict(alertname="SearxngDown", fp="4444444444444444"), "not 'SearxngDown'"),
            (dict(name="SearxngDown", fp="5555555555555555"), dict(fp="5555555555555555", tools_ok=0), "not grounded"),
        ]
        for fire, req, why in cases:
            with self.subTest(why=why):
                self.io.alerts, self.io.posts = [], {}
                self.io.fire(**fire)
                self.queue(**req)
                self.a.cycle()
                self.assertEqual(self.io.cards_posted(), [])
                self.assertIn(why, self.audit()[-1]["detail"])

    def test_owner_only_actions_cannot_come_from_holmesgpt(self):
        self.io.fire(name="SreObserverDown", fp="6666666666666666")
        self.queue(action="restart_observer", target="sre-observer", alertname="SreObserverDown", fp="6666666666666666")
        self.a.cycle()
        self.assertEqual(self.io.cards_posted(), [])
        self.assertIn("only the owner", self.audit()[-1]["detail"])

    def test_alertmanager_down_refuses_a_non_human_trigger(self):
        self.io.am_down = True
        self.queue()
        self.a.cycle()
        self.assertEqual(self.io.cards_posted(), [])
        self.assertIn("could not confirm", self.audit()[-1]["detail"])

    def test_the_alert_must_still_fire_when_the_owner_approves(self):
        self.io.fire()
        self.queue()
        self.a.cycle()
        card = self.card()
        self.io.alerts = []
        self.io.react(card["id"])
        self.a.cycle()
        self.assertEqual(self.io.plays, [])
        self.assertIn("no longer firing", self.io.thread(card["id"])[-1])


class Limits(Base):
    def setUp(self):
        super().setUp()
        self.a = self.actuator(SRE_ACTUATOR_MODE="execute")

    def test_dry_runs_count_toward_no_limit(self):
        self.a = self.actuator()
        for target in ("searxng", "temporal-ui", "hermes", "worker"):
            self.approve_and_run(target=target)
        self.assertEqual(self.propose()[0], "posted", "nothing ran, so no limit is used up")
        self.assertEqual(len(self.io.plays), 4)

    def run_n(self, n, target="searxng"):
        for i in range(n):
            self.io.t += dt.timedelta(hours=7)
            self.approve_and_run(target=target)

    def test_rate_limit_per_target_and_per_day(self):
        self.approve_and_run()
        self.io.t += dt.timedelta(hours=1)
        verdict, why = self.propose()
        self.assertEqual(verdict, "refused")
        self.assertIn("already ran in the last 6 h", why)
        for target in ("temporal-ui", "hermes"):
            self.io.t += dt.timedelta(minutes=5)
            self.approve_and_run(target=target)
        self.io.t += dt.timedelta(minutes=5)
        verdict, why = self.propose(target="worker")
        self.assertEqual(verdict, "refused")
        self.assertIn("3 actions ran in the last 24 h", why)
        self.assertEqual(len([p for p in self.io.plays if not p[2]]), 3)

    def test_rate_limit_is_checked_again_at_execution(self):
        v1, p1 = self.propose(target="temporal-ui")
        v2, p2 = self.propose(target="hermes")
        v3, p3 = self.propose(target="worker")
        v4, p4 = self.propose(target="mattermost")
        self.assertEqual({v1, v2, v3, v4}, {"posted"})
        for c in self.io.cards_posted():
            self.io.react(c["id"])
        self.a.cycle()
        self.assertEqual(len([p for p in self.io.plays if not p[2]]), 3, "the fourth approved card is refused at execution time")
        self.assertEqual(sorted(r["status"] for r in self.state()["done"].values()), ["executed", "executed", "executed", "refused"])

    def test_config_can_only_narrow_the_ceilings(self):
        c = act.load_config(self.dir, env={"SRE_ACTUATOR_MAX_PER_DAY": "10", "SRE_ACTUATOR_TARGET_HOURS": "1",
                                           "SRE_ACTUATOR_CONFIRM_MINUTES": "0", "SRE_ACTUATOR_LOOP_MINUTES": "5",
                                           "SRE_ACTUATOR_MODE": "auto", "SRE_ACTUATOR_ACTIONS": "restart_container,format_disk"})
        self.assertEqual((c.max_per_day, c.target_hours, c.confirm_minutes, c.loop_minutes, c.mode, c.enabled),
                         (3, 6, 5, 60, "dry-run", {"restart_container"}))
        c = act.load_config(self.dir, env={"SRE_ACTUATOR_MAX_PER_DAY": "1", "SRE_ACTUATOR_TARGET_HOURS": "24", "SRE_ACTUATOR_MODE": "execute"})
        self.assertEqual((c.max_per_day, c.target_hours, c.mode), (1, 24, "execute"))
        (self.dir / "config.env").write_text("SRE_ACTUATOR_MAX_PER_DAY=0\nCONNECTED_REPOS='a/b c/d'\n")
        c = act.load_config(self.dir, env={})
        self.assertEqual((c.max_per_day, c.repos), (0, ["a/b", "c/d"]))

    def test_one_open_card_per_action_and_target(self):
        self.assertEqual(self.propose()[0], "posted")
        self.assertEqual(self.propose()[0], "duplicate")
        self.assertEqual(len(self.io.cards_posted()), 1)


class LoopBreaker(Base):
    def test_same_alert_after_an_execution_trips_the_breaker_until_the_owner_resets_it(self):
        self.a = self.actuator(SRE_ACTUATOR_MODE="execute")
        self.io.fire()
        self.queue()
        self.a.cycle()
        card = self.card()
        self.io.react(card["id"])
        self.a.cycle()
        self.assertEqual(len([p for p in self.io.plays if not p[2]]), 1)
        self.io.t += dt.timedelta(minutes=30)                 # the same alert comes back within the hour
        self.io.alerts = []
        self.io.fire(fp="eeeeeeeeeeeeeeee")
        self.queue(fp="eeeeeeeeeeeeeeee")
        self.a.cycle()
        self.assertIn("searxng", "".join(self.state()["breakers"]))
        self.assertTrue(any("Loop breaker tripped" in p["message"] for p in self.io.posts.values()))
        self.io.t += dt.timedelta(hours=7)                    # past the rate limit, still blocked
        self.assertEqual(self.propose()[0], "refused")
        self.assertIn("loop breaker", self.audit()[-1]["detail"])
        with mock.patch("sys.stdout"):
            act.main(["reset", "restart_container", "searxng"], act=self.a)
        self.assertEqual(self.state()["breakers"], {})
        self.assertIn("loop-breaker-reset", self.events())
        self.assertEqual(self.propose()[0], "posted")


class Switches(Base):
    def switch_files(self):
        return list(self.a.cfg.switches.values())

    def test_every_switch_refuses_everything_except_posting(self):
        for f in self.switch_files():
            with self.subTest(switch=f.name):
                self.io = FakeIO()
                self.a = self.actuator()
                self.a.state_path.unlink(missing_ok=True)
                (self.a.cfg.state / "audit.jsonl").unlink(missing_ok=True)
                verdict, pid = self.propose()                   # an open card from before the switch
                card = self.card()
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("on\n")
                self.assertEqual(self.propose(target="hermes")[0], "refused")
                self.io.fire()
                self.queue()
                self.io.react(card["id"])
                self.a.cycle()
                self.assertEqual(self.io.plays, [], "nothing runs while a switch is on")
                self.assertEqual(len(self.io.cards_posted()), 1, "no new card")
                self.assertIn("refused at execution time", self.io.thread(card["id"])[-1], "but it still posts")
                self.assertTrue(any("Not proposed" in p["message"] for p in self.io.posts.values()))
                f.unlink()

    def test_not_ready_without_its_own_credentials(self):
        a = act.Actuator(self.cfg, self.io, {"SRE_ACTUATOR_HMAC_KEY": KEY}, pack=self.dir / "pack.json")
        self.assertIn("sre-actuator bot", a.ready())
        self.assertEqual(a.propose({"open": {}, "done": {}, "breakers": {}, "watch": {}}, {"action": "restart_container", "target": "searxng"}, True)[0], "refused")
        a = act.Actuator(self.cfg, self.io, {}, pack=self.dir / "pack.json")
        self.assertIn("signing key", a.ready())

    def test_rerun_ghaw_is_never_executable(self):
        verdict, why = self.propose("rerun_ghaw", "owner/app#12345")
        self.assertEqual(verdict, "refused")
        self.assertIn("no GitHub credential", why)


class CrewWork(Base):
    def test_card_lists_crew_work_in_flight_for_what_the_crew_uses(self):
        self.propose(target="hermes")
        msg = self.card()["message"]
        self.assertIn("Would interrupt", msg)
        self.assertIn("Temporal workflows running: 2 (DeliveryWorkflow x1, OfficeWorkflow x1)", msg)
        self.assertIn("Hermes cards in progress: 1", msg)
        self.assertIn("c12 researcher", msg)
        self.assertNotIn("http://evil", msg, "card titles are untrusted text")
        self.assertNotIn("@all", msg)
        self.assertIn("gh-aw runs in progress: 1", msg)

    def test_no_crew_work_check_for_what_the_crew_does_not_use(self):
        self.propose(target="temporal-ui")
        self.assertIn("Crew work: not affected", self.card()["message"])

    def test_unknown_is_said_never_nothing(self):
        self.io.workflows = None
        self.io.run = lambda argv, timeout=120, input=None: subprocess.CompletedProcess(argv, 1, "", "")
        self.io.runs = None
        self.propose(target="worker")
        msg = self.card()["message"]
        self.assertIn("Temporal workflows: could not check", msg)
        self.assertIn("Hermes cards in progress: could not check", msg)
        (self.dir / "openshell").mkdir()
        (self.dir / "openshell" / "agents.json").write_text('{"hermes": "sandbox"}')
        self.assertIn("could not check (Hermes runs in its OpenShell sandbox)", "\n".join(self.a.crew_work()))

    def test_outcome_repeats_the_crew_work_at_execution(self):
        pid, card = self.approve_and_run(target="worker")
        self.assertIn("Crew work at the time", self.io.thread(card["id"])[-1])
        self.assertTrue(next(r for r in self.audit() if r["event"] == "started")["work"])


class Ledger(Base):
    def test_started_is_written_before_the_playbook_runs(self):
        seen = []
        self.io.on_play = lambda play, extra, check: seen.append(act.load_state(self.a.state_path)["done"][extra["action_id"]]["status"])
        self.approve_and_run()
        self.assertEqual(seen, ["started"])

    def test_a_crash_mid_action_is_interrupted_never_rerun(self):
        def boom(play, extra, check):
            raise RuntimeError("killed")
        self.io.on_play = boom
        pid, card = self.approve_and_run()
        self.assertEqual(self.state()["done"][pid]["status"], "failed", "an executor error is recorded, never retried")
        st = self.state()
        st["done"][pid]["status"] = "started"           # as if the job died after writing `started`
        act.save_state(self.a.state_path, st)
        self.io.on_play = None
        self.a.cycle()
        self.assertEqual(self.state()["done"][pid]["status"], "interrupted")
        self.assertEqual(len(self.io.plays), 1)
        self.assertIn("interrupted", self.events())

    def test_unreadable_ledger_stops_everything(self):
        self.a.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.a.state_path.write_text("{broken")
        self.io.fire()
        self.queue()
        with mock.patch.object(act, "log"):
            self.assertEqual(act.main([], act=self.a), 1)
        self.assertEqual((self.io.plays, self.io.cards_posted()), ([], []))


class Evidence(Base):
    def test_converge_sees_config_env_like_deftfolk_exports_it(self):
        (self.dir / "config.env").write_text("SRE_PROMETHEUS_PORT=29702\nlower=x\n")
        self.approve_and_run("converge_sre", "sre")
        self.assertEqual(self.io.plays[-1][:2], ("sre.yml", {"from_actuator": True}))
        self.assertEqual(self.io.env, {"SRE_PROMETHEUS_PORT": "29702"})

    def test_audit_and_outcome_metrics(self):
        self.a = self.actuator(SRE_ACTUATOR_MODE="execute")
        self.approve_and_run()
        self.io.t += dt.timedelta(hours=7)
        self.io.play_rc[False] = 2
        self.approve_and_run()
        m = self.a.metrics(self.io.t)
        outcomes = {(o["action"], o["level"], o["outcome"]): o["count"] for o in m["outcomes"]}
        self.assertEqual(outcomes, {("restart_container", "APPROVE", "executed"): 1, ("restart_container", "APPROVE", "failed"): 1})
        self.a.write_metrics()
        data = json.loads((self.a.cfg.state / "metrics.json").read_text())
        text = obs.View(obs.Fixtures({"fixtures": {"ps": [], "actions": data}})).metrics()
        self.assertIn('deftfolk_sre_action_outcomes_total{action="restart_container",level="APPROVE",outcome="failed"} 1', text)
        self.assertIn("deftfolk_sre_actuator_last_cycle_timestamp_seconds", text)
        for r in self.audit():
            self.assertIn("at", r)
        self.assertEqual((self.a.cfg.state / "audit.jsonl").stat().st_mode & 0o777, 0o600)

    def test_postcondition(self):
        self.a = self.actuator(SRE_ACTUATOR_MODE="execute")
        self.io.fire()
        self.queue()
        self.a.cycle()
        card = self.card()
        self.io.react(card["id"])
        self.a.cycle()
        self.io.t += dt.timedelta(minutes=5)
        self.a.cycle()
        self.assertNotIn("postcondition-failed", self.events(), "not before 10 minutes")
        self.io.t += dt.timedelta(minutes=6)
        self.a.cycle()
        self.assertIn("postcondition-failed", self.events())
        self.assertIn("Postcondition failed", self.io.thread(card["id"])[-1])
        self.assertEqual(self.state()["watch"], {})

    def test_postcondition_ok_when_the_alert_resolves(self):
        self.a = self.actuator(SRE_ACTUATOR_MODE="execute")
        self.io.fire()
        self.queue()
        self.a.cycle()
        self.io.react(self.card()["id"])
        self.a.cycle()
        self.io.alerts = []
        self.io.t += dt.timedelta(minutes=11)
        self.a.cycle()
        self.assertIn("postcondition-ok", self.events())

    def test_no_secret_is_ever_posted_logged_or_audited(self):
        self.a = self.actuator(SRE_ACTUATOR_MODE="execute")
        with mock.patch.object(sys, "stderr") as err:
            self.approve_and_run()
            logged = "".join(str(c) for c in err.write.call_args_list)
        everything = json.dumps(list(self.io.posts.values())) + (self.a.cfg.state / "audit.jsonl").read_text() + logged \
            + self.a.state_path.read_text()
        for secret in (KEY, TOKEN):
            self.assertNotIn(secret, everything)


class Bridge(unittest.TestCase):
    """The bridge offers the propose_* tools, checks every call, queues it, and never signs, posts a card or acts."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        for k, v in {"STATE": d / "state", "SRE_SWITCH": d / "sre-disabled", "STOP_SWITCH": d / "stopped"}.items():
            p = mock.patch.object(br, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.d = d
        self.cat = sa.load_catalog(SRE / "actions.json")
        self.alert = {"fingerprint": "abcdef0123456789", "labels": {"alertname": "SearxngDown", "severity": "warning"}}

    def stream(self, *rounds):
        """A fake HolmesGPT: each round is the list of SSE events of one request; records every request body."""
        self.bodies = []
        rounds = list(rounds)

        def send(body):
            self.bodies.append(json.loads(json.dumps(body)))
            yield from rounds.pop(0)
        return send

    TOOL = ("tool_calling_result", {"tool_name": "deftfolk_inspect", "result": {"status": "success"}})

    def pause(self, *calls):
        return ("approval_required", {"conversation_history": [{"role": "user", "content": "x"}], "pending_approvals": [],
                                      "pending_frontend_tool_calls": [{"tool_call_id": f"t{i}", "tool_name": n, "arguments": a}
                                                                       for i, (n, a) in enumerate(calls)]})

    END = ("ai_answer_end", {"analysis": "**Summary:** SearXNG was killed. I proposed a restart."})
    ARGS = {"target": "searxng", "reason": "killed at machine stop", "evidence": "exit 137"}

    def test_a_grounded_proposal_is_queued_and_holmes_resumes(self):
        q = []
        send = self.stream([self.TOOL, self.pause(("propose_restart_container", self.ARGS))], [self.END])
        run = br.investigate("p", self.alert, send=send, queue=q.append, cat=self.cat)
        self.assertEqual(run["outcome"], "ok")
        self.assertEqual([(p["action"], p["target"], p["status"]) for p in run["proposals"]], [("restart_container", "searxng", "queued")])
        self.assertEqual(q[0]["fingerprint"], "abcdef0123456789")
        self.assertEqual((q[0]["alertname"], q[0]["tools_ok"]), ("SearxngDown", 1))
        first, resume = self.bodies
        self.assertTrue(first["stream"])
        self.assertEqual({t["name"] for t in first["frontend_tools"]}, {"propose_restart_container", "propose_restart_pod"})
        self.assertEqual(resume["ask"], "")
        self.assertEqual(resume["conversation_history"], [{"role": "user", "content": "x"}])
        self.assertEqual(resume["frontend_tool_results"][0]["tool_call_id"], "t0")
        self.assertIn("QUEUED", resume["frontend_tool_results"][0]["result"])
        self.assertIn("Nothing has run", resume["frontend_tool_results"][0]["result"])

    def refused(self, *events, alert=None, calls=None):
        q = []
        calls = calls or [("propose_restart_container", self.ARGS)]
        send = self.stream([*events, self.pause(*calls)], [self.END])
        run = br.investigate("p", alert or self.alert, send=send, queue=q.append, cat=self.cat)
        self.assertEqual(q, [])
        return run, self.bodies[-1]["frontend_tool_results"]

    def test_ungrounded_wrong_alert_extra_and_switches_are_refused(self):
        run, res = self.refused()
        self.assertIn("not grounded", res[0]["result"])
        run, res = self.refused(self.TOOL, alert={"fingerprint": "f" * 16, "labels": {"alertname": "PostgresDown"}})
        self.assertIn("does not justify", res[0]["result"])
        run, res = self.refused(self.TOOL, calls=[("propose_restart_container", {**self.ARGS, "target": "postgres"})])
        self.assertIn("REFUSED", res[0]["result"])
        self.d.joinpath("stopped").write_text("x")
        run, res = self.refused(self.TOOL)
        self.assertIn("stop switch", res[0]["result"])
        self.d.joinpath("stopped").unlink()
        self.d.joinpath("sre-disabled").write_text("x")
        run, res = self.refused(self.TOOL)
        self.assertIn("kill switch", res[0]["result"])

    def test_one_proposal_per_investigation(self):
        q = []
        send = self.stream([self.TOOL, self.pause(("propose_restart_container", self.ARGS), ("propose_restart_pod", {**self.ARGS, "target": "deftfolk"}))],
                           [self.END])
        run = br.investigate("p", self.alert, send=send, queue=q.append, cat=self.cat)
        self.assertEqual(len(q), 1)
        self.assertEqual([p["status"] for p in run["proposals"]], ["queued", "refused"])

    def test_the_queue_is_bounded(self):
        for i in range(br.MAX_QUEUED + 5):
            br.queue_proposal({"action": "restart_container", "target": "searxng", "n": i})
        taken = br.take_proposals()
        self.assertEqual(len(taken), br.MAX_QUEUED)
        self.assertEqual(taken[-1]["n"], br.MAX_QUEUED + 4, "the newest are kept")

    def test_queue_take_and_sse(self):
        br.queue_proposal({"action": "restart_container", "target": "searxng"})
        br.queue_proposal({"action": "restart_pod", "target": "deftfolk-sre"})
        self.assertEqual([p["action"] for p in br.take_proposals()], ["restart_container", "restart_pod"])
        self.assertEqual(br.take_proposals(), [], "taken once")
        events = list(br.sse_events([b"event: start_tool_calling\n", b'data: {"a": 1}\n', b"\n", b"event: ai_answer_end\n",
                                     b'data: {"analysis": "ok"}\n', b"\n"]))
        self.assertEqual(events, [("start_tool_calling", {"a": 1}), ("ai_answer_end", {"analysis": "ok"})])

    def test_no_catalog_falls_back_to_investigate_only(self):
        with mock.patch.object(br, "ask_holmes", return_value={"outcome": "ok", "proposals": []}) as ask:
            br.investigate("p", self.alert, send=self.stream(), cat={})
        ask.assert_called_once()

    def test_bridge_never_holds_the_actuators_credentials(self):
        src = (SRE / "bridge" / "sre_bridge.py").read_text()
        self.assertNotRegex(src, r"SRE_ACTUATOR|hmac\.new|sre_actions\.sign|sa\.sign|sa\.new_proposal")
        pod = (ANSIBLE / "roles" / "sre" / "templates" / "sre-pod.yaml.j2").read_text()
        secrets_doc = (ANSIBLE / "roles" / "sre" / "templates" / "sre-secrets.yaml.j2").read_text()
        self.assertNotIn("sre-actuator", pod)
        self.assertNotIn("ACTUATOR", secrets_doc)
        self.assertRegex(pod, r"actions-catalog, mountPath: /opt/sre/actions.json, readOnly: true")


class Code(unittest.TestCase):
    """Static guarantees of the actuator and the action playbooks."""
    src = (SRE / "actuator" / "sre_actuator.py").read_text()

    def test_actuator_holds_no_github_or_crew_credential(self):
        self.assertNotRegex(self.src, r"\bgh\b\s|GH_TOKEN|GITHUB_TOKEN|hermes-apps|\.pem|mattermost\.env|chief-of-staff")
        for argv in re.findall(r'\["(?:podman|launchctl|temporal)"[^\]]*\]', self.src):
            self.assertNotRegex(argv, r'"(rm|kill|volume|terminate|reset|rerun|stop|start|restart)"', argv)

    def test_actuator_runs_only_catalog_playbooks_through_the_pinned_ansible(self):
        self.assertIn("deftfolk_ansible.run_capture", self.src)
        self.assertNotIn("ansible-playbook", self.src)
        for a, c in sa.CEILING.items():
            self.assertTrue(c["playbook"] is None or c["playbook"] in da.PLAYS, a)

    @unittest.skipUnless(yaml, "PyYAML not installed (CI installs it)")
    def test_each_playbook_touches_only_its_targets_checks_first_and_rolls_back(self):
        allowed = set(sa.CONTAINERS.values())
        for name in da.ACTION_PLAYS:
            text = (ANSIBLE / name).read_text()
            if name.endswith("_cron.yml"):
                text += (ANSIBLE / "actions" / "tasks" / "cron_job.yml").read_text()
            header = text
            text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
            with self.subTest(play=name):
                self.assertIn("SRE actuator only", header)
                self.assertIn("stop_dir }}/stopped", text, "every playbook reads the stop switch")
                self.assertIn("not ansible_check_mode", text, "the change only happens outside --check")
                self.assertIn("rescue:", text, "every change has a verify-or-rollback block")
                self.assertNotRegex(text, r"\b(volume|network|secret)\b.{0,10}\brm\b|podman, (rm|kill|volume)|\brm -|terminate|reset\b|--force")
                for c in re.findall(r"\bdeftfolk-[a-z-]+", text):
                    self.assertTrue(c in allowed | {"deftfolk-sre", "deftfolk-hermes", "deftfolk-temporal-admin"} or c.startswith("deftfolk-sre"), c)
                self.assertNotRegex(text, r"deftfolk-(postgres|mm-db|mm-data|hermes-data|temporal-data|sre-data|openshell)")
                for exe in re.findall(r"podman, exec, (?:-u, \"10000\", -e, HERMES_HOME=/opt/data, )?([a-z-]+)", text):
                    self.assertIn(exe, {"deftfolk-hermes", "deftfolk-temporal-admin"})  # D-164: the Temporal CLI's container


# ── the remediation playbooks end to end against stubs: check, change, verify, rollback ─────────────────────────────────
STUB_PODMAN = r'''#!/usr/bin/env python3
# Stub podman for tests/test_sre_actions.py: containers, pods, Hermes jobs and Temporal workflows in a JSON file.
import json, os, sys
d = os.environ["STUB_STATE"]; path = os.path.join(d, "podman.json")
st = json.load(open(path))
fail = set(os.environ.get("STUB_FAIL", "").split(","))
a = sys.argv[1:]
open(os.path.join(d, "calls.log"), "a").write("podman " + " ".join(a) + "\n")
def save(): json.dump(st, open(path, "w"))
def fmt(x): return a[a.index("--format") + 1] if "--format" in a else ""
if a[:2] == ["container", "inspect"]:
    c = st["containers"].get(a[2])
    if c is None: sys.exit(125)
    print("true" if c == "running" else "false") if "Running" in fmt(a) else print(c); sys.exit(0)
if a[0] in ("restart", "start", "stop"):
    name = a[-1]
    if name not in st["containers"]: sys.exit(125)
    st["containers"][name] = "exited" if a[0] == "stop" or (a[0] == "restart" and "restart" in fail) else "running"
    save(); sys.exit(0)
if a[:2] == ["pod", "inspect"]:
    if a[2] not in st["pods"]: sys.exit(125)
    print(st["pods"][a[2]]); sys.exit(0)
if a[:2] == ["pod", "restart"] or a[:2] == ["pod", "start"]:
    st["pods"][a[2]] = "Exited" if (a[1] == "restart" and "pod" in fail) else "Running"
    if a[2] == "deftfolk" and st["pods"][a[2]] == "Running":
        for c in st["containers"]: st["containers"][c] = "running"
    save(); sys.exit(0)
if a[:1] == ["exec"]:
    rest = a[1:]
    while rest[0].startswith("-"): rest = rest[2:]
    box, cmd = rest[0], rest[1:]
    if box == "deftfolk-hermes" and cmd[:1] == ["hermes"]:
        profile, verb = cmd[2], cmd[4]
        jobs = st["jobs"].get(profile, {})
        if verb == "list":
            for name, j in jobs.items(): print(f"  {j['id']} [{j['state']}]\n    Name:      {name}\n    Schedule:  0 7 * * *")
            sys.exit(0)
        jid = cmd[5]
        for name, j in jobs.items():
            if j["id"] == jid:
                if verb not in fail: j["state"] = "paused" if verb == "pause" else "active"
        save(); sys.exit(0)
    if box == "deftfolk-temporal-admin" and cmd[:2] == ["temporal", "workflow"]:
        wid = cmd[cmd.index("--workflow-id") + 1]
        if wid not in st["workflows"]: sys.exit(1)
        if cmd[2] == "describe":
            print(json.dumps({"workflowExecutionInfo": {"status": "WORKFLOW_EXECUTION_STATUS_" + st["workflows"][wid]}})); sys.exit(0)
        if cmd[2] == "cancel":
            if "cancel" not in fail: st["workflows"][wid] = "CANCELED"
            save(); sys.exit(0)
sys.exit(f"stub podman: unexpected {a}")
'''
STUB_LAUNCHCTL = r'''#!/bin/sh
echo "launchctl $*" >> "$STUB_STATE/calls.log"
case "$1" in
  kickstart) case ",$STUB_FAIL," in *,kickstart,*) rm -f "$STUB_STATE/running" ;; *) touch "$STUB_STATE/running" ;; esac ;;
  print) [ -f "$STUB_STATE/running" ] && echo "state = running" ;;
  bootstrap) touch "$STUB_STATE/bootstrapped" ;;
  *) exit 1 ;;
esac
'''


@need(ANSIBLE_PLAYBOOK, "ansible-playbook")
class Playbooks(unittest.TestCase):
    """Each remediation playbook: --check changes nothing, apply changes and verifies, a second apply is idempotent where
    the action is, and a failed verification rolls back to the previous state and fails (the rollback test)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.home, self.df, self.state, self.bin = d / "home", d / "home" / ".deftfolk", d / "stub", d / "bin"
        for p in (self.df / "switch", self.state, self.bin, self.home / "Library" / "LaunchAgents"):
            p.mkdir(parents=True, exist_ok=True)
        (self.home / "Library" / "LaunchAgents" / "dev.deftfolk.sre-observer.plist").write_text("<plist/>")
        for name, text in (("podman", STUB_PODMAN.replace("/usr/bin/env python3", sys.executable)), ("launchctl", STUB_LAUNCHCTL)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(stat.S_IRWXU)
        self.write({"containers": {c: "running" for c in sa.CONTAINERS.values()} | {"deftfolk-searxng": "exited"},
                    "pods": {"deftfolk": "Running", "deftfolk-sre": "Running"},
                    "jobs": {"pm": {"feedback": {"id": "a1b2c3d4e5", "state": "active"}}},
                    "workflows": {"delivery-o.app-7": "RUNNING", "request-c9": "COMPLETED"}})

    def write(self, st):
        (self.state / "podman.json").write_text(json.dumps(st))

    def stub(self):
        return json.loads((self.state / "podman.json").read_text())

    def play(self, name, extra, *args, fail="", ok=True):
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home), "DEFTFOLK_DIR": str(self.df), "STUB_STATE": str(self.state),
               "STUB_FAIL": fail, "ANSIBLE_CONFIG": str(ANSIBLE / "ansible.cfg"), "ANSIBLE_NOCOLOR": "1", "PYTHONWARNINGS": "ignore",
               "LANG": "C.UTF-8", "ANSIBLE_LOCAL_TEMP": str(Path(self.tmp.name) / "atmp"), "ANSIBLE_HOME": str(Path(self.tmp.name) / "ahome")}
        r = subprocess.run([ANSIBLE_PLAYBOOK, name, "-e", json.dumps({"verify_retries": 2, "verify_delay": 0, **extra}), *args],
                           cwd=ANSIBLE, env=env, capture_output=True, text=True)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode == 0, ok, out[-3000:])
        m = re.search(r"localhost\s+: ok=\d+\s+changed=(\d+)", out)
        return int(m.group(1)) if m else -1, out

    def calls(self):
        f = self.state / "calls.log"
        return f.read_text() if f.exists() else ""

    def test_restart_container(self):
        before = self.stub()
        self.play("actions/restart_container.yml", {"action_target": "searxng"}, "--check")
        self.assertEqual(self.stub(), before, "--check changes nothing")
        self.assertNotIn("podman restart", self.calls())
        changed, _ = self.play("actions/restart_container.yml", {"action_target": "searxng"})
        self.assertEqual((changed, self.stub()["containers"]["deftfolk-searxng"]), (1, "running"))
        # rollback: the container does not come back after the restart -> started again, failed
        _, out = self.play("actions/restart_container.yml", {"action_target": "worker"}, fail="restart", ok=False)
        self.assertIn("podman start deftfolk-worker", self.calls())
        self.assertEqual(self.stub()["containers"]["deftfolk-worker"], "running")
        self.assertIn("did not run again", out)
        # refusals
        self.play("actions/restart_container.yml", {"action_target": "postgres"}, ok=False)
        (self.df / "switch" / "stopped").write_text("x")
        self.play("actions/restart_container.yml", {"action_target": "searxng"}, ok=False)
        self.assertNotIn("postgres", self.calls())

    def test_restart_container_hermes_in_its_sandbox_never_starts_the_container(self):
        (self.df / "openshell").mkdir()
        (self.df / "openshell" / "agents.json").write_text('{"hermes": "sandbox"}')
        cli = self.df / "openshell" / "os"
        cli.write_text(f'#!/bin/sh\necho "os $*" >> "{self.state}/calls.log"\n[ "$2" = get ] && echo "Phase: Ready"\nexit 0\n')
        cli.chmod(stat.S_IRWXU)
        st = self.stub()
        st["containers"]["deftfolk-hermes"] = "exited"
        self.write(st)
        self.play("actions/restart_container.yml", {"action_target": "hermes"})
        self.assertIn("os sandbox stop hermes\nos sandbox start hermes", self.calls())
        self.assertEqual(self.stub()["containers"]["deftfolk-hermes"], "exited")
        self.assertNotIn("podman restart", self.calls())

    def test_restart_pod_and_rollback(self):
        self.play("actions/restart_pod.yml", {"action_target": "deftfolk-sre"}, "--check")
        self.assertNotIn("pod restart", self.calls())
        self.play("actions/restart_pod.yml", {"action_target": "deftfolk"})
        self.assertIn("podman pod restart deftfolk", self.calls())
        _, out = self.play("actions/restart_pod.yml", {"action_target": "deftfolk-sre"}, fail="pod", ok=False)
        self.assertIn("podman pod start deftfolk-sre", self.calls())
        self.assertEqual(self.stub()["pods"]["deftfolk-sre"], "Running")
        self.play("actions/restart_pod.yml", {"action_target": "deftfolk-openshell"}, ok=False)

    def test_restart_pod_keeps_a_sandboxed_hermes_container_stopped(self):
        (self.df / "openshell").mkdir()
        (self.df / "openshell" / "agents.json").write_text('{"hermes": "sandbox"}')
        st = self.stub()
        st["pods"]["deftfolk"] = "Degraded"
        self.write(st)
        stub = (self.bin / "podman").read_text().replace('st["pods"][a[2]] = "Exited" if', 'st["pods"][a[2]] = "Exited" if')
        stub = stub.replace('if a[0] in ("restart", "start", "stop"):',
                            'if a[0] == "stop" and a[-1] == "deftfolk-hermes": st["pods"]["deftfolk"] = "Degraded"\nif a[0] in ("restart", "start", "stop"):')
        (self.bin / "podman").write_text(stub)
        self.play("actions/restart_pod.yml", {"action_target": "deftfolk"})
        self.assertEqual(self.stub()["containers"]["deftfolk-hermes"], "exited")

    def test_restart_observer_and_rollback(self):
        self.play("actions/restart_observer.yml", {"action_target": "sre-observer"}, "--check")
        self.assertNotIn("kickstart", self.calls())
        self.play("actions/restart_observer.yml", {"action_target": "sre-observer"})
        self.assertIn("launchctl kickstart -k gui/", self.calls())
        self.play("actions/restart_observer.yml", {"action_target": "sre-observer"}, fail="kickstart", ok=False)
        self.assertTrue((self.state / "bootstrapped").exists(), "rollback loads the job again")

    def test_configure_and_its_failure(self):
        cli = self.bin / "deftfolk"
        cli.write_text(f'#!/bin/sh\necho "deftfolk $*" >> "{self.state}/calls.log"\n[ -f "{self.state}/configure-fails" ] && exit 3\nexit 0\n')
        cli.chmod(stat.S_IRWXU)
        (self.df / "crew-current" / "crew" / "hermes").mkdir(parents=True)
        (self.df / "crew-current" / "crew" / "hermes" / "profiles.json").write_text("{}")
        extra = {"action_target": "crew", "deftfolk_cli": str(cli)}
        self.play("actions/configure.yml", extra, "--check")
        self.assertNotIn("deftfolk configure", self.calls())
        self.play("actions/configure.yml", extra)
        self.assertIn("deftfolk configure", self.calls())
        (self.state / "configure-fails").write_text("x")
        _, out = self.play("actions/configure.yml", extra, ok=False)
        self.assertIn("run `deftfolk configure` to see the error", out)
        (self.df / "switch" / "stopped").write_text("x")
        self.play("actions/configure.yml", extra, ok=False)

    def test_pause_and_resume_cron_idempotent_with_rollback(self):
        job = {"cron_profile": "pm", "cron_job": "feedback"}
        self.play("actions/pause_cron.yml", job, "--check")
        self.assertEqual(self.stub()["jobs"]["pm"]["feedback"]["state"], "active")
        changed, _ = self.play("actions/pause_cron.yml", job)
        self.assertEqual((changed > 0, self.stub()["jobs"]["pm"]["feedback"]["state"]), (True, "paused"))
        changed, _ = self.play("actions/pause_cron.yml", job)
        self.assertEqual(changed, 0, "already paused: nothing changes")
        changed, _ = self.play("actions/resume_cron.yml", job)
        self.assertEqual(self.stub()["jobs"]["pm"]["feedback"]["state"], "active")
        # rollback: the pause does not take -> resumed (its previous state), failed
        _, out = self.play("actions/pause_cron.yml", job, fail="pause", ok=False)
        self.assertIn("cron resume a1b2c3d4e5", self.calls())
        self.assertEqual(self.stub()["jobs"]["pm"]["feedback"]["state"], "active")
        self.assertIn("returned it to active", out)
        self.play("actions/pause_cron.yml", {"cron_profile": "pm", "cron_job": "missing"}, ok=False)

    def test_cancel_workflow_idempotent_and_never_undone(self):
        wf = {"workflow_id": "delivery-o.app-7"}
        self.play("actions/cancel_workflow.yml", wf, "--check")
        self.assertEqual(self.stub()["workflows"]["delivery-o.app-7"], "RUNNING")
        self.play("actions/cancel_workflow.yml", wf)
        self.assertEqual(self.stub()["workflows"]["delivery-o.app-7"], "CANCELED")
        changed, out = self.play("actions/cancel_workflow.yml", wf)
        self.assertEqual(changed, 0, "already ended: nothing to cancel")
        st = self.stub()
        st["workflows"]["delivery-o.app-7"] = "RUNNING"
        self.write(st)
        _, out = self.play("actions/cancel_workflow.yml", wf, fail="cancel", ok=False)
        self.assertIn("a cancel cannot be undone", out)
        self.assertNotRegex(self.calls(), r"terminate|reset")
        for bad in ("office", "delivery-x;rm", "reset-1"):
            self.play("actions/cancel_workflow.yml", {"workflow_id": bad}, ok=False)


if __name__ == "__main__":
    unittest.main()
