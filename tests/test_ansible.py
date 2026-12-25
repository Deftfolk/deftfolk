"""Deftfolk's Ansible (deploy/ansible, D-138): Deftfolk's own OpenShell playbooks and the pinned Ansible that also runs
sre-core's collection for `deftfolk sre` (D-164). One deploy path, pinned, no secret on argv or in output, pod `deftfolk`
never touched, volumes always kept, and the default Deftfolk path unchanged without the SRE agent.

The static checks need PyYAML; the syntax checks and the end-to-end converge need ansible-playbook (the pinned one in CI,
.github/ci-requirements.txt). Locally they skip with a reason when either is missing; with DEFTFOLK_REQUIRE_TEMPORAL=1
(CI) a missing tool fails. The converge runs against stub podman and an OpenShell CLI stub in a scratch HOME: nothing live."""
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
PLAYBOOKS = ("openshell.yml", "openshell-down.yml", "openshell-probe.yml")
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
SECRET = re.compile(r"DEFTFOLK_MODEL_API_KEY|item\.creds|secret_env|os_client_tls|/(dashboard|endpoint)\.env'|tls\.key")
# Allowed without no_log, so `deftfolk openshell plan` can show them: booleans computed from secrets (lengths only), and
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
        self.assertGreaterEqual(seen, 6)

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
                self.assertNotRegex(cmd, r"\{\{[^}]*(item\.creds\[|item\.creds\.values|secret_env\[|DEFTFOLK_MODEL_API_KEY)",
                                    f"{p.name}: {t.get('name')}")

    def test_pod_deftfolk_and_crew_secrets_are_never_touched(self):
        """The playbooks never touch the crew's pod or secrets (an action on the crew is sre-core's, after approval)."""
        crew = re.compile(r"\bdeftfolk-(hermes|postgres|mattermost|temporal|worker|searxng|mm-db|mm-data)\b|pod=deftfolk\b|"
                          r"\[podman, [a-z]+, deftfolk\]|mattermost\.env|searxng\.env|hermes-apps/|restic\.pass")
        for p, t in all_tasks():
            text = yaml.safe_dump(t)
            if "ansible.builtin.copy" in t and "hermes-crew" in text:
                continue      # copies the crew pack INTO Deftfolk's OpenShell volume (read-only source)
            self.assertNotRegex(text, crew, f"{p.relative_to(ANSIBLE)}: {t.get('name')}")
        os_cfg = json.loads((ROOT / "deploy" / "openshell" / "openshell.json").read_text())
        for key in ("pod", "network", "volume"):
            self.assertTrue(os_cfg[key].startswith("deftfolk-") and os_cfg[key] != "deftfolk", key)

    def test_no_playbook_removes_a_volume_a_network_or_a_secret(self):
        removable = {"{{ openshell_home }}/manifests/volumes-hermes.yaml"}
        for p, t in all_tasks():
            text = yaml.safe_dump(t)
            self.assertNotRegex(text, r"volume rm|network rm|secret rm|\[podman, (volume|network|secret), rm|rm -rf? [^\"']*secrets",
                                f"{p.name}: {t.get('name')}")
            f = t.get("ansible.builtin.file")
            if isinstance(f, dict) and f.get("state") == "absent":
                paths = set(t.get("loop") or [f.get("path")])
                self.assertLessEqual(paths, removable, f"{p.name}: {t.get('name')}")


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
        argv = da.argv(Path("/x/ansible-playbook"), "openshell.yml", check=True, extra={"mark_agent": "hermes"})
        self.assertEqual(argv[2:4], ["--check", "--diff"])
        self.assertEqual(set(json.loads(argv[-1])), {"deftfolk_python", "mark_agent"})
        with self.assertRaises(ValueError):
            da.argv(Path("/x"), "openshell.yml", extra={"DEFTFOLK_MODEL_API_KEY": "x"})
        with self.assertRaises(ValueError):
            da.argv(Path("/x"), "sre.yml")
        with self.assertRaises(ValueError):
            da.argv(Path("/x"), "../../evil.yml")


class Wiring(unittest.TestCase):
    """`deftfolk openshell ...`, `deftfolk sre ...` and `deftfolk upgrade` are the only callers; nothing else runs Ansible."""

    def test_commands_call_the_playbooks(self):
        import deftfolk_openshell as dos
        cases = [(["plan"], ("openshell.yml", True, {})), (["down"], ("openshell-down.yml", False, {})),
                 (["probe"], ("openshell-probe.yml", False, {})), (["up"], ("openshell.yml", False, {"mark_agent": ""}))]
        for argv, want in cases:
            with mock.patch.object(da, "run", return_value=0) as run, mock.patch.object(dos, "run"):
                dos.main(argv)
            run.assert_called_once_with(want[0], check=want[1], extra=want[2])

    def test_the_sre_agent_runs_sre_cores_playbooks_with_the_pinned_ansible(self):
        src = (ROOT / "deploy" / "bin" / "deftfolk_sre.py").read_text()
        self.assertIn("deftfolk_ansible.ensure()", src)
        self.assertFalse((ANSIBLE / "sre.yml").exists() or (ANSIBLE / "roles" / "sre").exists() or (ANSIBLE / "actions").exists(),
                         "the SRE agent's deploy is sre-core's collection (D-164)")

    def test_no_other_caller_runs_ansible(self):
        out = subprocess.run(["git", "grep", "-l", "-e", "ansible-playbook", "-e", "deftfolk_ansible", "--", "deploy", "crew", "Makefile", ".github"],
                             cwd=ROOT, capture_output=True, text=True).stdout.split()
        self.assertLessEqual(set(out), {"deploy/bin/deftfolk_ansible.py", "deploy/bin/deftfolk_sre.py", "deploy/bin/deftfolk_openshell.py",
                                        "deploy/ansible/ansible.cfg", "deploy/ansible/requirements.in", ".github/ci-requirements.txt"})

    def test_upgrade_converges_the_sre_agent_only_when_installed(self):
        text = (ROOT / "deploy" / "bin" / "deftfolk").read_text()
        body = text[text.index("converge_addons() {"):text.index("\nredact() {")]
        self.assertIn('if [ -d "$(sre_root)/sre/config" ]; then', body)
        upgrade = text[text.index("cmd_upgrade() {"):text.index("\ncmd_stop() {")]
        self.assertLess(upgrade.index("if apply; then"), upgrade.index("converge_addons"))

    def test_default_path_unchanged_without_the_sre_agent(self):
        text = (ROOT / "deploy" / "bin" / "deftfolk").read_text()
        func = text[text.index("sre_root() {"):text.index("\nredact() {")]
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "repo" / "deploy" / "bin"
            fake.mkdir(parents=True)
            (fake / "deftfolk").write_text(f"#!/bin/sh\necho CALLED \"$@\" >> {d}/calls\n")
            (fake / "deftfolk").chmod(0o755)
            (Path(d) / "repo" / "deploy" / "sre-pack").mkdir()
            (Path(d) / "repo" / "deploy" / "sre-pack" / "pack.json").write_text(json.dumps({"namespace": {"state_root": f"{d}/sre-root"}}))
            script = f"set -euo pipefail\nREPO={d}/repo\nDEFTFOLK_DIR={d}/df\n{func}\nconverge_addons; echo RC=$?"
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, "RC=0\n"), r.stderr)
            self.assertFalse((Path(d) / "calls").exists(), "nothing runs without an installed SRE agent")
            (Path(d) / "sre-root" / "sre" / "config").mkdir(parents=True)
            subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
            self.assertEqual((Path(d) / "calls").read_text(), "CALLED sre up\n")
            (Path(d) / "df" / "openshell").mkdir(parents=True)
            (Path(d) / "df" / "openshell" / "agents.json").write_text('{\n "hermes": "sandbox"\n}\n')
            (Path(d) / "calls").unlink()
            subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
            self.assertEqual((Path(d) / "calls").read_text(), "CALLED sre up\nCALLED openshell up\n")


@need(ANSIBLE_PLAYBOOK, "ansible-playbook")
class Syntax(unittest.TestCase):
    def test_every_playbook_passes_syntax_check(self):
        for name in PLAYBOOKS:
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

@need(ANSIBLE_PLAYBOOK, "ansible-playbook")
class Converge(unittest.TestCase):
    """openshell-down.yml and openshell-probe.yml end to end against stub podman and a stub OpenShell CLI: rollback marks
    the agent `pod` and deletes only its sandbox, down stops the k3s pod, a re-run changes nothing, volumes are kept. No
    secret in output."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.home, self.df, self.state, self.bin = d / "home", d / "home" / ".deftfolk", d / "stub", d / "bin"
        for p in (self.home, self.df / "secrets", self.state, self.bin):
            p.mkdir(parents=True, exist_ok=True)
        self.key = "test-model-key-" + "k" * 24
        (self.df / "secrets" / "endpoint.env").write_text(f"DEFTFOLK_MODEL_BASE_URL=https://your-endpoint.example/v1\nDEFTFOLK_MODEL_API_KEY={self.key}\n")
        (self.bin / "podman").write_text(STUB_PODMAN.replace("/usr/bin/env python3", sys.executable))
        (self.bin / "podman").chmod(stat.S_IRWXU)

    def play(self, name, *args):
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home), "DEFTFOLK_DIR": str(self.df), "STUB_STATE": str(self.state),
               "ANSIBLE_CONFIG": str(ANSIBLE / "ansible.cfg"), "ANSIBLE_NOCOLOR": "1", "PYTHONWARNINGS": "ignore", "LANG": "C.UTF-8",
               "ANSIBLE_LOCAL_TEMP": str(Path(self.tmp.name) / "atmp"), "ANSIBLE_HOME": str(Path(self.tmp.name) / "ahome")}
        r = subprocess.run([ANSIBLE_PLAYBOOK, name, "-e", json.dumps({"deftfolk_python": sys.executable}), *args],
                           cwd=ANSIBLE, env=env, capture_output=True, text=True)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out[-3000:])
        self.assertNotIn(self.key, out, f"{name} printed a secret")
        recap = re.search(r"localhost\s+: ok=\d+\s+changed=(\d+)", out)
        return int(recap.group(1)), out

    def stub(self):
        return json.loads((self.state / "podman.json").read_text())

    def test_openshell_rollback_and_down_keep_volumes(self):
        osd = self.df / "openshell"
        osd.mkdir()
        (osd / "agents.json").write_text('{\n "hermes": "sandbox"\n}\n')
        (osd / "os").write_text(f'#!/bin/sh\necho "os $*" >> "{self.state}/calls.log"\n'
                                f'if [ "$1 $2" = "sandbox get" ]; then [ ! -f "{self.state}/deleted" ]; exit; fi\n'
                                f'if [ "$1 $2" = "sandbox delete" ]; then touch "{self.state}/deleted"; fi\n')
        (osd / "os").chmod(stat.S_IRWXU)
        (self.state / "podman.json").write_text(json.dumps({"pods": {"deftfolk-openshell": {"labels": {}, "state": "Running"}},
                                                            "volumes": ["deftfolk-openshell-data"], "networks": ["deftfolk-sandboxes"]}))
        changed, _ = self.play("openshell-down.yml", "-e", "rollback_agent=hermes")
        self.assertEqual(changed, 2)
        self.assertEqual(json.loads((osd / "agents.json").read_text()), {"hermes": "pod"})
        self.assertEqual(self.play("openshell-down.yml", "-e", "rollback_agent=hermes")[0], 0)
        self.play("openshell-down.yml")
        self.assertEqual(self.stub()["pods"]["deftfolk-openshell"]["state"], "Exited")
        self.assertEqual(self.play("openshell-down.yml")[0], 0)
        self.assertEqual((self.stub()["volumes"], self.stub()["networks"]), (["deftfolk-openshell-data"], ["deftfolk-sandboxes"]))
        calls = (self.state / "calls.log").read_text()
        self.assertIn("os sandbox delete hermes", calls)
        self.assertNotRegex(calls, r"volume rm|network rm|podman \S+ \S* ?deftfolk(\s|$)")

    def test_probe_with_nothing_sandboxed_changes_nothing(self):
        changed, _ = self.play("openshell-probe.yml")
        self.assertEqual(changed, 0)


if __name__ == "__main__":
    unittest.main()
