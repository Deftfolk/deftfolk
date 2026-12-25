"""`deftfolk events forward`: relay the connected repositories' GitHub webhooks to the pod's event bridge (D-161).

Usage: deftfolk_events.py forward | plan     (run through `deploy/bin/deftfolk`, which loads config.env and secrets/)

A Mac behind NAT has no inbound port, so this runs `gh webhook forward` (the official GitHub CLI extension
cli/gh-webhook) once per connected repository, as the owner's gh login: each opens an outbound connection to GitHub,
creates a temporary repository webhook signed with the install's secret (secrets/github-events.env) and posts every
delivery to http://127.0.0.1:$DEFTFOLK_EVENTS_PORT/github, where the bridge verifies the signature. A forwarder that
exits is started again after a growing pause. GitHub supports webhook forwarding for testing and development only, and
one forwarder per repository at a time; while it is down, the workflows' 5-minute poll covers everything.

Off unless DEFTFOLK_GITHUB_EVENTS=1: then `forward` starts nothing and exits 0. The secret is passed to gh as its
--secret flag (gh sets it on the temporary webhook); it is never printed: `plan` shows it redacted.
"""
import os
import re
import signal
import subprocess
import sys
import time

EVENTS = "issues,issue_comment,pull_request,pull_request_review,check_run,workflow_run"  # crew/process/events.py
SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
BACKOFF = (5, 15, 60, 300)  # seconds before a forwarder that exited starts again


def enabled(environ=os.environ):
    return environ.get("DEFTFOLK_GITHUB_EVENTS", "").strip() == "1"


def commands(environ=os.environ):
    """One `gh webhook forward` per connected repository."""
    port = environ.get("DEFTFOLK_EVENTS_PORT", "8790").strip() or "8790"
    secret = environ.get("DEFTFOLK_GITHUB_EVENTS_SECRET", "").strip()
    repos = [r for r in environ.get("CONNECTED_REPOS", "").strip('"').split() if SLUG.fullmatch(r)]
    return [["gh", "webhook", "forward", f"--repo={r}", f"--events={EVENTS}", f"--url=http://127.0.0.1:{port}/github",
             f"--secret={secret}"] for r in repos]


def redacted(cmd):
    return [re.sub(r"^--secret=.+$", "--secret=<secrets/github-events.env>", a) for a in cmd]


def forward(environ=os.environ, popen=subprocess.Popen, sleep=time.sleep, rounds=None):
    """Supervise the forwarders until stopped (launchd's KeepAlive restarts this command itself)."""
    if not enabled(environ):
        print("deftfolk: GitHub events are off (DEFTFOLK_GITHUB_EVENTS is not 1); the workflows poll every 5 minutes")
        return 0
    if len(environ.get("DEFTFOLK_GITHUB_EVENTS_SECRET", "").strip()) < 32:
        sys.exit("deftfolk: no webhook secret in secrets/github-events.env; run 'deftfolk up' once to create it")
    cmds = commands(environ)
    if not cmds:
        sys.exit("deftfolk: no connected repositories (CONNECTED_REPOS in config.env)")
    if subprocess.run(["gh", "webhook", "--help"], capture_output=True).returncode != 0:
        sys.exit("deftfolk: the gh webhook extension is missing: gh extension install cli/gh-webhook")
    procs, failures, started = {}, {}, {}
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    n = 0
    try:
        while not stop and (rounds is None or n < rounds):
            n += 1
            for i, cmd in enumerate(cmds):
                p = procs.get(i)
                if p is not None and p.poll() is None:
                    continue
                if p is not None:  # it exited: a quick exit counts as a failure, a long run resets the count
                    failures[i] = 0 if time.monotonic() - started[i] > 600 else failures.get(i, 0) + 1
                    pause = BACKOFF[min(failures[i], len(BACKOFF) - 1)]
                    print(f"deftfolk: forwarder for {cmd[3][7:]} exited ({p.returncode}); polling covers; again in {pause}s")
                    sleep(pause)
                print("deftfolk: " + " ".join(redacted(cmd)))
                procs[i], started[i] = popen(cmd), time.monotonic()
            sleep(5)
    finally:
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
    return 0


def main(argv):
    if argv[1:2] == ["plan"]:
        print("on" if enabled() else "off (set DEFTFOLK_GITHUB_EVENTS=1 in config.env)")
        for cmd in commands():
            print(" ".join(redacted(cmd)))
        return 0
    if argv[1:2] == ["forward"]:
        return forward()
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
