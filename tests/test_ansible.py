"""The SRE agent's Ansible deploy (deploy/ansible, D-138): one deploy path, pinned, idempotent, no secret on argv or in
output, pod `deftfolk` never touched, volumes always kept, and the default Deftfolk path unchanged without the SRE agent.

The static checks need PyYAML; the syntax checks and the end-to-end converge need ansible-playbook (the pinned one in CI,
.github/ci-requirements.txt). Locally they skip with a reason when either is missing; with DEFTFOLK_REQUIRE_TEMPORAL=1
(CI) a missing tool fails. The converge runs against stub podman and launchctl in a scratch HOME: nothing live."""
from __future__ import annotations  # Python 3.9 (macOS's own python3) runs `deftfolk upgrade`'s tests
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ANSIBLE = ROOT / "deploy" / "ansible"
PLAYBOOKS = ("sre.yml", "sre-down.yml", "sre-test.yml", "openshell.yml", "openshell-down.yml")
ACTIONS = ANSIBLE / "actions"            # remediation playbooks, run only by the SRE actuator (tests/test_sre_actions.py)
REQUIRED = os.environ.get("DEFTFOLK_REQUIRE_TEMPORAL") == "1"   # CI installs every pinned test dependency
sys.path.insert(0, str(ROOT / "deploy" / "bin"))
import deftfolk_ansible as da  # noqa: E402

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None


def ansible_playbook() -> str | None:
    for cand in (os.environ.get("DEFTFOLK_TEST_ANSIBLE_PLAYBOOK"), str(Path(sys.executable).parent / "ansible-playbook"),
                 shutil.which("ansible-playbook")):
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return None


ANSIBLE_PLAYBOOK = ansible_playbook()


def need(tool, reason):
    def deco(test):
        if tool is None and REQUIRED:
            def fail(self):
                self.fail(f"{reason} is required in CI")
            fail.__name__ = test.__name__
            return fail
        return unittest.skipUnless(tool, f"{reason} not installed (CI installs it)")(test)
    return deco


def ansible_files():
    return sorted(p for p in ANSIBLE.rglob("*.yml") if "group_vars" not in p.parts)


def tasks_of(doc):
    """Every task dict in a playbook or a task file (blocks flattened)."""
    out = []
    items = doc if isinstance(doc, list) else []
    for item in items:
        if not isinstance(item, dict):
            continue
        if "hosts" in item:
            for key in ("pre_tasks", "tasks", "post_tasks", "handlers"):
                out += tasks_of(item.get(key) or [])
            continue
        if "block" in item:
            out += tasks_of(item["block"]) + tasks_of(item.get("rescue") or []) + tasks_of(item.get("always") or [])
            continue
        out.append(item)
    return out


def all_tasks():
    for p in ansible_files():
        for t in tasks_of(yaml.safe_load(p.read_text())):
            yield p, t


TASK_KEYS = {"name", "vars", "when", "loop", "loop_control", "register", "changed_when", "failed_when", "check_mode", "no_log",
             "until", "retries", "delay", "environment", "args", "tags", "ignore_errors", "become", "delegate_to", "notify"}
# A task that touches one of these carries no_log: true (values: secrets/*.env, the generated tokens, the model key,
# the Secret documents, provider credentials, sandbox secret env, the gateway's client key, raw container env).
SECRET = re.compile(r"sre_secrets|sre_actuator_secrets|sre_actuator_on_disk|\bsre_env\b|DEFTFOLK_MODEL_API_KEY|SRE_[A-Z_]*(TOKEN|KEY)\b|item\.creds|secret_env|os_client_tls|"
                    r"/(dashboard|endpoint|sre)\.env'|\bsre\s*\||\bsre\.[A-Z]|sre_inspect\.stdout|sre_fill_tokens|tls\.key")
# Allowed without no_log, so `deftfolk sre plan` can show them: booleans computed from secrets (lengths only), and
# provider profiles that name a credential's environment variable (DEFTFOLK_MODEL_API_KEY) but never hold its value.
BOOLEANS_ONLY = {"What is configured (names and booleans only)",
                 "Render the provider profiles (no secrets, only host, port, path and credential names)"}


@unittest.skipUnless(yaml or REQUIRED, "PyYAML not installed (CI installs it)")
class Static(unittest.TestCase):
    def test_inventory_is_localhost_only_and_plays_target_it(self):
        inv = [ln for ln in (ANSIBLE / "inventory.ini").read_text().splitlines() if ln.strip() and not ln.startswith(("#", "["))]
        self.assertEqual(inv, ['localhost ansible_connection=local ansible_python_interpreter="{{ ansible_playbook_python }}"'])
        for name in PLAYBOOKS:
            for play in yaml.safe_load((ANSIBLE / name).read_text()):
                self.assertEqual(play["hosts"], "deftfolk", name)
                self.assertFalse(play.get("become"), name)

    def test_only_ansible_builtin_modules(self):
        for p, t in all_tasks():
            modules = set(t) - TASK_KEYS
            self.assertEqual(len(modules), 1, f"{p.name}: {t.get('name')}")
            self.assertTrue(next(iter(modules)).startswith("ansible.builtin."), f"{p.name}: {t.get('name')} uses {modules}")
        self.assertNotIn("collections", (ANSIBLE / "ansible.cfg").read_text().replace("no galaxy collections", ""))

    def test_every_task_touching_a_secret_has_no_log(self):
        seen = 0
        for p, t in all_tasks():
            text = yaml.safe_dump(t)
            if SECRET.search(text) and t.get("name") not in BOOLEANS_ONLY:
                seen += 1
                self.assertIs(t.get("no_log"), True, f"{p.relative_to(ANSIBLE)}: {t.get('name')}")
        self.assertGreaterEqual(seen, 15)

    def test_secrets_never_on_argv(self):
        for p, t in all_tasks():
            for mod in ("ansible.builtin.command", "ansible.builtin.shell"):
                if mod not in t:
                    continue
                body = t[mod]
                argv = json.dumps(body.get("argv", [])) if isinstance(body, dict) else ""
                cmd = (body.get("cmd", "") if isinstance(body, dict) else str(body))
                self.assertNotRegex(argv, SECRET, f"{p.name}: {t.get('name')}")
                # in a shell script, a secret may only be named (--credential NAME, --env-from NAME), never expanded
                self.assertNotRegex(cmd, r"\{\{[^}]*(sre_secrets|item\.creds\[|item\.creds\.values|secret_env\[|DEFTFOLK_MODEL_API_KEY)",
                                    f"{p.name}: {t.get('name')}")

    def test_pod_deftfolk_and_crew_secrets_are_never_touched(self):
        """The deploy playbooks never touch the crew. The remediation playbooks under actions/ restart crew containers on
        purpose, only after the owner's approval; tests/test_sre_actions.py pins exactly what each of them may touch."""
        crew = re.compile(r"\bdeftfolk-(hermes|postgres|mattermost|temporal|worker|searxng|mm-db|mm-data)\b|pod=deftfolk\b|"
                          r"\[podman, [a-z]+, deftfolk\]|mattermost\.env|searxng\.env|hermes-apps/|restic\.pass")
        for p, t in all_tasks():
            if ACTIONS in p.parents:
                continue
            text = yaml.safe_dump(t)
            if "ansible.builtin.copy" in t and "hermes-crew" in text:
                continue      # copies the crew pack INTO Deftfolk's OpenShell volume (read-only source)
            self.assertNotRegex(text, crew, f"{p.relative_to(ANSIBLE)}: {t.get('name')}")
        gv = (ANSIBLE / "group_vars" / "all.yml").read_text()
        self.assertIn("sre_pod: deftfolk-sre\n", gv)
        self.assertIn("sre_volume: deftfolk-sre-data", gv)
        os_cfg = json.loads((ROOT / "deploy" / "openshell" / "openshell.json").read_text())
        for key in ("pod", "network", "volume"):
            self.assertTrue(os_cfg[key].startswith("deftfolk-") and os_cfg[key] != "deftfolk", key)

    def test_no_playbook_removes_a_volume_a_network_or_a_secret(self):
        removable = {"{{ sre_plist }}", "{{ sre_actuator_plist }}", "{{ sre_installed_marker }}", "{{ openshell_home }}/manifests/volumes-hermes.yaml"}
        for p, t in all_tasks():
            text = yaml.safe_dump(t)
            self.assertNotRegex(text, r"volume rm|network rm|secret rm|\[podman, (volume|network|secret), rm|rm -rf? [^\"']*secrets",
                                f"{p.name}: {t.get('name')}")
            f = t.get("ansible.builtin.file")
            if isinstance(f, dict) and f.get("state") == "absent":
                paths = set(t.get("loop") or [f.get("path")])
                self.assertLessEqual(paths, removable, f"{p.name}: {t.get('name')}")

    def test_down_keeps_the_volume_and_uninstall_removes_only_the_pod_job_and_marker(self):
        down = (ANSIBLE / "roles" / "sre" / "tasks" / "down.yml").read_text()
        self.assertIn("argv: [podman, pod, stop,", down)
        self.assertRegex(down, r"argv: \[podman, pod, rm, \"\{\{ sre_pod \}\}\"\]\n  when: sre_uninstall \| bool")
        self.assertNotIn("sre_volume", down.split("- name: Summary")[0])

    def test_pod_changes_only_when_its_spec_changes(self):
        main = (ANSIBLE / "roles" / "sre" / "tasks" / "main.yml").read_text()
        self.assertRegex(main, r"argv: \[podman, kube, play, --replace, \"-\"\][^\n]*\n[^\n]*stdin:[^\n]*\n  when: sre_pod_recreate \| bool\n  no_log: true")
        for part in ("sre-pod.yaml.j2", "sre_secrets_yaml", "sre_files | to_json(sort_keys=true)", "sre_release_sha"):
            self.assertIn(part, main[main.index("- name: Spec hash"):main.index("- name: Rendered pod spec")])
        self.assertIn("when: sre_secrets != sre_secrets_on_disk", main, "secrets are written only when one was missing")

    def test_eval_gate_is_enforced_by_the_playbook(self):
        main = (ANSIBLE / "roles" / "sre" / "tasks" / "main.yml").read_text()
        self.assertIn("that: sre_gate.ok or (skip_eval | bool) or ansible_check_mode", main)
        self.assertIn("EVAL-SKIPPED", main)


class Pins(unittest.TestCase):
    def pins(self, path):
        return dict(re.findall(r"(?m)^([A-Za-z0-9_.-]+)==(\S+)", path.read_text()))

    def test_ansible_is_pinned_by_hash(self):
        req = ANSIBLE / "requirements.txt"
        text = req.read_text()
        self.assertEqual(self.pins(req)["ansible-core"], "2.21.4")
        for block in re.split(r"(?m)^(?=[A-Za-z0-9_.-]+==)", text)[1:]:
            self.assertRegex(block, r"--hash=sha256:[0-9a-f]{64}", block.split()[0])
        self.assertIn("ansible-core==2.21.4", (ANSIBLE / "requirements.in").read_text())

    def test_ci_installs_the_same_ansible(self):
        ci, mac = self.pins(ROOT / ".github" / "ci-requirements.txt"), self.pins(ANSIBLE / "requirements.txt")
        for name, version in mac.items():
            if name != "pyyaml":           # CI keeps its own PyYAML pin (ansible-core needs >=5.1)
                self.assertEqual(ci.get(name), version, name)

    def test_the_cli_installs_into_a_private_venv_with_hashes_only(self):
        src = (ROOT / "deploy" / "bin" / "deftfolk_ansible.py").read_text()
        self.assertIn('"--require-hashes", "--only-binary=:all:"', src)
        self.assertEqual(da.VENV.relative_to(da.DIR), Path("tools/ansible"))
        self.assertNotRegex(src, r"ansible-galaxy|/opt/homebrew/bin/ansible|shutil\.which\(\"ansible")

    def test_extra_vars_are_switches_never_secrets(self):
        argv = da.argv(Path("/x/ansible-playbook"), "sre.yml", check=True, extra={"skip_eval": True})
        self.assertEqual(argv[2:4], ["--check", "--diff"])
        self.assertEqual(set(json.loads(argv[-1])), {"deftfolk_python", "skip_eval"})
        with self.assertRaises(ValueError):
            da.argv(Path("/x"), "sre.yml", extra={"DEFTFOLK_MODEL_API_KEY": "x"})
        with self.assertRaises(ValueError):
            da.argv(Path("/x"), "../../evil.yml")


class Wiring(unittest.TestCase):
    """`deftfolk sre ...` and `deftfolk upgrade` are the only callers; nothing else runs a playbook."""

    def test_commands_call_the_playbooks(self):
        import deftfolk_sre as ds
        import deftfolk_openshell as dos
        cases = [(ds, ["plan"], ("sre.yml", True, {})), (ds, ["up"], ("sre.yml", False, {"skip_eval": False})),
                 (ds, ["up", "--skip-eval"], ("sre.yml", False, {"skip_eval": True})), (ds, ["down"], ("sre-down.yml", False, {})),
                 (ds, ["uninstall"], ("sre-down.yml", False, {"sre_uninstall": True})), (ds, ["test"], ("sre-test.yml", False, {})),
                 (dos, ["plan"], ("openshell.yml", True, {})), (dos, ["down"], ("openshell-down.yml", False, {})),
                 (dos, ["probe"], ("sre-test.yml", False, {}))]
        for mod, argv, want in cases:
            with mock.patch.object(da, "run", return_value=0) as run, mock.patch.object(dos, "run"):
                mod.main(argv)
            run.assert_called_once_with(want[0], check=want[1], extra=want[2])

    def test_no_other_caller_runs_ansible(self):
        out = subprocess.run(["git", "grep", "-l", "-e", "ansible-playbook", "-e", "deftfolk_ansible", "--", "deploy", "crew", "Makefile", ".github"],
                             cwd=ROOT, capture_output=True, text=True).stdout.split()
        self.assertLessEqual(set(out), {"deploy/bin/deftfolk_ansible.py", "deploy/bin/deftfolk_sre.py", "deploy/bin/deftfolk_openshell.py",
                                        "deploy/sre/actuator/sre_actuator.py",
                                        "deploy/ansible/ansible.cfg", "deploy/ansible/requirements.in", ".github/ci-requirements.txt"})

    def test_upgrade_converges_the_sre_agent_only_when_installed(self):
        text = (ROOT / "deploy" / "bin" / "deftfolk").read_text()
        body = text[text.index("converge_addons() {"):text.index("\nredact() {")]
        self.assertIn('[ -f "$DEFTFOLK_DIR/sre/installed" ] || return 0', body)
        upgrade = text[text.index("cmd_upgrade() {"):text.index("\ncmd_stop() {")]
        self.assertLess(upgrade.index("if apply; then"), upgrade.index("converge_addons"))
        self.assertIn('sre_installed_marker: "{{ sre_state }}/installed"', (ANSIBLE / "group_vars" / "all.yml").read_text())

    def test_default_path_unchanged_without_the_sre_agent(self):
        text = (ROOT / "deploy" / "bin" / "deftfolk").read_text()
        func = text[text.index("converge_addons() {"):text.index("\nredact() {")]
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "repo" / "deploy" / "bin"
            fake.mkdir(parents=True)
            (fake / "deftfolk").write_text(f"#!/bin/sh\necho CALLED \"$@\" >> {d}/calls\n")
            (fake / "deftfolk").chmod(0o755)
            script = f"set -euo pipefail\nREPO={d}/repo\nDEFTFOLK_DIR={d}/df\n{func}\nconverge_addons; echo RC=$?"
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, "RC=0\n"))
            self.assertFalse((Path(d) / "calls").exists(), "nothing runs without the installed marker")
            (Path(d) / "df" / "sre").mkdir(parents=True)
            (Path(d) / "df" / "sre" / "installed").write_text("x\n")
            subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
            self.assertEqual((Path(d) / "calls").read_text(), "CALLED sre up\n")
            (Path(d) / "df" / "openshell").mkdir()
            (Path(d) / "df" / "openshell" / "agents.json").write_text('{\n "hermes": "pod",\n "holmes": "sandbox"\n}\n')
            (Path(d) / "calls").unlink()
            subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
            self.assertEqual((Path(d) / "calls").read_text(), "CALLED sre up\nCALLED openshell up\n")


@need(ANSIBLE_PLAYBOOK, "ansible-playbook")
class Syntax(unittest.TestCase):
    def test_every_playbook_passes_syntax_check(self):
        for name in (*PLAYBOOKS, *da.ACTION_PLAYS):
            r = subprocess.run([ANSIBLE_PLAYBOOK, "--syntax-check", name], cwd=ANSIBLE, capture_output=True, text=True,
                               env={**os.environ, "ANSIBLE_CONFIG": str(ANSIBLE / "ansible.cfg"), "PYTHONWARNINGS": "ignore"})
            self.assertEqual(r.returncode, 0, f"{name}: {r.stdout[-800:]}{r.stderr[-800:]}")


STUB_PODMAN = r'''#!/usr/bin/env python3
# Stub podman for tests/test_ansible.py: pods, volumes and networks in a JSON file; every argv logged (never stdin).
import json, os, re, sys
d = os.environ["STUB_STATE"]; path = os.path.join(d, "podman.json")
st = json.load(open(path)) if os.path.exists(path) else {"pods": {}, "volumes": [], "networks": []}
a = sys.argv[1:]
open(os.path.join(d, "calls.log"), "a").write("podman " + " ".join(a) + "\n")
def save(): json.dump(st, open(path, "w"))
if a[:2] == ["pod", "inspect"]:
    p = st["pods"].get(a[2])
    if not p: sys.exit(125)
    fmt = a[a.index("--format") + 1]
    print((json.dumps(p["labels"], separators=(",", ":")) + " " + p["state"]) if "Labels" in fmt else p["state"]); sys.exit(0)
if a[:2] == ["kube", "play"]:
    text = sys.stdin.read() if a[-1] == "-" else open(a[-1]).read()
    pod = re.search(r"(?ms)^kind: Pod\nmetadata:\n  name: (\S+)\n  labels:\n(.*?)\nspec:", text)
    labels = dict(re.findall(r'^    (\S+): "?([^"\n]*)"?$', pod.group(2), re.M))
    st["pods"][pod.group(1)] = {"labels": labels, "state": "Running"}; save(); sys.exit(0)
if a[:1] == ["pod"] and a[1] in ("start", "stop", "rm"):
    if a[2] not in st["pods"]: sys.exit(125)
    if a[1] == "rm": del st["pods"][a[2]]
    else: st["pods"][a[2]]["state"] = "Running" if a[1] == "start" else "Exited"
    save(); sys.exit(0)
for kind in ("volume", "network"):
    if a[:1] == [kind]:
        if a[1] == "exists": sys.exit(0 if a[2] in st[kind + "s"] else 1)
        if a[1] == "create": st[kind + "s"].append(a[2]); save(); sys.exit(0)
if a[:1] == ["ps"]: sys.exit(0)
sys.exit(f"stub podman: unexpected {a}")
'''
STUB_LAUNCHCTL = r'''#!/bin/sh
# Stub launchctl for tests/test_ansible.py: one "loaded" marker per job label
echo "launchctl $*" >> "$STUB_STATE/calls.log"
case "$1" in
  print) [ -f "$STUB_STATE/loaded-${2##*/}" ] ;;
  bootstrap) label="$(basename "$3" .plist)"; touch "$STUB_STATE/loaded-$label" ;;
  bootout) [ -f "$STUB_STATE/loaded-${2##*/}" ] && rm "$STUB_STATE/loaded-${2##*/}" ;;
  kickstart) [ -f "$STUB_STATE/loaded-${3##*/}" ] ;;
  *) exit 1 ;;
esac
'''


@need(ANSIBLE_PLAYBOOK, "ansible-playbook")
class Converge(unittest.TestCase):
    """sre.yml and sre-down.yml end to end against stubs: day 0 install, a re-run reports changed=0, check mode changes
    nothing, down keeps the volume, up starts the stopped pod, uninstall keeps volume and secrets. No secret in output."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.home, self.df, self.state, self.bin = d / "home", d / "home" / ".deftfolk", d / "stub", d / "bin"
        for p in (self.home, self.df / "secrets", self.df / "config", self.state, self.bin):
            p.mkdir(parents=True, exist_ok=True)
        self.key = "test-model-key-" + "k" * 24
        (self.df / "secrets" / "endpoint.env").write_text(f"DEFTFOLK_MODEL_BASE_URL=https://your-endpoint.example/v1\nDEFTFOLK_MODEL_API_KEY={self.key}\n")
        (self.df / "config" / "models.json").write_text(json.dumps({"coordinator_model": "publishers/example/models/m1"}))
        for name, text in (("podman", STUB_PODMAN.replace("/usr/bin/env python3", sys.executable)), ("launchctl", STUB_LAUNCHCTL)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(stat.S_IRWXU)
        # a passing eval for this release and model (the gate itself is tested in test_sre.py)
        import deftfolk_sre as ds
        (self.df / "sre" / "eval").mkdir(parents=True)
        (self.df / "sre" / "eval" / "last.json").write_text(json.dumps({"gate_sha": ds.gate_sha("publishers/example/models/m1"), "pass_rate": 1.0}))

    def play(self, name, *args):
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home), "DEFTFOLK_DIR": str(self.df), "STUB_STATE": str(self.state),
               "ANSIBLE_CONFIG": str(ANSIBLE / "ansible.cfg"), "ANSIBLE_NOCOLOR": "1", "PYTHONWARNINGS": "ignore", "LANG": "C.UTF-8",
               "ANSIBLE_LOCAL_TEMP": str(Path(self.tmp.name) / "atmp"), "ANSIBLE_HOME": str(Path(self.tmp.name) / "ahome")}
        r = subprocess.run([ANSIBLE_PLAYBOOK, name, "-e", json.dumps({"deftfolk_python": sys.executable}), *args],
                           cwd=ANSIBLE, env=env, capture_output=True, text=True)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out[-3000:])
        for secret in [self.key, *self.secrets().values(), *self.secrets("sre-actuator.env").values()]:
            self.assertNotIn(secret, out, f"{name} printed a secret")
        recap = re.search(r"localhost\s+: ok=\d+\s+changed=(\d+)", out)
        return int(recap.group(1)), out

    def secrets(self, name="sre.env"):
        f = self.df / "secrets" / name
        return {k: v for k, v in (ln.split("=", 1) for ln in f.read_text().splitlines())} if f.exists() else {}

    def stub(self):
        return json.loads((self.state / "podman.json").read_text())

    def test_day0_day1_day2(self):
        changed, _ = self.play("sre.yml", "--check", "--diff")
        self.assertGreater(changed, 0)
        self.assertFalse((self.df / "secrets" / "sre.env").exists(), "check mode writes nothing")
        self.assertFalse((self.state / "podman.json").exists(), "check mode creates nothing")

        changed, _ = self.play("sre.yml")                                      # day 0
        self.assertGreater(changed, 0)
        sec = self.secrets()
        self.assertEqual(set(sec), {"SRE_OBSERVER_TOKEN", "SRE_HOLMES_API_KEY", "SRE_WEBHOOK_TOKEN"})
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{64}", v) for v in sec.values()))
        self.assertEqual((self.df / "secrets" / "sre.env").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.df / "secrets" / "sre-observer.token").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.stub()["pods"]["deftfolk-sre"]["state"], "Running")
        self.assertEqual(self.stub()["volumes"], ["deftfolk-sre-data"])
        self.assertTrue((self.df / "sre" / "installed").exists())
        self.assertTrue((self.home / "Library" / "LaunchAgents" / "dev.deftfolk.sre-observer.plist").exists())
        # the actuator (D-144): its own job and its own key file, generated once, never in the pod
        self.assertTrue((self.state / "loaded-dev.deftfolk.sre-actuator").exists())
        plist = (self.home / "Library" / "LaunchAgents" / "dev.deftfolk.sre-actuator.plist").read_text()
        self.assertIn("<key>StartInterval</key><integer>60</integer>", plist)
        act = self.secrets("sre-actuator.env")
        self.assertEqual(set(act), {"SRE_ACTUATOR_HMAC_KEY"})
        self.assertRegex(act["SRE_ACTUATOR_HMAC_KEY"], r"^[0-9a-f]{64}$")
        self.assertEqual((self.df / "secrets" / "sre-actuator.env").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.df / "sre" / "actuator").stat().st_mode & 0o777, 0o700)
        pod = (self.df / "sre" / "rendered" / "pod.yaml").read_text()
        self.assertNotIn(act["SRE_ACTUATOR_HMAC_KEY"], plist)
        for secret in [self.key, *sec.values(), *act.values()]:
            self.assertNotIn(secret, pod, "the written pod spec holds no secret value")
        if yaml:
            self.assertEqual(yaml.safe_load(pod)["kind"], "Pod")
        sha = self.stub()["pods"]["deftfolk-sre"]["labels"]["deftfolk.dev/sre-spec-sha256"]

        changed, out = self.play("sre.yml", "-vvv")                            # day 1: idempotent, verbose output still clean
        self.assertEqual(changed, 0, out[-3000:])
        self.assertEqual(self.secrets(), sec, "generated secrets are stable")
        self.assertEqual(self.secrets("sre-actuator.env"), act, "the actuator's key is generated once")
        changed, _ = self.play("sre.yml", "-e", "from_actuator=true")
        self.assertEqual(changed, 0, "the actuator's own converge changes nothing when nothing changed")
        changed, _ = self.play("sre.yml", "--check", "--diff")
        self.assertEqual(changed, 0)

        self.play("sre-down.yml")                                              # day 2: down keeps everything
        self.assertEqual(self.stub()["pods"]["deftfolk-sre"]["state"], "Exited")
        self.assertEqual(self.stub()["volumes"], ["deftfolk-sre-data"])
        changed, _ = self.play("sre.yml")
        self.assertEqual((changed, self.stub()["pods"]["deftfolk-sre"]["state"]), (1, "Running"), "up starts the stopped pod")
        self.assertEqual(self.stub()["pods"]["deftfolk-sre"]["labels"]["deftfolk.dev/sre-spec-sha256"], sha)

        with (self.df / "secrets" / "sre.env").open("a") as f:                # mattermost-setup adds the bot token: pod recreated
            f.write("SRE_MM_TOKEN=bot-token-value-123\nSRE_MM_CHANNEL=chan123\n")
        changed, _ = self.play("sre.yml")
        self.assertGreater(changed, 0)
        self.assertNotEqual(self.stub()["pods"]["deftfolk-sre"]["labels"]["deftfolk.dev/sre-spec-sha256"], sha)
        self.assertEqual(self.play("sre.yml")[0], 0)

        self.play("sre-down.yml", "-e", "sre_uninstall=true")                  # uninstall keeps volume and secrets
        self.assertNotIn("deftfolk-sre", self.stub()["pods"])
        self.assertEqual(self.stub()["volumes"], ["deftfolk-sre-data"])
        self.assertTrue((self.df / "secrets" / "sre.env").exists())
        self.assertFalse((self.df / "sre" / "installed").exists())
        self.assertFalse((self.home / "Library" / "LaunchAgents" / "dev.deftfolk.sre-observer.plist").exists())
        self.assertFalse((self.home / "Library" / "LaunchAgents" / "dev.deftfolk.sre-actuator.plist").exists())
        self.assertFalse((self.state / "loaded-dev.deftfolk.sre-actuator").exists())
        self.assertTrue((self.df / "secrets" / "sre-actuator.env").exists(), "uninstall keeps the actuator's secrets and audit log")
        calls = (self.state / "calls.log").read_text()
        self.assertNotRegex(calls, r"volume rm|secret rm|network rm")
        self.assertNotRegex(calls, r"podman \S+ \S* ?deftfolk(\s|$)|deftfolk-(hermes|postgres|mattermost|temporal|worker|searxng)")
        self.assertEqual(self.play("sre-down.yml", "-e", "sre_uninstall=true")[0], 0, "a second uninstall changes nothing")

    def test_openshell_rollback_and_down_keep_volumes(self):
        osd = self.df / "openshell"
        osd.mkdir()
        (osd / "agents.json").write_text('{\n "hermes": "pod",\n "holmes": "sandbox"\n}\n')
        (osd / "os").write_text(f'#!/bin/sh\necho "os $*" >> "{self.state}/calls.log"\n'
                                f'if [ "$1 $2" = "sandbox get" ]; then [ ! -f "{self.state}/deleted" ]; exit; fi\n'
                                f'if [ "$1 $2" = "sandbox delete" ]; then touch "{self.state}/deleted"; fi\n')
        (osd / "os").chmod(stat.S_IRWXU)
        (self.state / "podman.json").write_text(json.dumps({"pods": {"deftfolk-openshell": {"labels": {}, "state": "Running"}},
                                                            "volumes": ["deftfolk-openshell-data"], "networks": ["deftfolk-sandboxes"]}))
        changed, _ = self.play("openshell-down.yml", "-e", "rollback_agent=holmes")
        self.assertEqual(changed, 2)
        self.assertEqual(json.loads((osd / "agents.json").read_text()), {"hermes": "pod", "holmes": "pod"})
        self.assertEqual(self.play("openshell-down.yml", "-e", "rollback_agent=holmes")[0], 0)
        self.play("openshell-down.yml")
        self.assertEqual(self.stub()["pods"]["deftfolk-openshell"]["state"], "Exited")
        self.assertEqual(self.play("openshell-down.yml")[0], 0)
        self.assertEqual((self.stub()["volumes"], self.stub()["networks"]), (["deftfolk-openshell-data"], ["deftfolk-sandboxes"]))
        self.assertIn("os sandbox delete holmes", (self.state / "calls.log").read_text())

    def test_eval_gate_refuses_an_unevaluated_release(self):
        (self.df / "sre" / "eval" / "last.json").write_text(json.dumps({"gate_sha": "old", "pass_rate": 1.0}))
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home), "DEFTFOLK_DIR": str(self.df), "STUB_STATE": str(self.state),
               "ANSIBLE_CONFIG": str(ANSIBLE / "ansible.cfg"), "PYTHONWARNINGS": "ignore", "ANSIBLE_NOCOLOR": "1",
               "ANSIBLE_LOCAL_TEMP": str(Path(self.tmp.name) / "atmp"), "ANSIBLE_HOME": str(Path(self.tmp.name) / "ahome")}
        r = subprocess.run([ANSIBLE_PLAYBOOK, "sre.yml"], cwd=ANSIBLE, env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refusing", r.stdout)
        self.assertFalse((self.state / "podman.json").exists(), "nothing is deployed past the gate")
        changed, out = self.play("sre.yml", "-e", "skip_eval=true")
        self.assertIn("EVAL-SKIPPED", (self.df / "sre" / "history.log").read_text())


if __name__ == "__main__":
    unittest.main()
