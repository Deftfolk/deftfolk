#!/usr/bin/env python3
"""Deftfolk SRE bridge: Alertmanager -> Mattermost #ops, with a HolmesGPT investigation per new alert.

Runs in pod deftfolk-sre (HolmesGPT image's Python, standard library only). It is plumbing: it decides WHEN
to ask HolmesGPT and WHERE the answer goes. What HolmesGPT is asked lives in ../prompts and the skills.

  POST /alertmanager   Alertmanager's webhook (bearer token from a file); returns at once
  GET  /metrics        its own health for Prometheus (values only)
  GET  /healthz

For each firing alert (Watchdog and severity none/info are posted or ignored, never investigated):
  1. new fingerprint+start -> one root post in #ops: severity, name, summary (deterministic, no model)
  2. then a HolmesGPT investigation, posted as a thread reply, unless one of the gates holds:
     the SRE kill switch (~/.deftfolk/sre/disabled), the owner's stop switch (no agent runs while the crew
     is stopped), the daily cap, or a cool-down (the same alert investigated in the last 6 hours)
  3. resolved -> one "resolved" reply in the same thread
At most one investigation runs at a time; the rest queue. State is one JSON file on the pod volume.
HolmesGPT never gets a write credential; this bridge holds only the sre bot token (post to #ops).

Remediation proposals (docs/SRE-AUTONOMY.md, D-144). An alert investigation runs on HolmesGPT's streaming API with the
catalog's propose_* tools as pause-mode frontend tools (sre_actions.frontend_tools). When HolmesGPT calls one, the stream
pauses; this bridge checks the call (the catalog, the alert being investigated, a grounded investigation, the switches,
one proposal per investigation), queues it under proposals/ and resumes HolmesGPT with what happened. It never signs,
posts or runs anything: the host actuator takes the queue (`--proposals-take`, through podman exec), checks everything
again, and posts the signed card as its own bot.

  sre_bridge.py                     the server
  sre_bridge.py --proposals-take    print the queued proposals as JSON and remove them (the actuator's only channel)
"""
from __future__ import annotations

import hmac
import json
import os
import queue
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Iterator

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sre_actions as sa  # noqa: E402  (the catalog checks, shared with the host actuator)
PROMPTS = Path(os.environ.get("SRE_PROMPTS_DIR", HERE.parent / "prompts"))
SKILLS = Path(os.environ.get("SRE_SKILLS_DIR", HERE.parent / "skills"))
STATE = Path(os.environ.get("SRE_STATE_DIR", "/var/lib/sre-bridge"))
SECRETS = Path(os.environ.get("SRE_SECRETS_DIR", "/run/secrets/bridge"))
SRE_SWITCH = Path(os.environ.get("SRE_SWITCH_FILE", "/run/sre-switch/disabled"))
STOP_SWITCH = Path(os.environ.get("DEFTFOLK_STOP_FILE", "/run/deftfolk-switch/stopped"))
HOLMES_URL = os.environ.get("HOLMES_URL", "http://127.0.0.1:5050").rstrip("/")
HOLMES_CA = os.environ.get("HOLMES_CA_FILE", "")          # set when HolmesGPT runs in an OpenShell sandbox
HOLMES_TIMEOUT = int(os.environ.get("HOLMES_TIMEOUT", "600"))
MM_URL = os.environ.get("MM_URL", "").rstrip("/")
DAILY_CAP = int(os.environ.get("SRE_MAX_INVESTIGATIONS_PER_DAY", "20"))
COOLDOWN = int(os.environ.get("SRE_COOLDOWN_SECONDS", str(6 * 3600)))
BIND = ("127.0.0.1", int(os.environ.get("SRE_BRIDGE_PORT", "9095")))    # pod-local: Alertmanager and Prometheus share localhost
NEVER_INVESTIGATE = {"none", "info"}
DEFAULT_SKILL = "container-crashloop"
MAX_POST = 16000                                          # Mattermost's limit is 16383 characters
KEEP_DAYS = 30
ACTIONS_FILE = Path(os.environ.get("SRE_ACTIONS_FILE", HERE.parent / "actions.json"))
MAX_ROUNDS = 3                                            # pauses resumed per investigation
TOOL_OK = ("success", "no_data")


def log(msg: str) -> None:
    sys.stderr.write(f"{datetime.now(timezone.utc).strftime('%FT%TZ')} sre-bridge: {msg}\n")


def secret(name: str) -> str:
    try:
        return (SECRETS / name).read_text().strip()
    except OSError:
        return ""


# ── what HolmesGPT is asked (fenced untrusted data; skill from the rule's annotation) ────────────
def skill_for(alert: dict) -> str:
    name = str((alert.get("annotations") or {}).get("skill") or "")
    if re.fullmatch(r"[a-z0-9-]{1,64}", name) and (SKILLS / name / "SKILL.md").is_file():
        return name
    return DEFAULT_SKILL


def fence(text: str, marker: str) -> str:
    return str(text).replace(f"{marker}>>>", f"{marker}>\u200b>>").replace("<<<", "<<\u200b<")


def incident_prompt(alert: dict) -> str:
    data = json.dumps({"labels": alert.get("labels") or {}, "annotations": alert.get("annotations") or {},
                       "startsAt": alert.get("startsAt")}, indent=2, sort_keys=True)
    return (PROMPTS / "incident.txt").read_text().format(skill=skill_for(alert), data=fence(data, "ALERT_DATA"))


def chat_prompt(question: str) -> str:
    return (PROMPTS / "chat.txt").read_text().format(question=fence(question, "QUESTION"))


_UI_BLOCK = re.compile(r"<<\s*\{[^{}]*\}\s*>>")
_SKILL_PREAMBLE = re.compile(r"^\s*I found a skill named \**[\w./-]+\**[^\n]*\n+", re.I)
_IMAGE = re.compile(r"!\[[^\]\n]{0,300}\]\([^)\n]*\)|<\s*(?:img|iframe|svg|video|audio|object|embed)\b[^>]*>", re.I)
_LINK = re.compile(r"(?<!!)\[([^\]\n]{0,300})\]\(\s*([^)\s]*)\s*\)")
_URL = re.compile(r"\b(?:https?|ftp|wss?)://[^\s<>()\"'`]+", re.I)
_SAFE = re.compile(r"^https?://(?:127\.0\.0\.1|localhost)(?::\d{1,5})?(?:[/?#]\S*)?$")


def clean_answer(text: str) -> str:
    """No graph placeholders, no skill preamble, no images, no off-host links (rendering exfiltration)."""
    text = _SKILL_PREAMBLE.sub("", _UI_BLOCK.sub("", text or ""))
    text = _IMAGE.sub("[image removed]", text)
    text = _LINK.sub(lambda m: m.group(0) if _SAFE.match(m.group(2)) else m.group(1), text)
    text = _URL.sub(lambda m: m.group(0) if _SAFE.match(m.group(0)) else "[external link removed]", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ── HolmesGPT and Mattermost ─────────────────────────────────────────────────────────────────────
def _ssl():
    return ssl.create_default_context(cafile=HOLMES_CA) if HOLMES_CA else None


def ask_holmes(prompt: str) -> dict:
    """One investigate-only run without proposal tools (`deftfolk sre ask`, or no usable catalog). ok = grounded."""
    started = time.monotonic()
    req = urllib.request.Request(f"{HOLMES_URL}/api/chat", method="POST", data=json.dumps({"ask": prompt, "model": "sre"}).encode(),
                                 headers={"Content-Type": "application/json", "X-API-Key": secret("holmes-api-key")})
    try:
        with urllib.request.urlopen(req, timeout=HOLMES_TIMEOUT, context=_ssl()) as resp:
            data = json.loads(resp.read() or b"{}")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return {"outcome": "error", "answer": f"_HolmesGPT failed ({getattr(exc, 'code', None) or type(exc).__name__})._",
                "tools": 0, "tools_ok": 0, "seconds": round(time.monotonic() - started), "proposals": []}
    calls = [c for c in data.get("tool_calls") or [] if isinstance(c, dict)]
    ok = sum(1 for c in calls if str((c.get("result") or {}).get("status") or "") in TOOL_OK)
    return {"outcome": "ok" if ok else "ungrounded", "answer": clean_answer(data.get("analysis") or "") or "_(no answer)_",
            "tools": len(calls), "tools_ok": ok, "tool_names": sorted({str(c.get("tool_name") or "") for c in calls}),
            "seconds": round(time.monotonic() - started), "proposals": []}


# ── proposals: HolmesGPT 0.50 frontend tools in pause mode (stream=true; the stream pauses on a propose_* call) ─────
def catalog() -> dict | None:
    try:
        return sa.load_catalog(ACTIONS_FILE)
    except sa.PolicyError as exc:
        log(f"no proposal tools: {exc}")
        return None


def sse_events(lines) -> Iterator[tuple[str, dict]]:
    """(event, data) from a text/event-stream body (HolmesGPT's create_sse_message: `event:` then one `data:` line)."""
    event, data = "", []
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.rstrip("\r\n")
        if not line:
            if event:
                try:
                    payload = json.loads("\n".join(data) or "{}")
                except ValueError:
                    payload = {}
                yield event, payload if isinstance(payload, dict) else {}
            event, data = "", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
    if event:
        try:
            yield event, json.loads("\n".join(data) or "{}")
        except ValueError:
            yield event, {}


def holmes_stream(body: dict) -> Iterator[tuple[str, dict]]:
    req = urllib.request.Request(f"{HOLMES_URL}/api/chat", method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "text/event-stream",
                                          "X-API-Key": secret("holmes-api-key")})
    with urllib.request.urlopen(req, timeout=HOLMES_TIMEOUT, context=_ssl()) as resp:
        yield from sse_events(resp)


MAX_QUEUED = 20                                           # the actuator takes them every minute; more means it is off


def queue_proposal(req: dict) -> None:
    d = STATE / "proposals"
    d.mkdir(parents=True, exist_ok=True)
    for old in sorted(d.glob("*.json"))[:-(MAX_QUEUED - 1) or None]:
        old.unlink(missing_ok=True)                       # the oldest go first: a stale proposal is worth least
    name = f"{time.time_ns():020d}-{os.urandom(4).hex()}.json"          # sorts in the order they were queued
    fd = os.open(d / f".{name}", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(req, f, sort_keys=True)
    os.replace(d / f".{name}", d / name)


def take_proposals() -> list[dict]:
    """Every queued proposal, removed as it is read (the actuator re-checks each; a lost one is simply not proposed)."""
    out = []
    d = STATE / "proposals"
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            data = None
        p.unlink(missing_ok=True)
        if isinstance(data, dict):
            out.append(data)
    return out


def decide_proposal(cat: dict, alert: dict, name: str, args: dict, tools_ok: int, made: list, queue: Callable[[dict], None]) -> str:
    """What HolmesGPT is told after a propose_* call. Queued only when every check here passes; the actuator checks again."""
    try:
        req = sa.tool_request(cat, name, args)
    except sa.PolicyError as exc:
        return f"REFUSED: {exc}. Nothing was proposed and nothing ran. Do not call it again; finish your answer."
    labels = alert.get("labels") or {}
    why = ("the SRE kill switch is on" if SRE_SWITCH.exists() else
           "the owner's stop switch is on" if STOP_SWITCH.exists() else
           "one proposal per investigation" if made else
           "no tool returned data before the proposal (not grounded)" if tools_ok < 1 else
           f"the alert {labels.get('alertname')} does not justify this action on {req['target']}"
           if not sa.alert_allows(cat, req["action"], req["target"], labels) else "")
    if why:
        made.append({**req, "status": "refused", "why": why})
        return f"REFUSED: {why}. Nothing was proposed and nothing ran. Do not call it again; finish your answer."
    queue({**req, "alertname": str(labels.get("alertname") or ""), "fingerprint": str(alert.get("fingerprint") or ""),
           "tools_ok": tools_ok, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    made.append({**req, "status": "queued"})
    return ("QUEUED for the owner's decision: the actuator re-checks it and posts a signed card in #ops. Nothing has run "
            "and nothing runs without the owner's approval. Finish your answer; say you proposed it, never that it was done.")


def investigate(prompt: str, alert: dict, send: Callable[[dict], Iterator[tuple[str, dict]]] | None = None,
                queue: Callable[[dict], None] | None = None, cat: dict | None = None) -> dict:
    """One alert investigation with the catalog's propose_* tools. Same result shape as ask_holmes, plus proposals."""
    cat = cat if cat is not None else catalog()
    tools = sa.frontend_tools(cat) if cat else []
    if not tools:
        return ask_holmes(prompt)
    send, queue = send or holmes_stream, queue or queue_proposal
    started = time.monotonic()
    body: dict = {"ask": prompt, "model": "sre", "stream": True, "frontend_tools": tools}
    names: list[str] = []
    ok, made, answer = 0, [], None
    try:
        for _ in range(MAX_ROUNDS + 1):
            paused = None
            for event, data in send(body):
                if event == "tool_calling_result":
                    tname = str(data.get("tool_name") or data.get("name") or "")
                    if tname.startswith(sa.TOOL_PREFIX):
                        continue
                    names.append(tname)
                    ok += str((data.get("result") or {}).get("status") or "") in TOOL_OK
                elif event == "approval_required":
                    paused = data
                    break
                elif event == "ai_answer_end":
                    answer = str(data.get("analysis") or "")
                    break
                elif event == "error":
                    raise ValueError(str(data.get("msg") or data.get("description") or "stream error")[:200])
            if paused is None:
                break
            calls = [c for c in paused.get("pending_frontend_tool_calls") or [] if isinstance(c, dict)]
            if paused.get("pending_approvals") or not calls:
                raise ValueError("HolmesGPT paused for something other than a proposal")
            results = [{"tool_call_id": str(c.get("tool_call_id") or ""), "tool_name": str(c.get("tool_name") or ""),
                        "result": decide_proposal(cat, alert, str(c.get("tool_name") or ""), c.get("arguments") or {}, ok, made, queue)}
                       for c in calls]
            body = {"ask": "", "model": "sre", "stream": True, "frontend_tools": tools,
                    "conversation_history": paused.get("conversation_history") or [], "frontend_tool_results": results}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return {"outcome": "error", "answer": f"_HolmesGPT failed ({getattr(exc, 'code', None) or type(exc).__name__})._",
                "tools": len(names), "tools_ok": ok, "seconds": round(time.monotonic() - started), "proposals": made}
    for m in made:
        METRICS["proposals"][m["status"]] += 1
    return {"outcome": "ok" if ok else "ungrounded", "answer": clean_answer(answer or "") or "_(no answer)_",
            "tools": len(names), "tools_ok": ok, "tool_names": sorted(set(names)), "seconds": round(time.monotonic() - started),
            "proposals": made}


def post(message: str, root_id: str = "") -> str:
    """Post to #ops as the sre bot; returns the post id ('' on failure, counted)."""
    token, channel = secret("mm-token"), secret("mm-channel")
    if not (MM_URL and token and channel):
        METRICS["post_errors"] += 1
        log("post failed: Mattermost URL, token or channel not configured")
        return ""
    if len(message) > MAX_POST:
        message = message[:MAX_POST] + "\n\n_(truncated)_"
    body = {"channel_id": channel, "message": message, **({"root_id": root_id} if root_id else {})}
    req = urllib.request.Request(f"{MM_URL}/api/v4/posts", method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return str(json.loads(resp.read() or b"{}").get("id") or "")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        METRICS["post_errors"] += 1
        log(f"post failed ({getattr(exc, 'code', None) or type(exc).__name__})")
        return ""


# ── state, gates and the work queue ──────────────────────────────────────────────────────────────
METRICS = {"last_tick": 0.0, "post_errors": 0, "investigations": {"ok": 0, "ungrounded": 0, "error": 0, "skipped": 0},
           "proposals": {"queued": 0, "refused": 0}}
LOCK = threading.Lock()
WORK: "queue.Queue[tuple[str, dict]]" = queue.Queue()


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def load_state() -> dict:
    try:
        state = json.loads((STATE / "state.json").read_text())
        if isinstance(state, dict):
            return state
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        corrupt = STATE / f"state.json.corrupt-{int(time.time())}"
        try:
            (STATE / "state.json").rename(corrupt)
        except OSError:
            pass
        log(f"state unreadable; moved aside to {corrupt.name}")
    return {}


def save_state(state: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = STATE / "state.json.new"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    os.replace(tmp, STATE / "state.json")


def gate(state: dict, alert: dict, now: float) -> str:
    """Why this alert is NOT investigated ('' = investigate). Order matters: switches before budget."""
    if SRE_SWITCH.exists():
        return "the SRE kill switch is on (~/.deftfolk/sre/disabled)"
    if STOP_SWITCH.exists():
        return "the owner's stop switch is on: no agent runs while the crew is stopped"
    if str((alert.get("labels") or {}).get("severity", "")) in NEVER_INVESTIGATE:
        return "informational alert"
    last = (state.get("investigated") or {}).get(alert.get("fingerprint", ""))
    if last and now - float(last) < COOLDOWN:
        return f"investigated {int((now - float(last)) // 60)} minutes ago (cool-down {COOLDOWN // 3600} h)"
    if int((state.get("daily") or {}).get(today(), 0)) >= DAILY_CAP:
        return f"daily cap of {DAILY_CAP} investigations reached"
    return ""


def handle(payload: dict, now: float | None = None, enqueue=WORK.put) -> list[str]:
    """Apply one Alertmanager webhook payload; returns what happened (for tests and the log)."""
    now = time.time() if now is None else now
    events = []
    with LOCK:
        state = load_state()
        threads = state.setdefault("threads", {})
        for alert in payload.get("alerts") or []:
            labels = alert.get("labels") or {}
            name, fp = str(labels.get("alertname", "?")), str(alert.get("fingerprint") or "")
            if not fp or name == "Watchdog" or labels.get("severity") == "none":
                continue
            key = f"{fp}@{alert.get('startsAt', '')}"
            if alert.get("status") == "resolved":
                t = threads.get(key)
                if t and not t.get("resolved"):
                    post(f"**RESOLVED** `{name}` at {alert.get('endsAt', '')[:19]}Z", t.get("post", ""))
                    t["resolved"] = True
                    events.append(f"resolved {name}")
                continue
            if key in threads:
                continue                                   # Alertmanager repeats; one thread per firing
            summary = str((alert.get("annotations") or {}).get("summary", ""))[:500]
            sev = str(labels.get("severity", "warning")).upper()
            root = post(f"**{sev}** `{name}`: {summary}\n_started {str(alert.get('startsAt', ''))[:19]}Z, skill `{skill_for(alert)}`_")
            threads[key] = {"post": root, "alert": name, "at": now}
            why = gate(state, alert, now)
            if why:
                METRICS["investigations"]["skipped"] += 1
                if str(labels.get("severity")) not in NEVER_INVESTIGATE:
                    post(f"_Not investigated: {why}._", root)
                events.append(f"skipped {name}: {why}")
                continue
            state.setdefault("investigated", {})[fp] = now
            daily = state.setdefault("daily", {})
            daily[today()] = int(daily.get(today(), 0)) + 1
            enqueue((root, alert))
            events.append(f"queued {name}")
        cutoff = now - KEEP_DAYS * 86400
        state["threads"] = {k: v for k, v in threads.items() if float(v.get("at", now)) >= cutoff}
        state["daily"] = {d: n for d, n in (state.get("daily") or {}).items() if d >= datetime.fromtimestamp(cutoff, timezone.utc).strftime("%Y-%m-%d")}
        save_state(state)
    return events


def record(alert: dict, run: dict) -> None:
    d = STATE / "investigations"
    d.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{re.sub(r'[^A-Za-z0-9]', '', str((alert.get('labels') or {}).get('alertname')))[:40]}.json"
    fd = os.open(d / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"alert": alert.get("labels"), "skill": skill_for(alert), **run}, f, indent=1)
    for old in d.glob("*.json"):
        if time.time() - old.stat().st_mtime > KEEP_DAYS * 86400:
            old.unlink(missing_ok=True)


def worker() -> None:
    while True:
        METRICS["last_tick"] = time.time()
        try:
            root, alert = WORK.get(timeout=30)
        except queue.Empty:
            continue
        run = investigate(incident_prompt(alert), alert)
        METRICS["investigations"][run["outcome"]] += 1
        warn = "\n\n> HolmesGPT made **no successful tool calls**: this answer is not grounded in data." if run["outcome"] == "ungrounded" else ""
        prop = "".join(f"\n_Proposed: {sa.describe(p)}: {'queued for the actuator, which posts a signed card for the owner if its checks pass' if p['status'] == 'queued' else 'refused by the bridge (' + p['why'] + ')'}._"
                       for p in run.get("proposals") or [])
        post(f"{run['answer']}{warn}\n\n---\n_HolmesGPT (Deftfolk SRE agent: investigates, may propose, never acts) · skill `{skill_for(alert)}` · "
             f"{run['tools']} tool calls ({run['tools_ok']} ok) · {run['seconds']} s_{prop}", root)
        try:
            record(alert, run)
        except OSError as exc:
            log(f"record failed ({type(exc).__name__})")
        log(f"investigated {(alert.get('labels') or {}).get('alertname')}: {run['outcome']}")


def metrics_text() -> str:
    state = load_state()
    lines = [f"deftfolk_sre_bridge_last_tick_timestamp_seconds {int(METRICS['last_tick'])}",
             f"deftfolk_sre_bridge_post_errors_total {METRICS['post_errors']}",
             f"deftfolk_sre_bridge_daily_cap_reached {1 if int((state.get('daily') or {}).get(today(), 0)) >= DAILY_CAP else 0}",
             f"deftfolk_sre_bridge_disabled {1 if SRE_SWITCH.exists() else 0}",
             f"deftfolk_sre_bridge_queue_depth {WORK.qsize()}"]
    lines += [f'deftfolk_sre_bridge_investigations_total{{outcome="{k}"}} {v}' for k, v in sorted(METRICS["investigations"].items())]
    lines += [f'deftfolk_sre_bridge_proposals_total{{outcome="{k}"}} {v}' for k, v in sorted(METRICS["proposals"].items())]
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    server_version = "deftfolk-sre-bridge"

    def _send(self, code: int, body: str) -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/healthz":
            return self._send(200, "ok\n")
        if self.path == "/metrics":
            return self._send(200, metrics_text())
        return self._send(404, "not found\n")

    def do_POST(self) -> None:  # noqa: N802
        want = secret("webhook-token")
        got = self.headers.get("Authorization", "")
        if self.path != "/alertmanager" or not want or not hmac.compare_digest(got.encode(), f"Bearer {want}".encode()):
            return self._send(401, "unauthorized\n")
        try:
            size = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(min(size, 1_000_000)) or b"{}")
        except ValueError:
            return self._send(400, "bad json\n")
        for event in handle(payload):
            log(event)
        return self._send(200, "ok\n")

    def log_message(self, fmt: str, *args) -> None:
        pass


def main() -> int:
    if sys.argv[1:] == ["--proposals-take"]:
        with LOCK:
            sys.stdout.write(json.dumps(take_proposals()) + "\n")
        return 0
    if not MM_URL:
        log("MM_URL is not set: alerts will be counted as post errors")
    threading.Thread(target=worker, daemon=True).start()
    server = ThreadingHTTPServer(BIND, Handler)
    log(f"listening on {BIND[0]}:{BIND[1]}; HolmesGPT at {HOLMES_URL}; cap {DAILY_CAP}/day")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
