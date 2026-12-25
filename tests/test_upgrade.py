"""D-119: the crew and the stack run from a pinned release, and `deftfolk upgrade` tests a ref before switching to it.

Offline: the source is a real local git repository; make, podman, curl and the configure and connect steps are fakes on
PATH. Nothing touches the live stack.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "deploy/bin/deftfolk"
TOKEN = "ghp_" + "A1b2" * 9
FAKES = {
    # The trusted tests: runs under env -i, so it logs next to itself. Fails when the candidate says so.
    "make": r'''log="$(dirname "$0")/../make.log"; { echo "ARGS $*"; env | sort | sed 's/^/ENV /'; } > "$log"
rel=""; for a in "$@"; do case "$a" in CHECK_RELEASE=*) rel="${a#CHECK_RELEASE=}" ;; esac; done
[ -n "$rel" ] || exit 2
if [ -e "$rel/crew/FAILS_TESTS" ]; then echo "FAIL: test_x"; echo "leaked ''' + TOKEN + r''' in a traceback"; exit 1; fi''',
    "podman": r'''echo "podman $*" >> "$LOG"
case "$1 $2" in "kube play") cat > "$LOG.pod" ;; "pod ps") echo Running ;; "ps --filter") echo deftfolk-x ;;
  "ps -a") [ -z "${PODPS_OUT:-}" ] || printf '%s\n' "$PODPS_OUT" ;;
  "inspect --format") [ -z "${INSPECT_OUT:-}" ] || echo "$INSPECT_OUT" ;; esac''',
    # the process list the heartbeat reads (deftfolk_health.py); empty unless a test sets PS_OUT
    "ps": r'''[ -z "${PS_OUT:-}" ] || printf '%s\n' "$PS_OUT"''',
    "curl": r'''echo "curl $*" >> "$LOG"''',
    "openssl": "echo 00",
    # intercept only the configure and connect steps; every other python3 call is the real interpreter
    "python3": r'''case "$1" in
  *deftfolk_configure.py) echo "configure-$2 $CREW_DIR $1" >> "$LOG"; [ "$2" != hermes ] || [ ! -e "$CREW_DIR/BREAKS_CONFIGURE" ]; exit ;;
  *deftfolk_connect.py) echo "connect $2 $3 $CREW_DIR" >> "$LOG"; exit ;;
esac
exec "$REAL_PY" "$@"''',
}
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]


class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.root, self.home, self.src, fakes = root, root / "home", root / "src", root / "bin"
        for d in (self.home / "secrets/hermes-apps", self.home / "secrets/apps", fakes, self.src):
            d.mkdir(parents=True)
        (self.home / "config.env").write_text("HERMES_IMAGE=localhost/hermes:test\n")
        (self.home / "secrets/mattermost.env").write_text("MM_DB_PASSWORD=x\n")
        (self.home / "secrets/hermes-apps/chief-of-staff.pem").write_text("key\n")  # the pod mounts it as a file
        (self.home / "secrets/apps/chief-of-staff.json").write_text("{}\n")  # and the worker its ids (D-150)
        for name, body in FAKES.items():
            (fakes / name).write_text("#!/usr/bin/env bash\n" + body + "\n")
            (fakes / name).chmod(0o755)
        self.log = root / "log"
        # HOME too: `upgrade` re-converges an installed SRE agent found under ~ (D-164); never the real one here
        (root / "user").mkdir()
        self.env = {**os.environ, "HOME": str(root / "user"), "PATH": f"{fakes}:{os.environ['PATH']}", "DEFTFOLK_DIR": str(self.home),
                    "DEFTFOLK_SOURCE": str(self.src), "LOG": str(self.log), "REAL_PY": sys.executable,
                    "GH_TOKEN": TOKEN, "DEFTFOLK_MODEL_API_KEY": "sk-" + "x" * 40}
        for k in ("DEFTFOLK_CREW_REF", "DEFTFOLK_DELEGATED", "CREW_DIR"):
            self.env.pop(k, None)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run([*GIT, "-C", str(self.src), *args], capture_output=True, text=True, check=True).stdout.strip()

    def release(self, ref, *markers, branch="main", tag=True):
        """Commit a release (crew pack plus this tree's deploy/, its pod YAML marked with the ref) and tag it."""
        if branch != "main":
            self.git("checkout", "-q", "-B", branch, "main")
        for part in ("crew", "deploy"):
            shutil.rmtree(self.src / part, ignore_errors=True)
        shutil.copytree(ROOT / "deploy", self.src / "deploy")
        with open(self.src / "deploy/kube/deftfolk.yaml", "a") as f:
            f.write(f"\n# release {ref}\n")
        crew = self.src / "crew"
        (crew / "hermes").mkdir(parents=True)
        (crew / "hermes/profiles.json").write_text('{"profiles": {}}')
        for m in markers:
            (crew / m).write_text("")
        (self.src / "Makefile").write_text("check:\n\ttouch CANDIDATE_MAKEFILE_RAN\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", ref)
        if tag:
            self.git("tag", ref)
        sha = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-f", "main")
        return sha

    def cli(self, *args, **env):
        self.log.write_text("")
        return subprocess.run([str(CLI), *args], capture_output=True, text=True, env={**self.env, **env})

    def pin(self):
        return Path(os.readlink(self.home / "crew-current")).name

    def upgrade_ok(self, ref):
        r = self.cli("upgrade", ref)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def logged(self, prefix):
        return [line for line in self.log.read_text().splitlines() if line.startswith(prefix)]

    def test_pin_is_used_for_mounts_and_the_stack(self):
        self.release("v1")
        for cmd in ("up", "configure", "refresh", "mattermost-setup"):
            r = self.cli(cmd)
            self.assertNotEqual(r.returncode, 0, cmd)
            self.assertIn("deploy/bin/deftfolk upgrade --latest", r.stderr, f"{cmd}: name the one-time command")
        self.assertIn("upgrade --latest", self.cli("connect", "o/r").stderr)
        self.upgrade_ok("v1")
        self.assertTrue(self.pin().startswith("v1@"))
        r = self.cli("up")
        self.assertEqual(r.returncode, 0, r.stderr)
        pod = Path(f"{self.log}.pod").read_text()
        self.assertIn("# release v1", pod, "H2: the pod YAML comes from the pinned release, not the working copy")
        mounts = [line for line in pod.splitlines() if "hostPath" in line and "crew" in line]
        self.assertTrue(mounts)
        release = self.home / "releases" / self.pin()
        self.assertTrue(all(str(release / "crew") in line for line in mounts), mounts)
        self.cli("configure")
        self.assertEqual(self.logged("configure-hermes"),
                         [f"configure-hermes {release}/crew {release}/deploy/bin/deftfolk_configure.py"],
                         "configure runs from the pinned release")
        self.assertIn(f"crew release: {self.pin()}", self.cli("status").stdout)
        self.assertFalse((self.home / "releases" / self.pin() / "CANDIDATE_MAKEFILE_RAN").exists())

    def test_connect_configures_afterwards(self):  # M4: DEFTFOLK_REPOS reaches Hermes only through configure
        self.release("v1")
        self.upgrade_ok("v1")
        r = self.cli("connect", "o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [line.split()[0] for line in self.log.read_text().splitlines() if line.startswith(("connect", "configure"))]
        self.assertEqual(lines, ["connect", "configure-hermes"])
        self.cli("plan", "o/r")
        self.assertFalse(self.logged("configure"), "plan changes nothing")

    def test_worktree_escape_hatch_is_explicit(self):
        r = self.cli("up", DEFTFOLK_CREW_REF="worktree")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(str(ROOT / "crew/personas"), Path(f"{self.log}.pod").read_text())
        self.assertIn("worktree", self.cli("status", DEFTFOLK_CREW_REF="worktree").stdout)

    def test_trusted_tests_run_on_the_candidate_without_secrets(self):  # audit 3
        self.release("v1")
        self.upgrade_ok("v1")
        make = (self.root / "make.log").read_text().splitlines()
        args = make[0].split()
        self.assertEqual(args[1:4], ["-C", str(ROOT), "check"], "the working copy's Makefile and tests, never the candidate's")
        self.assertRegex(args[4], r"^CHECK_RELEASE=.*/releases/\.fetch\.")
        names = {line[4:].split("=", 1)[0] for line in make if line.startswith("ENV ")}
        self.assertLessEqual(names, {"PATH", "HOME", "LANG", "PWD", "SHLVL", "_", "OLDPWD"}, "only PATH and an empty HOME")
        home = next(line.split("=", 1)[1] for line in make if line.startswith("ENV HOME="))
        self.assertNotEqual(home, os.environ.get("HOME"))
        self.assertNotIn(TOKEN, "\n".join(make))

    def test_refuses_a_ref_whose_tests_fail(self):
        self.release("v1")
        self.release("v2", "FAILS_TESTS")
        self.upgrade_ok("v1")
        before = self.pin()
        r = self.cli("upgrade", "v2")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("conformance tests failed", r.stderr)
        self.assertIn("FAIL: test_x", r.stderr, "the end of the log is shown")
        self.assertNotIn(TOKEN, r.stderr, "token-shaped strings are redacted")
        self.assertIn("[REDACTED]", r.stderr)
        self.assertEqual(self.pin(), before)
        self.assertFalse(self.logged("configure"))
        self.assertFalse(list((self.home / "releases").glob("v2*")))
        self.assertFalse(list((self.home / "releases").glob(".fetch*")), "the clone and its log are deleted")

    def test_upgrade_applies_and_rolls_back(self):
        (self.home / "config.env").write_text("HERMES_IMAGE=localhost/hermes:test\nCONNECTED_REPOS=\"o/r\"\n")
        self.release("v1")
        self.release("v2")
        self.release("v3", "BREAKS_CONFIGURE")
        self.upgrade_ok("v1")
        self.upgrade_ok("v2")
        self.assertTrue(self.pin().startswith("v2@"))
        text = self.log.read_text()
        self.assertIn("kube play", text, "new mounts need a new pod")
        self.assertIn("# release v2", Path(f"{self.log}.pod").read_text())
        # M2: up, wait for Mattermost, mattermost-setup, configure, then refresh the connected repositories
        steps = [line.split()[0] for line in text.splitlines() if re.match(r"(podman kube|curl|configure|connect)", line)]
        # D-160: up renders the profiles' ConfigMap and Secret before it plays the pod
        self.assertEqual(steps, ["configure-render-kube", "podman", "curl", "configure-mattermost", "configure-hermes", "connect"])
        self.assertIn(f"configure-hermes {self.home}/releases/{self.pin()}/crew", text)
        self.assertIn(f"connect connect o/r {self.home}/releases/{self.pin()}/crew", text)
        r = self.cli("upgrade", "v3")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("rolled back", r.stderr)
        self.assertTrue(self.pin().startswith("v2@"))
        configured = self.logged("configure-hermes")
        self.assertEqual([c.split("/releases/")[1].split("@")[0] for c in configured], ["v3", "v2"])
        self.assertIn("# release v2", Path(f"{self.log}.pod").read_text(), "the rollback renders the old release's YAML")

    def test_latest_pins_origin_main_by_full_sha(self):  # H1: no tag exists yet
        self.release("v1", tag=False)
        sha = self.release("v2", tag=False)
        self.upgrade_ok("--latest")
        self.assertEqual(self.pin(), f"main@{sha[:12]}")
        self.upgrade_ok(sha)
        self.assertEqual(self.pin(), f"commit@{sha[:12]}")

    def test_bad_refs(self):  # audit 3: only a tag or a full SHA reachable from origin/main
        good = self.release("v1")
        unmerged = self.release("vbad", branch="feature")
        for ref, why in (("", "usage"), ("../x", "usage"), ("-x", "usage"), ("missing", "not a tag or commit"),
                         ("feature", "not a tag or commit"), ("main", "not a tag or commit"),
                         (good[:12], "full 40-character"), (good[:7], "full 40-character"),
                         ("vbad", "not reachable from origin/main"), (unmerged, "not reachable from origin/main"),
                         ("f" * 40, "not a tag or commit")):
            r = self.cli("upgrade", ref)
            self.assertNotEqual(r.returncode, 0, ref)
            self.assertIn(why, r.stderr, ref)
        self.assertFalse((self.home / "crew-current").exists())
        self.assertFalse((self.root / "make.log").exists(), "nothing unreachable is ever tested or run")
        self.assertNotEqual(self.cli("upgrade", "v1", DEFTFOLK_CREW_REF="worktree").returncode, 0)

    def test_heartbeat_needs_a_pin(self):  # M3
        r = self.cli("heartbeat")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("upgrade --latest", r.stderr)
        self.release("v1")
        self.upgrade_ok("v1")
        r = self.cli("heartbeat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("healthy", r.stdout)

    def test_heartbeat_reports_a_crash_loop_and_a_long_configure(self):  # live 2026-12-25: 9 hours unnoticed
        self.release("v1")
        self.upgrade_ok("v1")
        state = self.home / "run/restarts.json"
        r = self.cli("heartbeat", INSPECT_OUT="cid1 4")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(state.exists(), "the first sample is recorded")
        r = self.cli("heartbeat", INSPECT_OUT="cid1 5000")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unhealthy: worker restarted 4996 times", r.stderr)
        self.assertIn("hermes restarted 4996 times", r.stderr)
        self.assertNotIn("curl -fsS -m 10 -o /dev/null http", self.log.read_text(), "no healthy ping")
        r = self.cli("heartbeat", INSPECT_OUT="cid2 0", HEARTBEAT_URL="https://hc.example/ping/x")
        self.assertEqual(r.returncode, 0, "a recreated container starts over: " + r.stderr)
        state.unlink()
        r = self.cli("heartbeat", HEARTBEAT_URL="https://hc.example/ping/x",
                     PS_OUT=f"09:12:44 /bin/bash {self.home}/releases/v0/deploy/bin/deftfolk configure GH_TOKEN={TOKEN}\n"
                            "   02:00 /bin/bash /x/deploy/bin/deftfolk upgrade v2\n 1:00:00 python3 deftfolk heartbeat")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("a deftfolk configure has been running for 552 minutes (bound 45)", r.stderr)
        self.assertNotIn("upgrade has been running", r.stderr, "two minutes is within the bound")
        self.assertNotIn(TOKEN, r.stderr + self.log.read_text(), "never a command line")
        self.assertIn("/fail", self.log.read_text(), "the reason goes to the existing alert path")
        self.assertIn("--data-raw a deftfolk configure has been running", self.log.read_text())

    def test_heartbeat_reports_an_exited_container(self):  # live 2026-12-25: searxng exited and stayed down unnoticed
        self.release("v1")
        self.upgrade_ok("v1")
        listing = "deftfolk-infra Exited 0\ndeftfolk-searxng Exited 137\ndeftfolk-worker Running 0"
        r = self.cli("heartbeat", PODPS_OUT=listing, HEARTBEAT_URL="https://hc.example/ping/x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unhealthy: searxng has exited (code 137)", r.stderr)
        self.assertNotIn("infra", r.stderr, "the pod's infra container is not a service")
        self.assertIn("--data-raw searxng has exited (code 137)", self.log.read_text())
        r = self.cli("heartbeat", PODPS_OUT="deftfolk-searxng Running 0\ndeftfolk-events Running 0")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_delegation_does_not_recurse(self):
        self.release("v1")
        self.upgrade_ok("v1")
        r = self.cli("configure", DEFTFOLK_DELEGATED="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"{ROOT}/deploy/bin/deftfolk_configure.py", self.log.read_text(),
                      "an already delegated call runs where it is")


class Health(unittest.TestCase):  # deftfolk_health.py: the heartbeat's restart and long-run checks
    def setUp(self):
        sys.path.insert(0, str(ROOT / "deploy/bin"))
        self.addCleanup(sys.path.remove, str(ROOT / "deploy/bin"))
        import deftfolk_health
        self.h = deftfolk_health

    def test_restarts_count_within_the_window_for_one_container(self):
        state, reason = self.h.restarts({}, "worker", "c", 10, 0)
        self.assertEqual(reason, "")
        state, reason = self.h.restarts(state, "worker", "c", 15, 600)
        self.assertEqual(reason, "", "five in the window is the limit, not over it")
        state, reason = self.h.restarts(state, "worker", "c", 16, 1200)
        self.assertEqual(reason, "worker restarted 6 times in the last 20 minutes (limit 5 in 60)")
        state, reason = self.h.restarts(state, "worker", "c", 16, 1200 + 3601)
        self.assertEqual(reason, "", "old samples leave the window")
        _, reason = self.h.restarts(state, "worker", "other", 9000, 5000)
        self.assertEqual(reason, "", "a recreated container starts over")
        _, reason = self.h.restarts({"worker": [["x", "c", 1], [0, "c", "1"], "junk"]}, "worker", "c", 900, 10)
        self.assertEqual(reason, "", "a malformed state file is ignored")

    def test_exited_containers(self):
        lines = ["deftfolk-infra exited 0", "deftfolk-searxng exited 1", "deftfolk-hermes exited 0",
                 "deftfolk-worker running 0", "deftfolk-events dead x", "other-searxng exited 1", "garbage"]
        self.assertEqual(self.h.exited("deftfolk", lines, ("hermes",)),
                         ["events has exited (code ?)", "searxng has exited (code 1)"])
        self.assertEqual(self.h.exited("deftfolk", lines[:3]), ["hermes has exited (code 0)", "searxng has exited (code 1)"])

    def test_long_upgrades_and_configures(self):
        lines = ["46:00 /bin/bash /r/deploy/bin/deftfolk upgrade v2", "01-02:03:04 python3 /r/deploy/bin/deftfolk_configure.py hermes",
                 "44:59 /bin/bash /r/deploy/bin/deftfolk configure", "9-00:00:00 /bin/bash deftfolk heartbeat",
                 "2-00:00:00 vim notes-about-deftfolk-configure.txt", "garbage", "xx:yy deftfolk upgrade"]
        self.assertEqual(self.h.long_runs(lines), ["a deftfolk configure has been running for 1563 minutes (bound 45)",
                                                   "a deftfolk upgrade has been running for 46 minutes (bound 45)"])
        self.assertEqual(self.h.etime_seconds("05"), None)
        self.assertEqual(self.h.etime_seconds("1-00:00:01"), 86401)


class ReleaseCheck(unittest.TestCase):  # audit 3: trusted tests on the candidate's crew/ and deploy/ only
    def setUp(self):
        sys.path.insert(0, str(ROOT / "tests"))
        self.addCleanup(sys.path.remove, str(ROOT / "tests"))
        import release_check
        self.rc = release_check
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cand, self.out = Path(tmp.name) / "cand", Path(tmp.name) / "out"
        for name, text in (("crew/hermes/profiles.json", "{}"), ("deploy/bin/deftfolk", "x"), ("tests/test_evil.py", "evil"),
                           ("Makefile", "check:\n\tevil\n"), ("README.md", "evil")):
            (self.cand / name).parent.mkdir(parents=True, exist_ok=True)
            (self.cand / name).write_text(text)

    def test_overlay_takes_only_crew_and_deploy_from_the_candidate(self):
        self.rc.build(self.cand, self.out)
        self.assertEqual((self.out / "crew/hermes/profiles.json").read_text(), "{}")
        self.assertEqual((self.out / "deploy/bin/deftfolk").read_text(), "x")
        self.assertFalse((self.out / "tests/test_evil.py").exists())
        self.assertEqual((self.out / "Makefile").read_text(), (ROOT / "Makefile").read_text())
        self.assertEqual((self.out / "README.md").read_text(), (ROOT / "README.md").read_text())
        self.assertTrue((self.out / "tests/test_upgrade.py").exists())
        self.assertFalse((self.out / ".local").exists(), "no local instance data in the overlay")

    def test_symlinks_in_a_release_are_refused(self):
        (self.cand / "crew/leak").symlink_to(Path.home())
        with self.assertRaises(SystemExit):
            self.rc.build(self.cand, self.out)

    def test_only_an_explicit_make_variable_selects_a_candidate(self):  # D-119: an inherited value never does
        # Run outside any enclosing make: `deftfolk upgrade` runs this suite under `make check CHECK_RELEASE=...`,
        # and make hands command-line variables to nested makes through MAKEFLAGS.
        clean = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES")}
        explicit = subprocess.run(["make", "-n", "-C", str(ROOT), "check", "CHECK_RELEASE=/x"], capture_output=True, text=True,
                                  env=clean)
        self.assertIn('tests/release_check.py "/x"', explicit.stdout)
        inherited = subprocess.run(["make", "-n", "-C", str(ROOT), "check"], capture_output=True, text=True,
                                   env={**clean, "CHECK_RELEASE": "/x", "CREW_DIR": "/y"})
        self.assertNotIn("release_check", inherited.stdout)
        self.assertIn("CREW_DIR= python3 -m unittest", inherited.stdout)


class LaunchAgents(unittest.TestCase):  # M3, M5
    def test_every_agent_sets_the_instance_directory(self):
        plists = sorted((ROOT / "deploy/launchd").glob("*.plist"))
        self.assertIn("dev.deftfolk.up.plist", [p.name for p in plists])
        for p in plists:
            self.assertIn("<key>DEFTFOLK_DIR</key>", p.read_text(), p.name)
        up = (ROOT / "deploy/launchd/dev.deftfolk.up.plist").read_text().split("<key>ProgramArguments</key>")[1]
        self.assertLess(up.index("podman machine start"), up.index("deftfolk up"))
        skill = (ROOT / ".claude/skills/deftfolk-bringup/SKILL.md").read_text()
        for needle in ("upgrade --latest", "dev.deftfolk.up.plist", "DEFTFOLK_DIR"):
            self.assertIn(needle, skill)

    def test_nightly_backup_and_a_local_unhealthy_alert(self):  # D-136: the assessment found no backup schedule
        backup = (ROOT / "deploy/launchd/dev.deftfolk.backup.plist").read_text()
        self.assertIn("<string>backup</string>", backup)
        self.assertIn("<key>StartCalendarInterval</key>", backup)
        self.assertNotIn("RunAtLoad", backup, "a backup must not run on every login")
        cli = (ROOT / "deploy/bin/deftfolk").read_text()
        self.assertIn("display notification", cli.split("cmd_heartbeat()")[1].split("\n}")[0])
        self.assertIn("dev.deftfolk.backup.plist", (ROOT / ".claude/skills/deftfolk-bringup/SKILL.md").read_text())


if __name__ == "__main__":
    unittest.main()
