"""`deftfolk doctor`, the first-install preflight (docs/install.md): every failure comes with the exact fix, a secret
value is never printed, and it names the one command to run next.

Offline: podman, gh, curl, uname and sysctl are fakes on PATH, HOME is a scratch folder. Nothing touches the live stack.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "deploy/bin/deftfolk"
KEY = "sk-" + "Q" * 40
FAKES = {
    "uname": 'case "$1" in -m) echo arm64 ;; -s) echo Darwin ;; esac',
    "sysctl": "echo 34359738368",
    "gh": '[ "$1 $2" = "auth status" ] && exit "${GH_AUTH_RC:-0}"; exit 1',
    "podman": r'''case "$1 $2" in
  "info --format") [ -n "${PODMAN_MEM:-}" ] && echo "$PODMAN_MEM" || exit 125 ;;
  "pod ps") echo "${POD_STATUS:-}" ;;
  *) echo "unexpected podman $*" >&2; exit 99 ;;
esac''',
    "curl": 'exit "${CURL_RC:-0}"',
    "tailscale": "exit 0",
}
APPS = [k for k in json.loads((ROOT / "crew/apps.json").read_text()) if not k.startswith("_")]


class Doctor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.dir, fakes = self.home / ".deftfolk", self.home / "bin"
        fakes.mkdir()
        for name, body in FAKES.items():
            (fakes / name).write_text("#!/usr/bin/env bash\n" + body + "\n")
            (fakes / name).chmod(0o755)
        self.env = {**os.environ, "PATH": f"{fakes}:{os.environ['PATH']}", "HOME": str(self.home),
                    "DEFTFOLK_DIR": str(self.dir), "PODMAN_MEM": str(16 * 1024 ** 3)}
        for k in ("DEFTFOLK_CREW_REF", "DEFTFOLK_DELEGATED", "CREW_DIR"):
            self.env.pop(k, None)

    def doctor(self, **env):
        return subprocess.run([str(CLI), "doctor"], capture_output=True, text=True, env={**self.env, **env})

    def complete(self):
        """An instance laid out exactly as steps 3 and 4 of docs/install.md say."""
        s = self.dir / "secrets"
        for d in (s / "apps", s / "hermes-apps", self.dir / "config"):
            d.mkdir(parents=True, exist_ok=True)
        (self.dir / "config.env").write_text((ROOT / "deploy/config.example.env").read_text()
                                             .replace("your-github-login", "octo"))
        models = json.loads((ROOT / "crew/models.example.json").read_text())
        models.update({k: v.replace("your-provider/", "acme/").replace("your-endpoint.example", "example.org")
                       for k, v in models.items() if isinstance(v, str)})
        (self.dir / "config/models.json").write_text(json.dumps(models))
        (s / "mattermost.env").write_text("MM_DB_PASSWORD=a\nMM_OWNER_PASSWORD=b\n")
        (s / "restic.pass").write_text("x\n")
        (s / "endpoint.env").write_text(f"DEFTFOLK_MODEL_API_KEY={KEY}\nDEFTFOLK_MODEL_BASE_URL={models['model_base_url']}\n")
        (s / "gh-readonly.token").write_text("github_pat_" + "R" * 30 + "\n")
        for app in APPS:
            (s / "apps" / f"{app}.json").write_text(json.dumps({"client_id": "Iv1abc", "installation_id": 123}))
            (s / "apps" / f"{app}.pem").write_text("-----BEGIN RSA PRIVATE KEY-----\nx\n-----END RSA PRIVATE KEY-----\n")
        for app in ("chief-of-staff", "pm"):
            (s / "hermes-apps" / f"{app}.pem").write_text((s / "apps" / f"{app}.pem").read_text())
        for p in s.rglob("*"):
            p.chmod(0o600 if p.is_file() else 0o700)
        s.chmod(0o700)

    def test_empty_instance_gets_a_fix_for_each_failure(self):
        r = self.doctor()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn(f"cp {ROOT}/deploy/config.example.env {self.dir}/config.env", r.stdout)
        self.assertIn(f"cp {ROOT}/crew/models.example.json {self.dir}/config/models.json", r.stdout)
        self.assertIn(f"mkdir -p {self.dir}/secrets/apps", r.stdout)
        for line in r.stdout.splitlines():
            if line.strip().startswith("FAIL"):
                following = r.stdout.split(line, 1)[1].splitlines()[1]
                self.assertIn("fix:", following, f"no fix printed for: {line}")
        self.assertIn("Next: fix every FAIL", r.stdout)

    def test_complete_instance_passes_and_names_the_next_command(self):
        self.complete()
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("FAIL", r.stdout)
        self.assertIn("Next: deploy/bin/deftfolk upgrade --latest", r.stdout)
        self.assertIn("only the estimated `*` price", r.stdout)  # the example's estimate is a warning, not a failure

    def test_next_step_follows_the_install_order(self):
        self.complete()
        (self.dir / "crew-current").symlink_to(ROOT)  # anything with crew/hermes/profiles.json counts as pinned
        self.assertIn("Next: deploy/bin/deftfolk up", self.doctor().stdout)
        self.assertIn("mattermost ping: HTTP 200", self.doctor(POD_STATUS="Running", CURL_RC="7").stdout)
        self.assertIn("mattermost-setup && deploy/bin/deftfolk configure", self.doctor(POD_STATUS="Running").stdout)
        with open(self.dir / "secrets/mattermost.env", "a") as f:
            f.write("MM_BOT_ID_CHIEF_OF_STAFF=b0t\n")
        self.assertIn("connect a practice repository", self.doctor(POD_STATUS="Running").stdout)
        with open(self.dir / "config.env", "a") as f:
            f.write("CONNECTED_REPOS=octo/practice\n")
        self.assertIn("ask @chief-of-staff", self.doctor(POD_STATUS="Running").stdout)

    def test_never_prints_a_secret(self):
        self.complete()
        r = self.doctor()
        self.assertNotIn(KEY, r.stdout + r.stderr)
        self.assertNotIn("github_pat_", r.stdout + r.stderr)

    def test_common_mistakes_are_named(self):
        self.complete()
        s = self.dir / "secrets"
        (s / "endpoint.env").chmod(0o644)
        (s / "hermes-apps/pm.pem").unlink()
        (s / "apps/reviewer.json").write_text('{"client_id": "Iv1abc"}')
        (self.dir / "config.env").write_text("HERMES_IMAGE=x\nMM_OWNER_USERNAME=your-github-login\n")
        r = self.doctor(PODMAN_MEM=str(2 * 1024 ** 3), GH_AUTH_RC="1")
        self.assertEqual(r.returncode, 1)
        out = r.stdout
        self.assertIn(f"find {s} -type f -exec chmod 600", out)
        self.assertIn("secrets/hermes-apps/pm.pem missing", out)
        self.assertIn("GitHub App reviewer: installation_id missing", out)
        self.assertIn("MM_OWNER_USERNAME is not set", out)
        self.assertIn("podman machine set --cpus 4 --memory 8192", out)
        self.assertIn("fix: gh auth login", out)

    def test_podman_machine_not_running(self):
        self.complete()
        r = self.doctor(PODMAN_MEM="")
        self.assertIn("Podman machine is not running", r.stdout)
        self.assertIn("podman machine start", r.stdout)

    def test_instance_outside_home_is_refused(self):
        with tempfile.TemporaryDirectory() as other:
            r = self.doctor(DEFTFOLK_DIR=other)
        self.assertIn("not under your home directory", r.stdout)
        self.assertIn("export DEFTFOLK_DIR=$HOME/.deftfolk", r.stdout)

    def test_missing_config_explains_the_instance_directory(self):  # every other command, before doctor ran
        r = subprocess.run([str(CLI), "spend", "report"], capture_output=True, text=True, env=self.env)
        self.assertNotEqual(r.returncode, 0)
        for words in ("DEFTFOLK_DIR", f"{ROOT}/deploy/config.example.env", "deftfolk doctor", "docs/install.md"):
            self.assertIn(words, r.stderr)
        env = {k: v for k, v in self.env.items() if k != "DEFTFOLK_DIR"}
        r = subprocess.run([str(CLI), "spend", "report"], capture_output=True, text=True, env=env)
        self.assertIn("unset, so the default ~/.deftfolk", r.stderr)

    def test_doctor_knows_when_the_instance_directory_is_the_default(self):  # D-150: live, it always said "set"
        self.complete()
        unset = {k: v for k, v in self.env.items() if k != "DEFTFOLK_DIR"}  # self.dir is $HOME/.deftfolk, the default
        r = subprocess.run([str(CLI), "doctor"], capture_output=True, text=True, env=unset)
        self.assertIn(f"instance directory {self.dir} (the default; set DEFTFOLK_DIR to use another)", r.stdout)
        self.assertIn(f"instance directory {self.dir} (set in DEFTFOLK_DIR)", self.doctor().stdout)

    def test_status_says_why_the_configuration_does_not_load(self):  # D-150: live, it said nothing and exited 0
        fakes = self.home / "bin"
        (fakes / "podman").write_text("#!/usr/bin/env bash\nexit 0\n")  # no pod yet
        unset = {k: v for k, v in self.env.items() if k != "DEFTFOLK_DIR"}
        r = subprocess.run([str(CLI), "status"], capture_output=True, text=True, env=unset)
        self.assertEqual(r.returncode, 1)
        self.assertIn("crew release:", r.stdout)
        for words in (f"no configuration at {self.dir}/config.env", "unset, so the default ~/.deftfolk",
                      f"{ROOT}/deploy/config.example.env", "deftfolk doctor"):
            self.assertIn(words, r.stderr)
        r = subprocess.run([str(CLI), "status"], capture_output=True, text=True, env=self.env)
        self.assertIn(f"set to {self.dir}", r.stderr)

    def test_configure_refuses_a_bot_without_a_home_channel_before_touching_hermes(self):  # D-150
        import importlib.util
        from unittest import mock
        spec = importlib.util.spec_from_file_location("deftfolk_configure", ROOT / "deploy/bin/deftfolk_configure.py")
        configure = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(configure)
        self.complete()
        tokens = "".join(f"MM_TOKEN_{n.upper().replace('-', '_')}=t\n" for n in
                         json.loads((ROOT / "crew/hermes/profiles.json").read_text())["profiles"])
        (self.dir / "secrets/mattermost.env").write_text("MM_DB_PASSWORD=a\nMM_CHANNEL_DECISIONS=d1\n" + tokens)
        calls = []
        with mock.patch.object(configure, "DIR", self.dir), mock.patch.object(configure, "SECRETS", self.dir / "secrets"), \
                mock.patch.object(configure, "run", lambda *a, **k: calls.append(a)):
            with self.assertRaises(SystemExit) as e:
                configure.configure_hermes()
        self.assertIn("#team is not in", str(e.exception))
        self.assertIn("deftfolk mattermost-setup", str(e.exception))
        self.assertEqual(calls, [], "nothing reaches Hermes before every bot has its home channel")
        self.assertEqual(configure.home_channel("x", {"mattermost_home_channel": "crew"}, {"MM_CHANNEL_CREW": "c1"}), "c1")
        self.assertEqual(configure.home_channel("x", {"mattermost_home_channel": "team"}, {"MM_CHANNEL_CREW": "c1"}), "c1",
                         "D-159: #team is #crew renamed in place, so an install not set up again keeps working")
        with self.assertRaises(SystemExit):
            configure.home_channel("x", {}, {"MM_CHANNEL_CREW": "c1"})

    def test_configure_names_a_missing_credential_before_touching_hermes(self):
        import importlib.util
        from unittest import mock
        spec = importlib.util.spec_from_file_location("deftfolk_configure", ROOT / "deploy/bin/deftfolk_configure.py")
        configure = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(configure)
        self.complete()
        (self.dir / "secrets/endpoint.env").write_text("DEFTFOLK_MODEL_BASE_URL=https://example.org/v1\n")
        calls = []
        with mock.patch.object(configure, "DIR", self.dir), mock.patch.object(configure, "SECRETS", self.dir / "secrets"), \
                mock.patch.object(configure, "run", lambda *a, **k: calls.append(a)):
            with self.assertRaises(SystemExit) as e:
                configure.configure_hermes()
            self.assertIn("lacks DEFTFOLK_MODEL_API_KEY", str(e.exception))
            (self.dir / "config/models.json").unlink()
            with self.assertRaises(SystemExit) as e:
                configure.configure_hermes()
            self.assertIn("deftfolk doctor", str(e.exception))
        self.assertEqual(calls, [], "nothing reaches Hermes before the credentials are there")


if __name__ == "__main__":
    unittest.main()
