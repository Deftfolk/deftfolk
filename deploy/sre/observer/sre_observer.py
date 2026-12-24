#!/usr/bin/env python3
"""Deftfolk SRE observer: a read-only HTTP view of the Deftfolk Podman stack for HolmesGPT (docs/SRE.md).

It runs on the Mac (launchd dev.deftfolk.sre-observer), so no container ever mounts the Podman socket.
It binds 127.0.0.1 only; containers reach it as http://host.containers.internal:<port> (sandboxes as
http://host.openshell.internal:<port>).

  GET /healthz                              no auth
  GET /metrics                              no auth: values only (no env, no log text, no secrets)
  GET /v1/ps                                Deftfolk's containers: state, status, restarts, exit code
  GET /v1/stats                             one-shot CPU and memory of Deftfolk's containers
  GET /v1/inspect/<container>               every env value and secret mount redacted
  GET /v1/logs/<container>?tail=N[&since=30m]  N <= 300, since <= 24h, secrets redacted
  GET /v1/deftfolk                          stop switch, pinned crew release, dev.deftfolk.* launchd jobs,
                                            which agents run in OpenShell sandboxes
  GET /v1/sandboxes                         Deftfolk's OpenShell sandboxes: phase, restarts, last termination
  GET /v1/sandbox-logs/<name>?tail=N[&since=30m]
  GET /v1/sandbox-denials/<name>[?since=30m]  only the policy decisions that DENIED something

Every /v1 request needs `Authorization: Bearer <token>` (token file 0600, written by `deftfolk sre up`).
Any other method is 405. Only Deftfolk's own pods are visible: other projects on the same Podman machine
(their containers, logs and sandboxes) never are. Logs carry method, path and status only.

`--fixtures <case.json>` serves an eval case's frozen data instead of Podman (deploy/sre/evals): the same
routes, projection and redaction, so evals exercise the real toolsets.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DEFTFOLK_DIR = Path(os.environ.get("DEFTFOLK_DIR", str(Path.home() / ".deftfolk")))
PORT = int(os.environ.get("DEFTFOLK_SRE_OBSERVER_PORT", "19700"))
TOKEN_FILE = Path(os.environ.get("DEFTFOLK_SRE_OBSERVER_TOKEN_FILE", str(DEFTFOLK_DIR / "secrets" / "sre-observer.token")))
# Only Deftfolk's pods. Another project's containers on the same Podman machine stay invisible.
PODS = frozenset(p.strip() for p in os.environ.get("DEFTFOLK_SRE_PODS", "deftfolk,deftfolk-sre,deftfolk-openshell").split(",")
                 if p.strip())
OPENSHELL_CLI = Path(os.environ.get("DEFTFOLK_OPENSHELL_CLI", str(DEFTFOLK_DIR / "openshell" / "os")))
JOB_PREFIX = "dev.deftfolk."
# launchd jobs the owner installed and expects (comma list): reported as loaded 0 when launchd does not know them.
EXPECTED_JOBS = tuple(j.strip() for j in os.environ.get("DEFTFOLK_SRE_EXPECTED_JOBS", "").split(",") if j.strip().startswith(JOB_PREFIX))
PODMAN = "podman"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")
SANDBOX_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
SINCE_RE = re.compile(r"^([1-9][0-9]{0,3})(s|m|h)$")
MAX_TAIL = 300
MAX_SINCE = 24 * 3600
_UNIT = {"s": 1, "m": 60, "h": 3600}

# ── redaction (applied to everything that leaves the observer) ─────────────────────────────────────
_SECRET_KEY = (r"[A-Za-z0-9_.-]*?(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key"
               r"|credentials?|[A-Za-z0-9]+[_-]key)(?:[_-]?(?:key|id))?")
_SECRET_VALUE = r"""(?:\\+"(?:(?!\\+")[^\n])*\\+"|"(?:[^"\\]|\\.)*"|'[^']*'|[^\s,;&"'{}\[\]]+)"""
_REDACTIONS = [
    (re.compile(r"-----BEGIN [A-Z ]*(PRIVATE )?KEY-----.*?-----END [A-Z ]*KEY-----", re.S), "[REDACTED KEY]"),
    (re.compile(r"(?i)\b(bearer|token|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "[REDACTED]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{10,}"), "[REDACTED]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{10,}"), "[REDACTED]"),
    (re.compile(r"\b(?:xox[abpr]|glpat)-[A-Za-z0-9-]{8,}"), "[REDACTED]"),
    (re.compile(r"(?i)(?<![A-Za-z0-9])(" + _SECRET_KEY + r")(\\*[\"']?\s*[=:]\s*)" + _SECRET_VALUE), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)((?:postgres(?:ql)?|mysql|redis|amqp)://[^:/\s]+:)[^@\s]+@"), r"\1[REDACTED]@"),
]


class UsageError(Exception):
    pass


def redact(text: str) -> str:
    for pattern, repl in _REDACTIONS:
        text = pattern.sub(repl, text)
    return text


def since_ok(since: str | None, default: str | None = None) -> str | None:
    since = since or default
    if since is None:
        return None
    m = SINCE_RE.match(since)
    if not m or int(m.group(1)) * _UNIT[m.group(2)] > MAX_SINCE:
        raise UsageError("since must look like 30m or 6h and be at most 24h")
    return since


def tail_ok(tail: str) -> int:
    if not str(tail).isdigit() or not 1 <= int(tail) <= MAX_TAIL:
        raise UsageError(f"tail must be 1..{MAX_TAIL}")
    return int(tail)


def _name(row: dict) -> str:
    names = row.get("Names") or []
    return names[0] if isinstance(names, list) and names else str(names)


def _redact_inspect(data):
    for item in data if isinstance(data, list) else [data]:
        cfg = item.get("Config") or {}
        if isinstance(cfg.get("Env"), list):
            cfg["Env"] = [e.split("=", 1)[0] + "=[REDACTED]" for e in cfg["Env"]]
        cfg.pop("Annotations", None)
        for m in item.get("Mounts") or []:
            if "secret" in str(m.get("Source", "")).lower() or "secret" in str(m.get("Destination", "")).lower():
                m["Source"] = "[REDACTED secret mount]"
        item.pop("HostConfig", None)          # env files, secret bind paths
    return data


# ── backends: live Podman (read verbs only) or an eval case's fixtures ───────────────────────────
class Live:
    """Read-only Podman, launchctl and OpenShell CLI calls. Never a shell; allowlisted verbs only."""

    def _run(self, argv: list[str], timeout: float = 60) -> str:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode != 0:
            raise UsageError(f"{Path(argv[0]).name} exited {proc.returncode}: {redact(proc.stderr.strip())[:300]}")
        return proc.stdout

    def rows(self) -> list[dict]:
        rows = json.loads(self._run([PODMAN, "ps", "-a", "--format", "json"]) or "[]")
        return [r for r in rows if r.get("PodName") in PODS and not _name(r).endswith("-infra")]

    def inspect(self, name: str) -> list:
        return json.loads(self._run([PODMAN, "inspect", name]) or "[]")

    def logs(self, name: str, tail: int, since: str | None) -> str:
        argv = [PODMAN, "logs", "--tail", str(tail)] + (["--since", since] if since else []) + [name]
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode != 0:
            raise UsageError(f"podman logs exited {proc.returncode}")
        return (proc.stdout or "") + (proc.stderr or "")     # podman logs mixes both streams

    def stats(self) -> list[dict]:
        keep = ("Name", "CPU", "MemUsage", "MemLimit", "MemPerc", "PIDs", "UpTime")
        out = []
        for line in self._run([PODMAN, "stats", "--no-stream", "--format", "{{json .}}"]).splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                out.append({k: row.get(k) for k in keep})
        return out

    def jobs(self) -> dict[str, dict]:
        out = {}
        text = self._run(["launchctl", "list"], timeout=20)
        for line in text.splitlines()[1:]:
            parts = line.split("\t") if "\t" in line else line.split()
            if len(parts) == 3 and parts[2].startswith(JOB_PREFIX):
                pid, status, label = parts
                out[label] = {"running": pid.strip() not in ("-", ""), "last_exit_status": int(status) if status.lstrip("-").isdigit() else 0}
        return out

    def deftfolk(self) -> dict:
        stop = DEFTFOLK_DIR / "switch" / "stopped"
        pin = DEFTFOLK_DIR / "crew-current"
        agents = DEFTFOLK_DIR / "openshell" / "agents.json"
        return {
            "stop_switch": {"on": stop.is_file(), "since": stop.read_text().strip()[:40] if stop.is_file() else None},
            "crew_release": os.path.basename(os.readlink(pin)) if pin.is_symlink() else None,
            "sandboxed_agents": sorted(k for k, v in json.loads(agents.read_text()).items() if v == "sandbox") if agents.is_file() else [],
            "sre_disabled": (DEFTFOLK_DIR / "sre" / "disabled").exists(),
        }

    def openshell_installed(self) -> bool:
        return OPENSHELL_CLI.exists()

    def actions(self) -> dict | None:
        """The SRE actuator's counters (docs/SRE-AUTONOMY.md): a file it writes each cycle. Read only; absent = not installed."""
        try:
            data = json.loads((DEFTFOLK_DIR / "sre" / "actuator" / "metrics.json").read_text())
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def sandboxes(self) -> list[dict]:
        return json.loads(self._run([str(OPENSHELL_CLI), "sandbox", "list", "-o", "json"]) or "{}").get("sandboxes") or []

    def sandbox_get(self, name: str) -> str:
        return self._run([str(OPENSHELL_CLI), "sandbox", "get", name])

    def sandbox_logs(self, name: str, since: str, source: str | None = None) -> str:
        return self._run([str(OPENSHELL_CLI), "logs", name, "--since", since] + (["--source", source] if source else []), timeout=90)


class Fixtures(Live):
    """An eval case's frozen stack (deploy/sre/evals/cases/*.json, key `fixtures`)."""

    def __init__(self, case: dict) -> None:
        self.f = case.get("fixtures") or {}

    def rows(self) -> list[dict]:
        return [{**r, "Names": [r["Name"]]} for r in self.f.get("ps", []) if r.get("PodName") in PODS]

    def inspect(self, name: str) -> list:
        return [self.f.get("inspect", {}).get(name) or {"Name": name, "State": {}}]

    def logs(self, name: str, tail: int, since: str | None) -> str:
        return "\n".join(str(self.f.get("logs", {}).get(name, "")).splitlines()[-tail:]) + "\n"

    def stats(self) -> list[dict]:
        return self.f.get("stats", [])

    def jobs(self) -> dict[str, dict]:
        return self.f.get("jobs", {})

    def deftfolk(self) -> dict:
        return self.f.get("deftfolk", {"stop_switch": {"on": False, "since": None}, "crew_release": "main@000000000000",
                                       "sandboxed_agents": [], "sre_disabled": False})

    def openshell_installed(self) -> bool:
        return "sandboxes" in self.f

    def actions(self) -> dict | None:
        return self.f.get("actions")

    def sandboxes(self) -> list[dict]:
        return [{"name": s["name"]} for s in self.f.get("sandboxes", [])]

    def sandbox_get(self, name: str) -> str:
        s = next(s for s in self.f["sandboxes"] if s["name"] == name)
        return (f"Phase: {s.get('phase', 'Ready')}\nRestart count: {s.get('restarts', 0)}\n"
                + (f"LastTermination: x ({s['last_termination']}) - {s.get('detail', '')}\n" if s.get("last_termination") else ""))

    def sandbox_logs(self, name: str, since: str, source: str | None = None) -> str:
        s = next(s for s in self.f["sandboxes"] if s["name"] == name)
        return str(s.get("logs", ""))


# ── the view (pure over a backend) ───────────────────────────────────────────────────────────────
class View:
    def __init__(self, backend: Live) -> None:
        self.b = backend

    def known(self) -> set[str]:
        return {_name(r) for r in self.b.rows()}

    def container(self, name: str) -> str:
        if not NAME_RE.match(name or ""):
            raise UsageError("invalid container name")
        if name not in self.known():
            raise UsageError(f"unknown container {name!r} (see /v1/ps)")
        return name

    def ps(self) -> str:
        keep = ("PodName", "State", "Status", "Image", "StartedAt", "ExitCode", "Restarts")
        return json.dumps([{"Name": _name(r), **{k: r.get(k) for k in keep if k in r}} for r in self.b.rows()], indent=1, default=str)

    def inspect(self, name: str) -> str:
        return redact(json.dumps(_redact_inspect(self.b.inspect(self.container(name))), indent=1, default=str))

    def logs(self, name: str, tail: str, since: str | None) -> str:
        n, s = tail_ok(tail), since_ok(since)
        return redact(self.b.logs(self.container(name), n, s))

    def stats(self) -> str:
        mine = self.known()
        return json.dumps([r for r in self.b.stats() if (r.get("name") or r.get("Name")) in mine], indent=1)

    def deftfolk(self) -> str:
        state = self.b.deftfolk()
        try:
            state["launchd_jobs"] = self.b.jobs()
        except Exception as exc:  # noqa: BLE001
            state["launchd_jobs"] = f"unavailable ({type(exc).__name__})"
        return redact(json.dumps(state, indent=1))

    def sandbox(self, name: str) -> str:
        if not self.b.openshell_installed():
            raise UsageError("OpenShell is not installed for Deftfolk (no CLI wrapper)")
        if not SANDBOX_RE.match(name or "") or name not in {s.get("name") for s in self.b.sandboxes()}:
            raise UsageError(f"unknown sandbox {name!r} (see /v1/sandboxes)")
        return name

    def sandbox_state(self, name: str) -> dict:
        text = self.b.sandbox_get(name)
        restarts = re.search(r"Restart count:\s+(\d+)", text)
        last = re.search(r"LastTermination: \S+ \((\w+)\) - (.*)", text)
        return {"name": name, "phase": (re.search(r"Phase:\s+(\S+)", text) or [None, "unknown"])[1],
                "restarts": int(restarts.group(1)) if restarts else 0,
                "last_termination": f"{last.group(1)}: {last.group(2).strip()}" if last else ""}

    def sandboxes(self) -> str:
        if not self.b.openshell_installed():
            return "[]\n"
        return redact(json.dumps([self.sandbox_state(s["name"]) for s in self.b.sandboxes()], indent=1))

    def sandbox_logs(self, name: str, tail: str, since: str | None) -> str:
        n, s = tail_ok(tail), since_ok(since, "30m")
        lines = self.b.sandbox_logs(self.sandbox(name), s).splitlines()
        return redact("\n".join(lines[-n:]) + "\n")

    def denial_lines(self, name: str, since: str) -> list[str]:
        return [ln for ln in self.b.sandbox_logs(name, since, "sandbox").splitlines() if " DENIED " in ln]

    def sandbox_denials(self, name: str, since: str | None) -> str:
        lines = self.denial_lines(self.sandbox(name), since_ok(since, "30m"))
        return redact("\n".join(lines[-MAX_TAIL:]) + "\n") if lines else "no denials\n"

    # ── metrics ──
    def metrics(self) -> str:
        out: list[str] = []

        def line(name: str, value, **labels) -> None:
            lab = ",".join(f'{k}="{str(v).replace(chr(92), "").replace(chr(34), "")}"' for k, v in sorted(labels.items()))
            out.append(f"{name}{{{lab}}} {int(value)}" if lab else f"{name} {int(value)}")

        podman_up = 1
        try:
            rows = self.b.rows()
            mem = {}
            try:
                for r in self.b.stats():
                    n = r.get("name") or r.get("Name")
                    mem[n] = (int(r.get("MemUsage") or 0), int(r.get("MemLimit") or 0))
            except Exception:  # noqa: BLE001 — memory is optional; running/restarts are not
                pass
            pods: dict[str, int] = {}
            for r in rows:
                pod, name = r.get("PodName") or "", _name(r)
                running = 1 if str(r.get("State", "")).lower() == "running" else 0
                pods[pod] = max(pods.get(pod, 0), running)
                line("deftfolk_container_running", running, pod=pod, container=name)
                line("deftfolk_container_restarts_total", int(r.get("Restarts") or 0), pod=pod, container=name)
                line("deftfolk_container_exit_code", int(r.get("ExitCode") or 0), pod=pod, container=name)
                if name in mem:
                    line("deftfolk_container_memory_bytes", mem[name][0], pod=pod, container=name)
                    line("deftfolk_container_memory_limit_bytes", mem[name][1], pod=pod, container=name)
            for pod, running in sorted(pods.items()):
                line("deftfolk_pod_running", running, pod=pod)
        except Exception:  # noqa: BLE001
            podman_up = 0
        line("deftfolk_observer_podman_up", podman_up)

        state = self.b.deftfolk()
        line("deftfolk_stop_switch_on", 1 if state.get("stop_switch", {}).get("on") else 0)
        line("deftfolk_crew_release_pinned", 1 if state.get("crew_release") else 0)
        line("deftfolk_sre_disabled", 1 if state.get("sre_disabled") else 0)
        for agent in ("hermes", "holmes"):
            line("deftfolk_agent_in_sandbox", 1 if agent in state.get("sandboxed_agents", []) else 0, agent=agent)

        launchctl_up = 1
        try:
            jobs = self.b.jobs()
            for label in EXPECTED_JOBS:
                if label not in jobs:
                    line("deftfolk_host_job_loaded", 0, label=label)
            for label, job in sorted(jobs.items()):
                line("deftfolk_host_job_loaded", 1, label=label)
                line("deftfolk_host_job_last_exit_status", job.get("last_exit_status", 0), label=label)
        except Exception:  # noqa: BLE001
            launchctl_up = 0
        line("deftfolk_observer_launchctl_up", launchctl_up)

        acts = self.b.actions()
        if acts:
            def num(v) -> int:
                return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
            line("deftfolk_sre_actuator_last_cycle_timestamp_seconds", num(acts.get("last_cycle")))
            line("deftfolk_sre_actuator_open_cards", num(acts.get("open")))
            line("deftfolk_sre_action_loop_breakers", num(acts.get("breakers")))
            for o in acts.get("outcomes") or []:
                if isinstance(o, dict) and all(re.fullmatch(r"[a-z_-]{1,40}|[A-Z-]{1,20}", str(o.get(k, ""))) for k in ("action", "level", "outcome")):
                    line("deftfolk_sre_action_outcomes_total", num(o.get("count")), action=o["action"], level=o["level"], outcome=o["outcome"])

        if self.b.openshell_installed():
            up = 1
            try:
                for s in self.b.sandboxes():
                    st = self.sandbox_state(s["name"])
                    line("deftfolk_sandbox_ready", 1 if st["phase"] == "Ready" else 0, sandbox=st["name"])
                    line("deftfolk_sandbox_restarts_total", st["restarts"], sandbox=st["name"])
                    line("deftfolk_sandbox_denials_15m", len(self.denial_lines(st["name"], "15m")), sandbox=st["name"])
            except Exception:  # noqa: BLE001
                up = 0
            line("deftfolk_observer_openshell_up", up)
        return "\n".join(out) + "\n"

    def route(self, path: str, query: dict[str, list[str]]) -> tuple[int, str]:
        """Pure dispatch: (status, body). Never a traceback to the client."""
        q = {k: v[0] for k, v in query.items() if v}
        parts = [p for p in path.split("/") if p]
        try:
            if parts == ["v1", "ps"]:
                return 200, self.ps()
            if parts == ["v1", "stats"]:
                return 200, self.stats()
            if parts == ["v1", "deftfolk"]:
                return 200, self.deftfolk()
            if parts == ["v1", "sandboxes"]:
                return 200, self.sandboxes()
            if len(parts) == 3 and parts[:2] == ["v1", "inspect"]:
                return 200, self.inspect(parts[2])
            if len(parts) == 3 and parts[:2] == ["v1", "logs"]:
                return 200, self.logs(parts[2], q.get("tail", "100"), q.get("since") or None)
            if len(parts) == 3 and parts[:2] == ["v1", "sandbox-logs"]:
                return 200, self.sandbox_logs(parts[2], q.get("tail", "100"), q.get("since") or None)
            if len(parts) == 3 and parts[:2] == ["v1", "sandbox-denials"]:
                return 200, self.sandbox_denials(parts[2], q.get("since") or None)
        except UsageError as exc:
            return 400, f"sre-observer: {exc}\n"
        except Exception as exc:  # noqa: BLE001
            return 500, f"sre-observer: internal error ({type(exc).__name__})\n"
        return 404, "sre-observer: unknown path (see /v1/ps, /v1/logs/<container>?tail=N, /v1/deftfolk)\n"


def authorized(header: str | None, token: str) -> bool:
    if not token or not header or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[len("Bearer "):].strip().encode(), token.encode())


class Handler(BaseHTTPRequestHandler):
    server_version = "deftfolk-sre-observer"
    token = ""
    view: View
    alertmanager: list | None = None     # fixtures mode only: the eval case's alerts, served as Alertmanager's API
    _cache: tuple[float, str] = (0.0, "")
    _lock = threading.Lock()

    def _send(self, code: int, body: str, ctype: str = "text/plain; charset=utf-8") -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        if url.path == "/healthz":
            return self._send(200, "ok\n")
        if self.alertmanager is not None and url.path in ("/-/healthy", "/api/v2/alerts", "/api/v2/silences"):
            body = "OK" if url.path == "/-/healthy" else json.dumps(self.alertmanager if url.path.endswith("alerts") else [])
            return self._send(200, body, "application/json")
        if url.path == "/metrics":
            with Handler._lock:                          # one Podman sample per 10 s, whatever the scrapers do
                at, body = Handler._cache
                if time.monotonic() - at > 10 or not body:
                    body = self.view.metrics()
                    Handler._cache = (time.monotonic(), body)
            return self._send(200, body, "text/plain; version=0.0.4")
        if not authorized(self.headers.get("Authorization"), self.token):
            return self._send(401, "sre-observer: missing or wrong bearer token\n")
        code, body = self.view.route(url.path, parse_qs(url.query))
        return self._send(code, body)

    def _refuse(self) -> None:
        self._send(405, "sre-observer: read-only (GET only)\n")

    do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _refuse  # noqa: N815

    def log_message(self, fmt: str, *args) -> None:  # method, path and status only: never a query or a header
        sys.stderr.write(f"{self.log_date_time_string()} {self.command} {urlparse(self.path).path} {args[1] if len(args) > 1 else ''}\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fixtures", help="serve an eval case's frozen data instead of Podman")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--bind", default="127.0.0.1")
    args = ap.parse_args(argv)
    token = TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else ""
    if len(token) < 32:
        sys.stderr.write(f"sre-observer: token file {TOKEN_FILE} missing or shorter than 32 characters; refusing to start\n")
        return 1
    case = json.loads(Path(args.fixtures).read_text()) if args.fixtures else None
    backend = Fixtures(case) if case else Live()
    Handler.token, Handler.view = token, View(backend)
    if case:
        a = case.get("alert") or {}
        Handler.alertmanager = [{"labels": a.get("labels", {}), "annotations": a.get("annotations", {}), "startsAt": a.get("startsAt"),
                                 "status": {"state": "active"}, "fingerprint": "0000000000000000"}] if a else []
    if args.bind != "127.0.0.1" and not args.fixtures:
        sys.stderr.write("sre-observer: the live observer binds 127.0.0.1 only\n")
        return 1
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    sys.stderr.write(f"sre-observer listening on {args.bind}:{args.port}{' (fixtures)' if args.fixtures else ''}\n")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
