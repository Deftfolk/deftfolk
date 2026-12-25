"""Deterministic health checks for `deftfolk heartbeat` beyond "is it running" (live 2026-12-25).

During a failed upgrade's rollback the old `configure` ran for about nine hours, and earlier the worker had
crash-looped more than 5,000 times, and the heartbeat stayed green: every container showed as running at the moment
it looked. Two checks close that gap, each a fixed reason the heartbeat reports as unhealthy (the macOS notification,
or HEARTBEAT_URL's /fail):

- restarts: a container restarted more than RESTART_LIMIT times within RESTART_WINDOW. Podman's RestartCount only
  grows, so each heartbeat records a sample (container id, count, time) in $DEFTFOLK_DIR/run/restarts.json and
  compares with the oldest sample in the window; a new container id (recreated by `up`) starts over.
- long runs: a `deftfolk upgrade` or `deftfolk configure` (or `deftfolk_configure.py`) process older than LONG_RUN.
- exited: any container of the pod (not only the ones the heartbeat names) that has exited or died, other than the
  pod's infra container and the ones stopped on purpose (the stop switch, a sandboxed Hermes), which the heartbeat
  passes as the third argument (live 2026-12-25: the searxng container exited and stayed down unnoticed).

Prints one reason per line and exits 1 when unhealthy, exits 0 silently otherwise. A check it cannot run (podman or ps
unavailable, an unreadable state file) reports nothing: the heartbeat's own container checks still apply. No secret is
read; reasons are fixed text, container names and minutes only (never a process's command line).
"""
import json
import os
import re
import subprocess
import sys
import time

CONTAINERS = ("worker", "hermes")
RESTART_WINDOW = 3600  # seconds
RESTART_LIMIT = 5  # restarts within the window
LONG_RUN = 45 * 60  # seconds an upgrade or configure may run
LONG_COMMAND = re.compile(r"(?:^|[\s/])deftfolk[ \t]+(?:upgrade|configure)\b|(?:^|[\s/])deftfolk_configure\.py\b")
ETIME = re.compile(r"^(?:(?:(\d+)-)?(\d+):)?(\d+):(\d+)$")


def etime_seconds(value):
    """`ps -o etime` ([[dd-]hh:]mm:ss) in seconds, or None."""
    m = ETIME.match(value.strip())
    if not m:
        return None
    days, hours, minutes, seconds = (int(g or 0) for g in m.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def long_runs(ps_lines, bound=LONG_RUN):
    """Reasons for upgrade or configure processes older than `bound`, from `ps -axo etime=,command=` lines."""
    reasons = []
    for line in ps_lines:
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not LONG_COMMAND.search(parts[1]):
            continue
        age = etime_seconds(parts[0])
        if age is not None and age > bound:
            kind = "upgrade" if re.search(r"deftfolk[ \t]+upgrade\b", parts[1]) else "configure"
            reasons.append(f"a deftfolk {kind} has been running for {age // 60} minutes (bound {bound // 60})")
    return sorted(set(reasons))


def restarts(state, name, cid, count, now, window=RESTART_WINDOW, limit=RESTART_LIMIT):
    """(new state, reason or "") for one container's restart count. `state` maps a container name to its samples
    [[time, id, count], ...]; samples older than the window, or of another container id, are dropped."""
    samples = [s for s in state.get(name) or [] if isinstance(s, list) and len(s) == 3 and s[1] == cid
               and isinstance(s[0], (int, float)) and isinstance(s[2], int) and now - s[0] <= window and s[2] <= count]
    reason = ""
    if samples and count - samples[0][2] > limit:
        reason = (f"{name} restarted {count - samples[0][2]} times in the last "
                  f"{max(1, int(now - samples[0][0]) // 60)} minutes (limit {limit} in {window // 60})")
    return {**state, name: (samples + [[now, cid, count]])[-100:]}, reason


DOWN_STATES = ("exited", "stopped", "dead")


def exited(pod, ps_lines, expected_down=()):
    """Reasons for containers of `pod` that are down unexpectedly, from `podman ps -a --format
    '{{.Names}} {{.State}} {{.ExitCode}}'` lines. Names are reported without the pod prefix."""
    reasons = []
    for line in ps_lines:
        parts = line.split()
        if len(parts) < 2 or not parts[0].startswith(pod + "-"):
            continue
        name, state = parts[0][len(pod) + 1:], parts[1].lower()
        if name == "infra" or name in expected_down or state not in DOWN_STATES:
            continue
        code = parts[2] if len(parts) > 2 and parts[2].lstrip("-").isdigit() else "?"
        reasons.append(f"{name} has exited (code {code})")
    return sorted(set(reasons))


def run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def main(argv):
    pod, state_path = argv[1], argv[2]
    now = time.time()
    reasons = []
    try:
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
        state = state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        state = {}
    for name in CONTAINERS:
        out = run(["podman", "inspect", "--format", "{{.Id}} {{.RestartCount}}", f"{pod}-{name}"])
        parts = (out or "").split()
        if len(parts) == 2 and parts[1].isdigit():
            state, reason = restarts(state, name, parts[0], int(parts[1]), now)
            if reason:
                reasons.append(reason)
    try:
        os.makedirs(os.path.dirname(state_path), exist_ok=True)
        with open(state_path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(state_path + ".tmp", state_path)
    except OSError:
        pass
    out = run(["podman", "ps", "-a", "--filter", f"pod={pod}", "--format", "{{.Names}} {{.State}} {{.ExitCode}}"])
    reasons += exited(pod, (out or "").splitlines(), (argv[3] if len(argv) > 3 else "").split())
    reasons += long_runs((run(["ps", "-axo", "etime=,command="]) or "").splitlines())
    for reason in reasons:
        print(reason)
    return 1 if reasons else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
