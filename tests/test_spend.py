"""Hard spend caps (D-128, F7, F14): the meter, the GitHub backstop, the Hermes pre-run gate, the brief and the per-run
caps in the workflows. Offline: GitHub is a fake `gh`, Hermes is a temporary state.db, and nothing live is touched.
"""
import importlib.util
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CREW = ROOT / "crew"
sys.path.insert(0, str(CREW / "scripts/common"))
import spend  # noqa: E402


def load(name, path):
    s = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(s)
    s.loader.exec_module(module)
    return module


meter_cli = load("deftfolk_spend", ROOT / "deploy/bin/deftfolk_spend.py")
connect = load("deftfolk_connect_spend", ROOT / "deploy/bin/deftfolk_connect.py")

ROME = ZoneInfo("Europe/Rome")
LA = ZoneInfo("America/Los_Angeles")
M = "vendor/model-a"
PRICES = {M: {"input": 1, "cached": "0.1", "output": 4}}  # USD per million tokens
CAPS = {p: {"day": 10, "month": 100, "run": 4} for p in spend.PERSONAS}


def at(*args, tz=ROME):
    return datetime(*args, tzinfo=tz).timestamp()


def rec(persona, when, model=M, i=0, c=0, o=0):
    return {"persona": persona, "at": when, "model": model, "input": i, "cached": c, "output": o}


def hermes_hook(text):
    """Hermes's wake gate (cron/scheduler_prompt.py `_parse_wake_gate`): the agent is skipped only when the last
    non-empty stdout line is JSON with wakeAgent false."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return True
    try:
        gate = json.loads(lines[-1].strip())
    except ValueError:
        return True
    return not isinstance(gate, dict) or gate.get("wakeAgent", True) is not False


class Instance:
    """A temporary instance: config/ with prices and caps, a Hermes profiles folder and a gh-aw ledger."""

    def __init__(self, caps=None, prices=None, spend_cfg=True):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.config, self.profiles, self.ledger = self.root / "config", self.root / "profiles", self.root / "github.json"
        self.config.mkdir()
        self.profiles.mkdir()
        (self.config / "models.json").write_text(json.dumps({"coordinator_model": M, "builder_model": M,
                                                            "prices_usd_per_mtok": PRICES if prices is None else prices}))
        if spend_cfg:
            (self.config / "spend.json").write_text(json.dumps({"warn_ratio": 0.8, "caps_usd": caps or CAPS}))

    def sessions(self, persona, rows):
        d = self.profiles / persona
        d.mkdir(exist_ok=True)
        con = sqlite3.connect(d / "state.db")
        con.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, model TEXT, started_at REAL NOT NULL, "
                    "input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0, cache_read_tokens INTEGER DEFAULT 0)")
        for n, (model, started, i, o, c) in enumerate(rows):
            con.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?)", (f"s{n}", model, started, i, o, c))
        con.commit()
        con.close()

    def write_ledger(self, now, records=(), unavailable=None, age=0):
        self.ledger.write_text(json.dumps({"generated_at": now.timestamp() - age, "records": list(records),
                                           "unavailable": unavailable or {}, "unmetered": {}}))

    def paths(self):
        return {"config_dir": str(self.config), "profiles_dir": str(self.profiles), "ledger_path": str(self.ledger)}

    def env(self):
        return {"DEFTFOLK_CONFIG_DIR": str(self.config), "DEFTFOLK_HERMES_PROFILES": str(self.profiles),
                "DEFTFOLK_SPEND_LEDGER": str(self.ledger), "DEFTFOLK_TIMEZONE": "Europe/Rome"}

    def close(self):
        self._tmp.cleanup()


class Meter(unittest.TestCase):
    def test_cost_is_tokens_times_price_per_million(self):
        r = rec("pm", 0, i=2_000_000, c=1_000_000, o=500_000)
        self.assertEqual(spend.record_cost(r, PRICES), Decimal("2") + Decimal("0.1") + Decimal("2"))
        self.assertEqual(spend.record_cost(rec("pm", 0, model="openai/" + M, o=1_000_000), PRICES), Decimal(4))
        self.assertEqual(spend.record_cost(rec("pm", 0, model="model-a", o=1_000_000), PRICES), Decimal(4),
                         "the usage may name the model without its vendor prefix")

    def test_day_window_follows_the_owners_timezone(self):
        now = datetime(2026, 12, 23, 10, 0, tzinfo=ROME)
        records = [rec("pm", at(2026, 12, 22, 23, 59, 59), o=1_000_000),  # yesterday in Rome: 4 USD
                   rec("pm", at(2026, 12, 23, 0, 0), o=2_000_000),  # today from midnight: 8 USD
                   rec("pm", at(2026, 12, 23, 23, 59), o=3_000_000),  # 12 USD
                   rec("pm", at(2026, 12, 24, 0, 0), o=4_000_000)]  # tomorrow: 16 USD
        self.assertEqual(spend.spend("pm", "day", records, PRICES, now, ROME)["usd"], Decimal(20))
        self.assertEqual(spend.spend("pm", "month", records, PRICES, now, ROME)["usd"], Decimal(40))
        # the same instants seen from Los Angeles (nine hours behind) fall into other days
        la_now = datetime(2026, 12, 22, 16, 0, tzinfo=LA)
        self.assertEqual(spend.spend("pm", "day", records, PRICES, la_now, LA)["usd"], Decimal(12))

    def test_month_window_and_year_end(self):
        now = datetime(2027, 1, 1, 0, 30, tzinfo=ROME)
        records = [rec("engineer", at(2026, 12, 31, 23, 59), o=1_000_000),
                   rec("engineer", at(2027, 1, 1, 0, 0), o=1_000_000)]
        self.assertEqual(spend.spend("engineer", "month", records, PRICES, now, ROME)["usd"], Decimal(4))
        start, end = spend.window_bounds("month", datetime(2026, 2, 10, tzinfo=ROME), ROME)
        self.assertEqual((start.day, end.month, end.day), (1, 3, 1))
        start, end = spend.window_bounds("day", datetime(2026, 3, 29, 12, tzinfo=ROME), ROME)  # DST day: 23 hours
        self.assertEqual(end.timestamp() - start.timestamp(), 23 * 3600)

    def test_other_personas_do_not_count(self):
        now = datetime(2026, 12, 23, 10, tzinfo=ROME)
        records = [rec("pm", at(2026, 12, 23, 9), o=1_000_000), rec("researcher", at(2026, 12, 23, 9), o=9_000_000)]
        self.assertEqual(spend.spend("pm", "day", records, PRICES, now, ROME)["usd"], Decimal(4))

    def test_unknown_price_is_unavailable_never_zero(self):
        now = datetime(2026, 12, 23, 10, tzinfo=ROME)
        records = [rec("pm", at(2026, 12, 23, 9), o=1_000_000), rec("pm", at(2026, 12, 23, 9), model="other/x", i=5)]
        s = spend.spend("pm", "day", records, PRICES, now, ROME)
        self.assertIsNone(s["usd"])
        self.assertEqual(s["unpriced"], ["other/x"])
        b = spend.evaluate("pm", records, PRICES, CAPS, 0.8, now, ROME)
        self.assertEqual(b.state, "unavailable")
        self.assertIn("no price for other/x", b.reason)
        self.assertFalse(spend.allowed(b))
        for broken in ({M: {"input": 1, "output": 4}}, {M: {"input": 1, "cached": 0, "output": "x"}},
                       {M: {"input": -1, "cached": 0, "output": 1}}, {M: None}):
            with self.subTest(broken=broken):
                self.assertIsNone(spend.record_cost(rec("pm", 0, o=1), broken), "a partial price is no price")
        self.assertIsNone(spend.record_cost(rec("pm", 0, model=None, o=1), PRICES))
        self.assertEqual(spend.record_cost(rec("pm", 0, model="other/x"), PRICES), 0, "no tokens costs nothing")
        self.assertEqual(spend.record_cost(rec("pm", 0, o=10), {M: {"input": 0, "cached": 0, "output": 0}}), 0,
                         "an explicit zero price is the owner's choice")

    def test_states(self):
        now = datetime(2026, 12, 23, 10, tzinfo=ROME)
        today = at(2026, 12, 23, 9)

        def state(usd_today, caps=CAPS, records=None):
            records = records if records is not None else [rec("pm", today, o=int(usd_today * 250_000))]
            return spend.evaluate("pm", records, PRICES, caps, 0.8, now, ROME)
        self.assertEqual(state(0).state, "ok")
        self.assertEqual(state(7.99).state, "ok")
        self.assertEqual(state(8).state, "warn")
        b = state(10)
        self.assertEqual((b.state, b.reason), ("over", "over its day cap"))
        self.assertEqual(b.resets_at, datetime(2026, 12, 24, tzinfo=ROME))
        month_over = [rec("pm", at(2026, 12, 2, 9), o=25_000_000)]  # 100 USD earlier this month
        b = state(0, records=month_over)
        self.assertEqual((b.state, b.resets_at), ("over", datetime(2027, 1, 1, tzinfo=ROME)))
        self.assertEqual(state(1, caps={}).state, "unavailable", "no cap set is not unlimited")
        zero = {"pm": {"day": 0, "month": 0}}
        self.assertEqual(state(0, caps=zero).state, "over", "a zero cap holds the persona")
        mixed = month_over + [rec("pm", today, model="other/x", o=1)]
        self.assertEqual(state(0, records=mixed).state, "unavailable", "an unknown price hides the true total")
        b = spend.evaluate("pm", [], PRICES, CAPS, 0.8, now, ROME, problem="state.db unreadable")
        self.assertEqual((b.state, b.day.usd, b.month.usd), ("unavailable", None, None))


class Readers(unittest.TestCase):
    def setUp(self):
        self.inst = Instance()
        self.addCleanup(self.inst.close)
        self.now = datetime(2026, 12, 23, 10, tzinfo=ROME)

    def test_hermes_state_db_tokens(self):
        self.inst.sessions("pm", [(M, at(2026, 12, 23, 9), 1_000_000, 1_000_000, 1_000_000),
                                  (M, at(2026, 11, 30, 9), 9_000_000, 0, 0)])  # last month: not read
        b = spend.check_budget("pm", self.now, tz=ROME, **self.inst.paths())
        self.assertEqual((b.state, b.day.usd, b.month.usd), ("ok", Decimal("5.1"), Decimal("5.1")))
        self.assertEqual(spend.check_budget("marketing", self.now, tz=ROME, **self.inst.paths()).state, "ok",
                         "a profile that never ran a session spent nothing")

    def test_hermes_read_is_read_only(self):
        self.inst.sessions("pm", [(M, at(2026, 12, 23, 9), 1, 1, 1)])
        db = self.inst.profiles / "pm/state.db"
        before = db.read_bytes()
        spend.read_hermes(str(self.inst.profiles), "pm", 0)
        self.assertEqual(db.read_bytes(), before)

    def test_read_errors_report_unavailable(self):
        (self.inst.profiles / "pm").mkdir()
        (self.inst.profiles / "pm/state.db").write_text("not a database")
        b = spend.check_budget("pm", self.now, tz=ROME, **self.inst.paths())
        self.assertEqual(b.state, "unavailable")
        self.assertIn("state.db unreadable", b.reason)
        self.inst.write_ledger(self.now, age=3 * 3600)
        b = spend.check_budget("engineer", self.now, tz=ROME, **self.inst.paths())
        self.assertEqual(b.state, "unavailable")
        self.assertIn("minutes old", b.reason)
        self.inst.write_ledger(self.now, unavailable={"engineer": "gh api timed out after 60s"})
        b = spend.check_budget("engineer", self.now, tz=ROME, **self.inst.paths())
        self.assertEqual((b.state, b.reason), ("unavailable", "gh api timed out after 60s"))
        self.inst.ledger.write_text("{cut off")
        self.assertEqual(spend.check_budget("reviewer", self.now, tz=ROME, **self.inst.paths()).state, "unavailable")
        (self.inst.config / "spend.json").unlink()
        b = spend.check_budget("pm", self.now, tz=ROME, **self.inst.paths())
        self.assertEqual((b.state, b.reason), ("unavailable", "spend.json is missing"))

    def test_usage_artifact(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("agent_usage.json", json.dumps({"input_tokens": 1000, "output_tokens": 200, "cache_read_tokens": 50,
                                                       "primary_model": M}))
            z.writestr("detection/token_usage.jsonl", json.dumps({"model": "vendor/det", "input_tokens": 10}) + "\n\n")
        records = spend.usage_from_artifact(buf.getvalue(), "engineer", 123.0)
        self.assertEqual(records, [rec("engineer", 123.0, i=1000, c=50, o=200), rec("engineer", 123.0, "vendor/det", i=10)])
        # Live 2026-12-24: runs the gate refused never started the agent, so they carry no agent total.
        summed = self._zip({"agent/token_usage.jsonl": json.dumps({"model": M, "input_tokens": 7, "output_tokens": 3}) + "\n" +
                            json.dumps({"model": M, "input_tokens": 5}) + "\n"})
        self.assertEqual(spend.usage_from_artifact(summed, "engineer", 1.0),
                         [rec("engineer", 1.0, i=7, o=3), rec("engineer", 1.0, i=5)], "no total: sum the agent's requests")
        self.assertEqual(spend.usage_from_artifact(self._zip({"aw_info.json": "{}"}), "engineer", 1.0), [],
                         "the agent never started: it spent nothing")
        for bad in (b"not a zip", self._zip({"agent_usage.json": "{cut"}),
                    self._zip({"agent_usage.json": "[]"})):
            with self.subTest(bad=bad[:20]), self.assertRaises(RuntimeError):
                spend.usage_from_artifact(bad, "engineer", 0)

    @staticmethod
    def _zip(files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, text in files.items():
                z.writestr(name, text)
        return buf.getvalue()


class FakeGh:
    """Stands in for `gh`: run lists, artifacts, workflow state, enable and disable."""

    def __init__(self, runs=None, artifacts=None, fail=None):
        self.runs, self.artifacts, self.fail = runs or {}, artifacts or {}, fail
        self.state, self.calls = {}, []

    def __call__(self, args, binary=False):
        self.calls.append(args)
        if self.fail and any(self.fail in a for a in args):
            raise RuntimeError("gh api failed: HTTP 502")
        if args[0] == "workflow":
            self.state[(args[4], args[2])] = "active" if args[1] == "enable" else "disabled_manually"
            return ""
        path = args[-1]
        m = re.match(r"repos/(.+)/actions/workflows/([^/?]+)$", path)
        if m:
            return json.dumps({"state": self.state.get((m.group(1), m.group(2)), "active")})
        m = re.match(r"repos/(.+)/actions/workflows/([^/]+)/runs", path)
        if m:
            return json.dumps([{"workflow_runs": self.runs.get(m.group(2), [])}])
        m = re.match(r"repos/.+/actions/runs/(\d+)/artifacts", path)
        if m:
            return json.dumps([{"artifacts": [{"id": int(m.group(1)), "name": "usage"}] if int(m.group(1)) in self.artifacts else []}])
        m = re.match(r"repos/.+/actions/artifacts/(\d+)/zip", path)
        if m:
            return self.artifacts[int(m.group(1))]
        raise AssertionError(f"unexpected gh call {args}")


def usage_zip(output_tokens):
    return Readers._zip({"agent_usage.json": json.dumps({"output_tokens": output_tokens, "primary_model": M})})


def budget(persona, state, resets=None):
    f = spend.Figure(Decimal(1), Decimal(10))
    return spend.Budget(persona, state, f, f, "over its day cap" if state == "over" else "", resets)


class Backstop(unittest.TestCase):
    REPOS = ["Org/app", "Org/site"]

    def test_github_usage_is_read_per_run_and_cached(self):
        now = datetime(2026, 12, 23, 10, tzinfo=ROME)
        runs = {"engineer.lock.yml": [{"id": 1, "status": "completed", "created_at": "2026-12-23T08:00:00Z"},
                                      {"id": 2, "status": "completed", "created_at": "2026-12-22T08:00:00Z"},
                                      {"id": 3, "status": "in_progress", "created_at": "2026-12-23T08:30:00Z"}]}
        fake = FakeGh(runs, {1: usage_zip(1_000_000)})
        with mock.patch.object(meter_cli, "gh", fake):
            records, unavailable, unmetered, cache = meter_cli.read_github(["Org/app"], now, ROME, {})
        self.assertEqual(unavailable, {})
        self.assertEqual(unmetered, {"engineer": 1}, "a run without a usage artifact is counted, not hidden")
        self.assertEqual([r["output"] for r in records], [1_000_000])
        self.assertEqual(set(cache), {"Org/app#1", "Org/app#2"}, "a running run is read again once it finishes")
        fake2 = FakeGh(runs, {})
        with mock.patch.object(meter_cli, "gh", fake2):
            again, *_ = meter_cli.read_github(["Org/app"], now, ROME, cache)
        self.assertEqual(again, records)
        self.assertFalse([c for c in fake2.calls if "artifacts" in c[-1]], "finished runs come from the cache")

    def test_github_read_errors_report_unavailable(self):
        now = datetime(2026, 12, 23, 10, tzinfo=ROME)
        for fail in ("runs?", "/artifacts"):
            runs = {w: [{"id": 7, "status": "completed", "created_at": "2026-12-23T08:00:00Z"}] for w in spend.PERSONA_OF_WORKFLOW}
            with self.subTest(fail=fail), mock.patch.object(meter_cli, "gh", FakeGh(runs, {7: usage_zip(5)}, fail=fail)):
                records, unavailable, _, _ = meter_cli.read_github(["Org/app"], now, ROME, {})
                self.assertEqual(set(unavailable), set(spend.WORKFLOWS))
                self.assertEqual(records, [], "a partial read is not a total")
        with mock.patch.object(meter_cli.subprocess, "run", side_effect=subprocess.TimeoutExpired("gh", 60)):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                meter_cli.gh(["api", "x"])

    def test_over_cap_disables_in_every_repository(self):
        fake = FakeGh()
        resets = datetime(2026, 12, 24, tzinfo=ROME)
        with mock.patch.object(meter_cli, "gh", fake):
            held, lines, failed = meter_cli.enforce([budget("engineer", "over", resets), budget("reviewer", "ok")], {},
                                                    self.REPOS, ROME, sleep=lambda s: None, is_stopped=lambda: False)
        self.assertFalse(failed)
        self.assertEqual(fake.state, {("Org/app", "engineer.lock.yml"): "disabled_manually",
                                      ("Org/site", "engineer.lock.yml"): "disabled_manually"})
        self.assertEqual(held["engineer"]["workflow"], "engineer.lock.yml")
        self.assertIn("engineer: over its day cap; engineer.lock.yml disabled until 2026-12-24 00:00", lines)
        self.assertFalse([c for c in fake.calls if c[:2] == ["workflow", "enable"]])

    def test_failed_disable_is_loud(self):
        with mock.patch.object(meter_cli, "workflow_state", lambda r, w: "active"), \
                mock.patch.object(meter_cli, "gh", lambda *a, **k: ""):
            _, lines, failed = meter_cli.enforce([budget("engineer", "over", datetime(2026, 12, 24, tzinfo=ROME))], {},
                                                 ["Org/app"], ROME, sleep=lambda s: None, is_stopped=lambda: False)
        self.assertTrue(failed)
        self.assertIn("FAILED to disable engineer.lock.yml in Org/app", lines)

    def test_reset_re_enables_but_never_while_stopped(self):
        held = {"engineer": {"workflow": "engineer.lock.yml", "since": "x", "until": "y"}}
        fake = FakeGh()
        with mock.patch.object(meter_cli, "gh", fake):
            kept, lines, _ = meter_cli.enforce([budget("engineer", "ok")], dict(held), self.REPOS, ROME,
                                               sleep=lambda s: None, is_stopped=lambda: True)
        self.assertIn("engineer", kept)
        self.assertFalse([c for c in fake.calls if c[:2] == ["workflow", "enable"]], "a stopped office is never re-enabled")
        self.assertIn("stop switch is on", lines[0])
        with mock.patch.object(meter_cli, "gh", fake):
            kept, lines, _ = meter_cli.enforce([budget("engineer", "warn")], dict(held), self.REPOS, ROME,
                                               sleep=lambda s: None, is_stopped=lambda: False)
        self.assertEqual(kept, {})
        self.assertEqual(set(fake.state.values()), {"active"})

    def test_stop_during_re_enable_wins(self):
        held = {"engineer": {"workflow": "engineer.lock.yml", "since": "x", "until": "y"}}
        fake = FakeGh()
        checks = iter([False, True, True, True])  # the stop switch goes on right after the first enable
        with mock.patch.object(meter_cli, "gh", fake):
            kept, lines, _ = meter_cli.enforce([budget("engineer", "ok")], dict(held), self.REPOS, ROME,
                                               sleep=lambda s: None, is_stopped=lambda: next(checks))
        self.assertIn("engineer", kept)
        self.assertEqual(set(fake.state.values()), {"disabled_manually"})

    def test_unavailable_never_changes_a_hold(self):
        held = {"engineer": {"workflow": "engineer.lock.yml", "since": "x", "until": "y"}}
        fake = FakeGh()
        with mock.patch.object(meter_cli, "gh", fake):
            kept, _, _ = meter_cli.enforce([budget("engineer", "unavailable"), budget("reviewer", "unavailable")],
                                           dict(held), self.REPOS, ROME, sleep=lambda s: None, is_stopped=lambda: False)
        self.assertEqual(kept, held)
        self.assertEqual(fake.calls, [], "an unavailable figure neither disables nor re-enables")

    def test_held_command_and_resume_keep_the_hold(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / "spend").mkdir()
            (home / "spend/held.json").write_text(json.dumps({"engineer": {"workflow": "engineer.lock.yml"}}))
            (home / "config.env").write_text("HERMES_IMAGE=x\nCONNECTED_REPOS=Org/app\n")
            (home / "secrets").mkdir()
            bin_ = home / "bin"
            bin_.mkdir()
            (bin_ / "gh").write_text('#!/usr/bin/env bash\necho "gh $*" >> "$LOG"\n'
                                     'case "$*" in *actions/workflows/*) echo active ;; esac\n')
            (bin_ / "podman").write_text('#!/usr/bin/env bash\necho "podman $*" >> "$LOG"\n')
            (bin_ / "openssl").write_text("#!/usr/bin/env bash\necho 00\n")
            for f in bin_.iterdir():
                f.chmod(0o755)
            env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "DEFTFOLK_DIR": str(home), "LOG": str(home / "log"),
                   "DEFTFOLK_CREW_REF": "worktree"}
            out = subprocess.run([str(ROOT / "deploy/bin/deftfolk"), "resume"], capture_output=True, text=True, env=env)
            log = (home / "log").read_text()
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("engineer.lock.yml in Org/app stays disabled", out.stdout)
            self.assertNotIn("workflow enable engineer.lock.yml", log)
            self.assertIn("workflow enable reviewer.lock.yml", log)


class Gate(unittest.TestCase):
    def setUp(self):
        self.inst = Instance()
        self.addCleanup(self.inst.close)

    def gate(self, script, wake=True):
        """A PM job script's last lines (D-151: the job script gates itself; no Hermes monitor), run in a fresh
        interpreter against this instance's meter."""
        code = (f"import sys; sys.path.insert(0, {str(CREW / 'scripts/pm')!r}); import {script} as m; "
                f"m.spend_gate({wake!r})")
        env = {**os.environ, **self.inst.env()}
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)

    def run_script(self, path, extra_env=None):
        env = {**os.environ, **self.inst.env(), **(extra_env or {})}
        return subprocess.run([sys.executable, str(path)], capture_output=True, text=True, env=env, timeout=60)

    def test_pre_run_gate_output(self):
        scripts = ("feedback_state",)  # D-167: upstream_facts.py (the weekly scout) is gone
        for script in scripts:
            with self.subTest(script=script):
                out = self.gate(script)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertTrue(out.stdout.strip(), "allowed: non-empty, or Hermes would skip the agent anyway")
                self.assertTrue(hermes_hook(out.stdout))
                self.assertFalse(hermes_hook(self.gate(script, wake=False).stdout), "nothing to do: skipped")
        self.inst.sessions("pm", [(M, datetime.now(timezone.utc).timestamp(), 0, 3_000_000, 0)])  # 12 USD today
        for script in scripts:
            with self.subTest(script=script, held=True):
                out = self.gate(script)
                self.assertEqual(out.stdout.strip().splitlines()[-1], '{"wakeAgent": false}')
                self.assertFalse(hermes_hook(out.stdout))

    def test_gate_holds_when_spend_is_unavailable(self):
        (self.inst.config / "spend.json").unlink()
        self.assertFalse(hermes_hook(self.gate("feedback_state").stdout), "hard caps fail closed")
        self.inst.sessions("pm", [("unpriced/model", datetime.now(timezone.utc).timestamp(), 1, 1, 1)])
        (self.inst.config / "spend.json").write_text(json.dumps({"caps_usd": CAPS}))
        self.assertFalse(hermes_hook(self.gate("feedback_state").stdout))

    def test_monitor_hold_line_is_stable(self):
        self.inst.sessions("pm", [(M, datetime.now(timezone.utc).timestamp(), 0, 3_000_000, 0)])
        with mock.patch.dict(os.environ, self.inst.env()):
            out = io.StringIO()
            with redirect_stdout(out):
                spend.print_hold("pm")
                spend.print_hold("chief-of-staff")
        self.assertEqual(out.getvalue(), "SPEND HOLD pm over\n")

    def test_every_agent_job_is_gated(self):
        profiles = json.loads((CREW / "hermes/profiles.json").read_text())["profiles"]
        for name, spec in profiles.items():
            for job in spec.get("jobs", []):
                with self.subTest(job=f"{name}/{job['name']}"):
                    if job.get("no_agent"):
                        continue  # no model call, nothing to spend
                    script = ROOT / spec["scripts_dir"] / job["script"]
                    self.assertTrue(script.exists(), "an agent job needs a pre-run script to gate it")
                    text = script.read_text()
                    self.assertRegex(text, r'print_gate\("' + re.escape(name) + r'"', "the gate names the job's own persona")
                    tail = text.rsplit('if __name__ == "__main__":', 1)[1]
                    self.assertRegex(tail.strip().splitlines()[-1], r"(spend_gate\((main\(\))?\)|gate\(\)|spend\.print_gate)",
                                     "the gate prints last")
                    self.assertNotIn("monitor_script", job, "D-151: a Hermes monitor loses a failed run's change")

    def test_meter_is_mounted_beside_job_scripts(self):
        pod = (ROOT / "deploy/kube/deftfolk.yaml").read_text()
        profiles = json.loads((CREW / "hermes/profiles.json").read_text())["profiles"]
        for name, spec in profiles.items():
            if spec.get("jobs"):
                self.assertRegex(pod, re.escape(f"/opt/data/profiles/{name}/common") + r", readOnly: true")
        hermes = pod.split("    - name: hermes\n", 1)[1].split("\n    - name: ", 1)[0]
        worker = pod.split("    - name: worker\n", 1)[1].split("\n  volumes:", 1)[0]
        for container in (hermes, worker):
            for target in ("/run/deftfolk-config", "/run/deftfolk-spend"):
                self.assertRegex(container, re.escape(target) + r", readOnly: true", "the crew cannot raise its own caps")
        self.assertRegex(worker, r"crew-scripts, mountPath: /opt/deftfolk/scripts, readOnly: true",
                         "the worker's check_budget imports crew/scripts/common")
        self.assertIn("DEFTFOLK_TIMEZONE", worker)

    def test_script_jobs_end_with_the_gate(self):
        self.inst.sessions("chief-of-staff", [(M, datetime.now(timezone.utc).timestamp(), 0, 3_000_000, 0)])
        out = self.run_script(CREW / "scripts/chief-of-staff/brief_state.py", {"DEFTFOLK_REPOS": "", "GH_TOKEN": "x",
                                                                                 "PATH": "/nonexistent"})
        self.assertFalse(hermes_hook(out.stdout), out.stdout + out.stderr)
        self.assertIn("SPEND usd", out.stdout)


class Brief(unittest.TestCase):
    def setUp(self):
        self.inst = Instance()
        self.addCleanup(self.inst.close)
        self.now = datetime(2026, 12, 23, 10, tzinfo=ROME)

    def test_section(self):
        self.inst.write_ledger(self.now, [rec("engineer", at(2026, 12, 23, 9), o=2_750_000),  # 11 USD today: over
                                          rec("reviewer", at(2026, 12, 23, 9), o=2_000_000)])  # 8 USD: warn
        self.inst.sessions("pm", [("unpriced/model", at(2026, 12, 23, 9), 5, 5, 5)])
        lines = spend.section(self.now, ROME, **self.inst.paths())
        self.assertEqual(lines[0], "SPEND usd today-since=2026-12-23 month-since=2026-12-01 tz=Europe/Rome")
        self.assertIn("  spend persona=engineer today=11.00/10.00 month=11.00/100.00 state=over "
                      "reason=\"over its day cap\"", lines)
        self.assertIn("  spend persona=reviewer today=8.00/10.00 month=8.00/100.00 state=warn "
                      "reason=\"past 80% of its day cap\"", lines)
        self.assertIn("  spend persona=release today=0.00/10.00 month=0.00/100.00 state=ok", lines)
        self.assertIn("  spend persona=pm today=unavailable/10.00 month=unavailable/100.00 state=unavailable "
                      "reason=\"no price for unpriced/model\"", lines)
        self.assertEqual(lines[-1], "  spend-over persona=engineer window=day spent=11.00 cap=10.00 "
                                    "resets=2026-12-24 00:00 options=raise-cap,wait-reset,stop")
        self.assertEqual(len([line for line in lines if line.startswith("  spend persona=")]), len(spend.PERSONAS))

    def test_missing_config_is_one_unavailable_line(self):
        (self.inst.config / "spend.json").unlink()
        self.assertEqual(spend.section(self.now, ROME, **self.inst.paths()),
                         ["SPEND unavailable: spend.json is missing; every persona is held until it is fixed"])

    def test_brief_carries_the_section_and_the_skill_reads_it(self):
        sys.path.insert(0, str(CREW / "scripts/chief-of-staff"))
        import brief_state
        with mock.patch.object(brief_state, "spend_lines", lambda now=None: ["SPEND usd x", "  spend-over persona=pm"]), \
                mock.patch.object(brief_state.process_status, "deliveries", lambda: []), mock.patch.dict(os.environ, {"DEFTFOLK_REPOS": ""}):
            out = io.StringIO()
            with redirect_stdout(out):
                brief_state.main()
        self.assertIn("SPEND usd x\n  spend-over persona=pm", out.getvalue())
        skill = (CREW / "skills/chief-of-staff/needs-you-brief/SKILL.md").read_text()
        for word in ("SPEND", "spend-over", "raise-cap", "wait-reset", "stop", "unavailable"):
            self.assertIn(word, skill)

    def test_alerts_once_per_change(self):
        sys.path.insert(0, str(CREW / "scripts/chief-of-staff"))
        import spend_alert
        over = budget("engineer", "over", datetime(2026, 12, 24, tzinfo=ROME))
        lines, state = spend_alert.alerts([over, budget("pm", "ok")], "", {}, ROME)
        self.assertEqual(len(lines), 1)
        self.assertIn("engineer is over its day cap", lines[0])
        self.assertIn("raise the cap in config/spend.json, wait for the reset, or stop", lines[0])
        self.assertEqual(spend_alert.alerts([over, budget("pm", "ok")], "", state, ROME)[0], [], "said once")
        back, _ = spend_alert.alerts([budget("engineer", "ok")], "", state, ROME)
        self.assertEqual(back, ["Spend: engineer is back under its caps."])
        self.assertEqual(spend_alert.alerts([budget("pm", "ok")], "", {"pm": "warn"}, ROME)[0], [])
        lines, state = spend_alert.alerts([], "spend.json is missing", {}, ROME)
        self.assertIn("caps unavailable (spend.json is missing)", lines[0])
        self.assertEqual(spend_alert.alerts([], "spend.json is missing", state, ROME)[0], [])


class Workflows(unittest.TestCase):
    def render(self, spend_cfg, prices=PRICES):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "config").mkdir()
            models = {**json.loads((CREW / "models.example.json").read_text()), "prices_usd_per_mtok": prices}
            (Path(d) / "config/models.json").write_text(json.dumps(models))
            if spend_cfg is not None:
                (Path(d) / "config/spend.json").write_text(json.dumps(spend_cfg))
            with mock.patch.object(connect, "DIR", Path(d)):
                values = connect.template_values()
        out = {}
        for src in sorted((CREW / "workflows").glob("*.md")):
            text = src.read_text()
            missing = set(re.findall(r"\{\{(\w+)\}\}", text)) - set(values)
            self.assertFalse(missing, f"{src.name}: no value for {missing}")
            out[src.stem] = re.sub(r"\{\{(\w+)\}\}", lambda m: str(values[m.group(1)]), text)
        return out

    def test_max_ai_credits_come_from_config(self):
        caps = {"caps_usd": {"engineer": {"day": 10, "month": 100, "run": 4}, "reviewer": {"day": 1, "month": 10, "run": 3},
                             "release": {"day": 2, "month": 10, "run": 0.5}}}
        out = self.render(caps)
        self.assertRegex(out["engineer"], r"(?m)^max-ai-credits: 400$")
        self.assertRegex(out["reviewer"], r"(?m)^max-ai-credits: 100$", "never above the day cap")
        self.assertRegex(out["release-growth"], r"(?m)^max-ai-credits: 50$")
        defaults = self.render(None)  # no local config: the crew pack's caps are on by default (F7)
        example = json.loads((CREW / "spend.example.json").read_text())["caps_usd"]
        self.assertRegex(defaults["engineer"], rf"(?m)^max-ai-credits: {int(example['engineer']['run'] * 100)}$")
        with self.assertRaises(SystemExit):
            self.render({"caps_usd": {"engineer": {"day": 1}}})

    def test_prices_are_usd_per_token(self):
        out = self.render({"caps_usd": CAPS})["engineer"]
        line = re.search(r"(?m)^      models: (.*)$", out).group(1)
        costs = json.loads(line)  # inline JSON is valid YAML
        self.assertEqual(costs[M]["cost"], {"input": "0.000001", "output": "0.000004", "cache_read": "0.0000001"})
        self.assertEqual(costs["openai/" + M], costs[M], "pi names the model with its provider prefix")
        bad = self.render({"caps_usd": CAPS}, prices={M: {"input": 1}})["engineer"]
        self.assertRegex(bad, r"(?m)^      models: \{\}$", "an incomplete price is left out, never sent as zero")

    def test_every_worker_declares_its_cap(self):
        for src, persona in (("engineer", "engineer"), ("reviewer", "reviewer"), ("release-growth", "release")):
            text = (CREW / "workflows" / f"{src}.md").read_text()
            front = text.split("\n---", 1)[0]
            self.assertIn(f"max-ai-credits: {{{{max_ai_credits_{persona}}}}}", front)
            self.assertIn("      models: {{ghaw_model_costs}}", front)
            self.assertEqual(spend.WORKFLOWS[persona], f"{src}.lock.yml")

    def test_example_caps_cover_every_persona(self):
        example = json.loads((CREW / "spend.example.json").read_text())
        self.assertEqual(set(example["caps_usd"]), set(spend.PERSONAS))
        self.assertEqual(example["warn_ratio"], 0.8)
        for persona, cap in example["caps_usd"].items():
            self.assertLessEqual(cap["day"], cap["month"], persona)
            if persona in spend.WORKFLOWS:
                self.assertLessEqual(cap["run"], cap["day"], persona)
        models = json.loads((CREW / "models.example.json").read_text())
        prices = models["prices_usd_per_mtok"]
        self.assertEqual(prices["*"], {"input": 2, "cached": 0.2, "output": 11}, "gh-aw's median estimate")
        self.assertIn("ESTIMATE, REPLACE WITH YOUR REAL PRICES", prices["_comment"])
        for model in (v for k, v in models.items() if k.endswith("_model")):
            self.assertIsNotNone(spend.price_for(model, prices), f"a fresh install prices {model}")

    def test_fallback_price(self):
        prices = {M: {"input": 1, "cached": 0, "output": 1}, "*": {"input": 2, "cached": "0.2", "output": 11},
                  "_comment": "x"}
        self.assertEqual(spend.price_for("other/x", prices)["output"], Decimal(11))
        self.assertEqual(spend.price_for(M, prices)["output"], Decimal(1), "a named price wins")
        self.assertIsNone(spend.price_for("other/x", {M: prices[M]}), "no named price and no `*`: no price")
        costs = json.loads(spend.ghaw_model_costs(prices, ["other/x"]))
        self.assertEqual(costs["other/x"]["cost"]["output"], "0.000011", "the `*` price is rendered by model name")
        self.assertNotIn("*", costs)
        self.assertNotIn("_comment", costs)


if __name__ == "__main__":
    unittest.main()
