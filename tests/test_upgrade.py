"""D-119: the crew runs from a pinned release, and `deftfolk upgrade` tests a ref before switching to it.

Offline: git, make, podman and the configure step are fakes on PATH; nothing touches the live stack.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "deploy/bin/deftfolk"
FAKES = {
    # clone remembers the source; checkout copies <source>/<ref>/ in; rev-parse derives a sha from the ref
    "git": r'''[ "$1" = clone ] && { echo "$3" > "$4/.src"; exit 0; }
d="$2"; shift 2; while [ "${1#-}" != "$1" ] || [ "$1" = advice.detachedHead=false ]; do shift; done
case "$1" in
  checkout) ref="${@: -1}"; ref="${ref%^\{commit\}}"; src="$(cat "$d/.src")"
            [ -d "$src/$ref" ] || exit 1; cp -R "$src/$ref/." "$d/"; echo "$ref" > "$d/.ref" ;;
  rev-parse) printf '%s' "$(cat "$d/.ref")" | shasum | cut -c1-12 ;;
  *) exit 1 ;;
esac''',
    "make": r'''[ ! -e "$2/crew/FAILS_TESTS" ]''',
    "podman": r'''echo "podman $*" >> "$LOG"; [ "$1 $2" != "kube play" ] || cat > "$LOG.pod"''',
    "openssl": "echo 00",
    # intercept only the configure step; every other python3 call is the real interpreter
    "python3": r'''case "$1" in *deftfolk_configure.py) echo "configure $CREW_DIR" >> "$LOG"; [ ! -e "$CREW_DIR/BREAKS_CONFIGURE" ]; exit ;; esac
exec "$REAL_PY" "$@"''',
}


class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home, self.src, fakes = root / "home", root / "src", root / "bin"
        for d in (self.home / "secrets/hermes-apps", fakes):
            d.mkdir(parents=True)
        (self.home / "config.env").write_text("HERMES_IMAGE=localhost/hermes:test\n")
        (self.home / "secrets/mattermost.env").write_text("MM_DB_PASSWORD=x\n")
        for name, body in FAKES.items():
            (fakes / name).write_text("#!/usr/bin/env bash\n" + body + "\n")
            (fakes / name).chmod(0o755)
        self.log = root / "log"
        self.env = {**os.environ, "PATH": f"{fakes}:{os.environ['PATH']}", "DEFTFOLK_DIR": str(self.home),
                    "DEFTFOLK_SOURCE": str(self.src), "LOG": str(self.log), "REAL_PY": sys.executable}
        self.env.pop("DEFTFOLK_CREW_REF", None)

    def release(self, ref, *markers):
        crew = self.src / ref / "crew"
        (crew / "hermes").mkdir(parents=True)
        (crew / "hermes/profiles.json").write_text('{"profiles": {}}')
        for m in markers:
            (crew / m).write_text("")

    def cli(self, *args, **env):
        self.log.write_text("")
        return subprocess.run([str(CLI), *args], capture_output=True, text=True, env={**self.env, **env})

    def pin(self):
        return Path(os.readlink(self.home / "crew-current")).name

    def upgrade_ok(self, ref):
        r = self.cli("upgrade", ref)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_pin_is_used_for_mounts(self):
        self.release("v1")
        self.assertIn("no crew release pinned", self.cli("up").stderr, "nothing runs from the working copy by default")
        self.upgrade_ok("v1")
        self.assertTrue(self.pin().startswith("v1@"))
        r = self.cli("up")
        self.assertEqual(r.returncode, 0, r.stderr)
        mounts = [line for line in Path(f"{self.log}.pod").read_text().splitlines() if "hostPath" in line and "crew" in line]
        self.assertTrue(mounts)
        release = str(self.home / "releases" / self.pin() / "crew")
        self.assertTrue(all(release in line for line in mounts), mounts)
        self.assertIn(f"crew release: {self.pin()}", self.cli("status").stdout)

    def test_worktree_escape_hatch_is_explicit(self):
        r = self.cli("up", DEFTFOLK_CREW_REF="worktree")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(str(CLI.parents[2] / "crew/personas"), Path(f"{self.log}.pod").read_text())
        self.assertIn("worktree", self.cli("status", DEFTFOLK_CREW_REF="worktree").stdout)

    def test_refuses_a_ref_whose_tests_fail(self):
        self.release("v1")
        self.release("v2", "FAILS_TESTS")
        self.upgrade_ok("v1")
        before = self.pin()
        r = self.cli("upgrade", "v2")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("conformance tests failed", r.stderr)
        self.assertEqual(self.pin(), before)
        self.assertNotIn("configure", self.log.read_text())
        self.assertFalse(list((self.home / "releases").glob("v2*")))

    def test_upgrade_applies_and_rolls_back(self):
        self.release("v1")
        self.release("v2")
        self.release("v3", "BREAKS_CONFIGURE")
        self.upgrade_ok("v1")
        self.upgrade_ok("v2")
        self.assertTrue(self.pin().startswith("v2@"))
        self.assertIn("kube play", self.log.read_text(), "new mounts need a new pod")
        self.assertIn(f"configure {self.home}/releases/{self.pin()}/crew", self.log.read_text())
        r = self.cli("upgrade", "v3")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("rolled back", r.stderr)
        self.assertTrue(self.pin().startswith("v2@"))
        configured = [line for line in self.log.read_text().splitlines() if line.startswith("configure")]
        self.assertEqual([c.split("/releases/")[1].split("@")[0] for c in configured], ["v3", "v2"])

    def test_bad_refs(self):
        for ref in ("", "../x", "-x", "missing"):
            self.assertNotEqual(self.cli("upgrade", ref).returncode, 0, ref)
        self.assertFalse((self.home / "crew-current").exists())
        self.assertNotEqual(self.cli("upgrade", "v1", DEFTFOLK_CREW_REF="worktree").returncode, 0)


if __name__ == "__main__":
    unittest.main()
