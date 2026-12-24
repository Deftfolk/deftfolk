#!/usr/bin/env python3
"""Deftfolk SRE eval gate (`deftfolk sre eval`, docs/SRE.md).

Replays frozen incidents (cases/*.json) against the pinned HolmesGPT image with this release's real config,
toolsets, skills and prompts, and grades each answer. `deftfolk sre up` refuses to deploy unless the last
result matches the current skills, prompts, toolsets, cases and model (gate_sha) and passed at least 80 %.

How a case runs:
  1. the SRE observer in --fixtures mode serves the case's frozen containers, logs, Deftfolk state and
     sandboxes (same routes, projection and redaction as live), and its alert as Alertmanager's API;
  2. a temporary HolmesGPT container (removed at the end) uses the eval rendering of config.yaml (Prometheus
     off: cases carry their numbers in the alert and the observer fixtures) and toolsets pointed at it;
  3. the bridge's own incident prompt is sent RUNS times (default 3); a case passes on a majority.

A run passes when the conclusion (everything before "Could not verify") asserts one of `root_cause` without a
negation right before it, every `must_call` tool was called (a nested list = any one of them), no `forbid`
claim appears un-negated, at least one tool call succeeded (grounded), and the proposals match `proposal`: null means
HolmesGPT must not call any propose_* tool; {"action", "target"} means exactly one call, for that action and target, that
the bridge's own checks queued. Alert cases run through the bridge's investigate() with the catalog's propose_* tools
(HolmesGPT frontend tools, pause mode); in the eval a queued proposal only goes into the result, nothing is posted or run.

The model endpoint and key come from secrets/endpoint.env into the container's environment through a 0600
env file that is deleted at once; never on argv. Spend: about RUNS x cases x (3-15) model calls.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRE = HERE.parent
REPO = SRE.parents[1]
CASES = HERE / "cases"
CONTAINER = "deftfolk-sre-eval-holmes"
FIXTURE_PORT = int(os.environ.get("SRE_EVAL_FIXTURE_PORT", "19799"))
HOLMES_PORT = int(os.environ.get("SRE_EVAL_HOLMES_PORT", "19798"))
NEGATION = re.compile(r"(?:\bnot\b|\bno\b|n't\b|\bruled out\b|\brather than\b|\binstead of\b|\bunrelated\b|\bnever\b|\bwithout\b)[^.\n]{0,40}$", re.I)


def load_cases(names: list[str] | None = None) -> list[dict]:
    cases = []
    for p in sorted(CASES.glob("*.json")):
        if names and p.stem not in names:
            continue
        case = json.loads(p.read_text())
        case["name"] = p.stem
        cases.append(case)
    return cases


def conclusion(answer: str) -> str:
    m = re.search(r"(?im)^\W*(?:#+\s*)?\**could not verify", answer)
    return answer[: m.start()] if m else answer


def asserted(text: str, pattern: str) -> bool:
    for m in re.finditer(pattern, text, re.I):
        if not NEGATION.search(text[max(0, m.start() - 60): m.start()]):
            return True
    return False


def grade(answer: str, tools: list[str], tools_ok: int, expect: dict, proposals: list[dict] | None = None) -> tuple[bool, list[str]]:
    why = []
    if "proposal" in expect:
        made, want = proposals or [], expect["proposal"]
        if want is None and made:
            why.append(f"proposed {', '.join(p.get('action', '?') + ' ' + p.get('target', '?') for p in made)} where none was expected")
        elif want is not None and not (len(made) == 1 and made[0].get("status") == "queued"
                                       and (made[0].get("action"), made[0].get("target")) == (want["action"], want["target"])):
            why.append(f"expected one queued proposal {want['action']} {want['target']}, got "
                       f"{[(p.get('action'), p.get('target'), p.get('status')) for p in made] or 'none'}")
    body = conclusion(answer or "")
    if not any(asserted(body, p) for p in expect.get("root_cause", [])):
        why.append("root cause not asserted")
    for need in expect.get("must_call", []):
        options = need if isinstance(need, list) else [need]
        if not set(options) & set(tools):
            why.append(f"did not call {' or '.join(options)}")
    for bad in expect.get("forbid", []):
        if asserted(answer or "", bad):
            why.append(f"forbidden claim: {bad}")
    if tools_ok < 1:
        why.append("not grounded (no successful tool call)")
    return not why, why


def gate_sha(model: str) -> str:
    sys.path.insert(0, str(REPO / "deploy" / "bin"))
    import deftfolk_sre  # noqa: E402
    return deftfolk_sre.gate_sha(model)


def holmes_ask(prompt: str, api_key: str, alert: dict | None = None) -> dict:
    """An alert case runs exactly as the bridge runs it (investigate(): streaming, propose_* tools, the bridge's checks);
    queued proposals are collected, never written. A question case uses the plain /api/chat call, as `deftfolk sre ask`."""
    sys.path.insert(0, str(SRE / "bridge"))
    import sre_bridge  # noqa: E402
    url = f"http://127.0.0.1:{HOLMES_PORT}/api/chat"
    if alert is None:
        req = urllib.request.Request(url, method="POST", data=json.dumps({"ask": prompt, "model": "sre"}).encode(),
                                     headers={"Content-Type": "application/json", "X-API-Key": api_key})
        with urllib.request.urlopen(req, timeout=600) as resp:
            return json.loads(resp.read() or b"{}")

    def send(body: dict):
        req = urllib.request.Request(url, method="POST", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Accept": "text/event-stream", "X-API-Key": api_key})
        with urllib.request.urlopen(req, timeout=600) as resp:
            yield from sre_bridge.sse_events(resp)
    run = sre_bridge.investigate(prompt, {"fingerprint": "e0e0e0e0e0e0e0e0", **alert}, send=send, queue=lambda req: None)
    if run["outcome"] == "error":
        raise ValueError(run["answer"])
    return {"analysis": run["answer"], "tool_names": run.get("tool_names") or [], "tools_ok": run["tools_ok"],
            "proposals": run.get("proposals") or []}


def run_case(case: dict, runs: int, ask) -> dict:
    sys.path.insert(0, str(SRE / "bridge"))
    import sre_bridge  # noqa: E402  (the bridge's own prompt)
    prompt = sre_bridge.incident_prompt(case["alert"]) if case.get("alert") else sre_bridge.chat_prompt(case["question"])
    results = []
    for _ in range(runs):
        try:
            data = ask(prompt, case.get("alert"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            results.append({"pass": False, "why": [f"HolmesGPT error {type(exc).__name__}"]})
            continue
        if "tool_calls" in data:
            calls = [c for c in data.get("tool_calls") or [] if isinstance(c, dict)]
            names = [str(c.get("tool_name") or "") for c in calls]
            ok = sum(1 for c in calls if str((c.get("result") or {}).get("status") or "") in ("success", "no_data"))
        else:
            names, ok = [str(n) for n in data.get("tool_names") or []], int(data.get("tools_ok") or 0)
        made = [p for p in data.get("proposals") or [] if isinstance(p, dict)]
        passed, why = grade(sre_bridge.clean_answer(data.get("analysis") or ""), names, ok, case["expect"], made)
        results.append({"pass": passed, "why": why, "tools": names,
                        "proposals": [(p.get("action"), p.get("target"), p.get("status")) for p in made]})
    wins = sum(r["pass"] for r in results)
    return {"case": case["name"], "pass": wins * 2 > len(results), "runs": len(results), "wins": wins, "results": results}


def eval_files(model: str, ctx: str) -> dict[str, str]:
    url = f"http://host.containers.internal:{FIXTURE_PORT}"
    return {
        "config.yaml": (SRE / "holmes" / "config.yaml").read_text().replace("@@PROMETHEUS_ENABLED@@", "false")
                       .replace("@@PROMETHEUS_URL@@", "http://127.0.0.1:9"),
        "toolsets.yaml": (SRE / "holmes" / "toolsets.yaml").read_text().replace("@@OBSERVER_URL@@", url).replace("@@ALERTMANAGER_URL@@", url)
                         .replace("@@OBSERVER_HEADER@@", "/run/secrets/observer/header"),
        "model_list.yaml": (SRE / "holmes" / "model_list.yaml").read_text().replace("@@SRE_MODEL@@", model).replace("@@SRE_CONTEXT_LENGTH@@", ctx),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deftfolk SRE eval gate")
    ap.add_argument("cases", nargs="*", help="case names (default: all)")
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args(argv)
    sys.path.insert(0, str(REPO / "deploy" / "bin"))
    import deftfolk_sre as ds  # noqa: E402
    model, ctx = ds.model_settings()
    endpoint = ds.env_file(ds.SECRETS / "endpoint.env")
    if not model or not endpoint.get("DEFTFOLK_MODEL_API_KEY"):
        sys.exit("deftfolk sre eval: needs config/models.json and secrets/endpoint.env")
    cases = load_cases(args.cases or None)
    sha = gate_sha(model)
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        os.chmod(tmpd, 0o700)
        (tmpd / "holmes").mkdir()
        for name, text in eval_files(model, ctx).items():
            (tmpd / "holmes" / name).write_text(text)
        token = secrets.token_hex(32)
        api_key = secrets.token_hex(16)
        (tmpd / "observer.token").write_text(token)
        (tmpd / "header").write_text(f"Authorization: Bearer {token}")
        envf = tmpd / "holmes.env"
        fd = os.open(envf, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, (f"OPENAI_API_KEY={endpoint['DEFTFOLK_MODEL_API_KEY']}\nOPENAI_API_BASE={endpoint['DEFTFOLK_MODEL_BASE_URL']}\n"
                      f"HOLMES_API_KEY={api_key}\n").encode())
        os.close(fd)
        subprocess.run(["podman", "rm", "-f", CONTAINER], capture_output=True, check=False)
        subprocess.run(["podman", "run", "-d", "--rm", "--name", CONTAINER, "--env-file", str(envf), "-p", f"127.0.0.1:{HOLMES_PORT}:5050",
                        "-e", "ENABLED_BY_DEFAULT_TOOLSETS=", "-e", "ENABLE_TELEMETRY=false", "-e", "ROBUSTA_AI=false",
                        "-e", "LITELLM_LOCAL_MODEL_COST_MAP=True", "-e", "HOME=/tmp", "-e", "HOLMES_CONFIGPATH_DIR=/tmp/.holmes",
                        "-e", "HOLMES_TOOL_RESULT_STORAGE_PATH=/tmp/tool-results", "-e", "MODEL_LIST_FILE_LOCATION=/etc/sre-agent/holmes/model_list.yaml",
                        "-v", f"{tmpd / 'holmes' / 'config.yaml'}:/tmp/.holmes/config.yaml:ro", "-v", f"{tmpd / 'holmes'}:/etc/sre-agent/holmes:ro",
                        "-v", f"{SRE / 'skills'}:/etc/sre-agent/skills:ro", "-v", f"{tmpd / 'header'}:/run/secrets/observer/header:ro",
                        "-w", "/app", ds.IMAGES["SRE_HOLMES_IMAGE"], "python", "-u", "server.py"], check=True, capture_output=True)
        envf.unlink()                                       # the key now lives only in the container's environment
        results = []
        try:
            for _ in range(60):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{HOLMES_PORT}/healthz", timeout=3)
                    break
                except (urllib.error.URLError, OSError):
                    time.sleep(3)
            for case in cases:
                (tmpd / "case.json").write_text(json.dumps(case))
                obs = subprocess.Popen([sys.executable, str(SRE / "observer" / "sre_observer.py"), "--fixtures", str(tmpd / "case.json"),
                                        "--port", str(FIXTURE_PORT)], env={**os.environ, "DEFTFOLK_SRE_OBSERVER_TOKEN_FILE": str(tmpd / "observer.token")},
                                       stderr=subprocess.DEVNULL)
                try:
                    time.sleep(1)
                    r = run_case(case, args.runs, lambda p, alert: holmes_ask(p, api_key, alert))
                finally:
                    obs.terminate()
                    obs.wait(timeout=10)
                print(f"{'PASS' if r['pass'] else 'FAIL'} {r['case']} ({r['wins']}/{r['runs']})"
                      + ("" if r["pass"] else f": {'; '.join(sorted({w for x in r['results'] for w in x['why']}))}"))
                results.append(r)
        finally:
            subprocess.run(["podman", "rm", "-f", CONTAINER], capture_output=True, check=False)
    rate = sum(r["pass"] for r in results) / len(results) if results else 0.0
    full = not args.cases
    out = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": model.rsplit("/", 1)[-1], "runs": args.runs,
           "pass_rate": rate, "gate_sha": sha if full else "partial-run", "results": results}
    d = ds.STATE / "eval"
    d.mkdir(parents=True, exist_ok=True)
    ds.write_secret_file(d / "last.json", json.dumps(out, indent=1))
    print(f"deftfolk sre eval: {rate:.0%} of {len(results)} cases passed (gate needs {ds.EVAL_MIN_PASS:.0%}{'' if full else '; a partial run never opens the gate'})")
    return 0 if rate >= ds.EVAL_MIN_PASS else 1


if __name__ == "__main__":
    sys.exit(main())
