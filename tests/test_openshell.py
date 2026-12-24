"""Deftfolk's agents in OpenShell sandboxes (docs/SRE.md): pins, separation from other projects, deny-by-default
policies, credentials never on argv, Hermes gated as experimental, rollback that keeps every volume."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
OSD = ROOT / "deploy" / "openshell"
sys.path.insert(0, str(ROOT / "deploy" / "bin"))
import deftfolk_openshell as dos  # noqa: E402
import importlib.util  # noqa: E402

ANSIBLE = ROOT / "deploy" / "ansible"
ROLE = ANSIBLE / "roles" / "openshell"
ROLE_TEXT = "\n".join(p.read_text() for p in sorted((ROLE / "tasks").glob("*.yml")))
_spec = importlib.util.spec_from_file_location("deftfolk_filters", ANSIBLE / "filter_plugins" / "deftfolk.py")
filters = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(filters)
try:
    import jinja2  # installed with the pinned Ansible (CI: .github/ci-requirements.txt)
except ImportError:  # pragma: no cover
    jinja2 = None

CFG = json.loads((OSD / "openshell.json").read_text())
DIGEST = re.compile(r"^[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+(:[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
try:
    import yaml  # optional: CI runs without PyYAML, the regex checks below still run there
except ImportError:  # pragma: no cover
    yaml = None


class Pins(unittest.TestCase):
    def test_every_artifact_is_pinned(self):
        self.assertRegex(CFG["k3s_image"], DIGEST)
        self.assertRegex(CFG["agent_sandbox"]["controller_image"], DIGEST)
        self.assertRegex(CFG["agent_sandbox"]["manifest_sha256"], SHA256)
        self.assertIn(CFG["agent_sandbox"]["version"], CFG["agent_sandbox"]["manifest_url"])
        self.assertRegex(CFG["chart"]["digest"], r"^sha256:[0-9a-f]{64}$")
        for name, ref in CFG["images"].items():
            self.assertRegex(ref, DIGEST)
            self.assertTrue(ref.startswith(f"quay.io/ai-openshell/{name}@"), name)
        self.assertRegex(CFG["cli"]["darwin_arm64_sha256"], SHA256)
        self.assertRegex(CFG["cli"]["prover_darwin_arm64_sha256"], SHA256)
        self.assertEqual(CFG["cli"]["version"], "v" + CFG["chart"]["version"])
        self.assertRegex(CFG["agents"]["holmes"]["image"], DIGEST)
        self.assertIn("release-publish", CFG["cosign_identity"]["certificate_identity_regexp"])


class Separation(unittest.TestCase):
    def test_own_pod_network_volume_port_and_gateway(self):
        for key in ("pod", "network", "volume", "gateway_name"):
            self.assertTrue(CFG[key].startswith("deftfolk"), key)
        self.assertNotIn(CFG["gateway_port"], (18870,), "another project's gateway port on this Mac")
        self.assertGreater(CFG["gateway_port"], 1024)

    def test_cli_config_is_scoped_to_the_command(self):
        src = ROLE_TEXT + (ROOT / "deploy" / "bin" / "deftfolk_openshell.py").read_text()
        self.assertIn('exec env XDG_CONFIG_HOME=', src)
        self.assertNotRegex(src, r'"\.config"|\.config/openshell"', "never the shared CLI config of other projects")
        self.assertNotRegex(src, r"os\.environ\[\"XDG_")
        self.assertIn("OPENSHELL_TELEMETRY_ENABLED=false", src)

    def test_k3s_publishes_the_gateway_on_loopback_only_and_mounts_no_socket(self):
        text = (ROLE / "templates" / "openshell-k3s.yaml.j2").read_text()
        self.assertEqual(re.findall(r"hostIP: ([0-9.]+)", text), ["127.0.0.1"])
        self.assertRegex(text, r"server/manifests/deftfolk, readOnly: true")
        self.assertNotRegex(text, r"podman\.sock|docker\.sock")

    def test_never_removes_a_volume_or_a_pod(self):
        src = ROLE_TEXT + (ROOT / "deploy" / "bin" / "deftfolk_openshell.py").read_text()
        self.assertNotRegex(src, r'"volume", "rm"|"pod", "rm"|volume rm|pod rm|\[podman, (pod|volume|network), rm')


class Policies(unittest.TestCase):
    def test_every_endpoint_enforces(self):
        for p in [*(OSD / "policies").glob("*.yaml"), *(OSD / "profiles").glob("*.yaml")]:
            text = p.read_text()
            hosts = re.findall(r"^\s*-?\s*host: (\S+)", text, re.M)
            self.assertTrue(hosts, p.name)
            self.assertEqual(len(re.findall(r"enforcement: enforce\b", text)), len(hosts), p.name)
            self.assertNotIn("enforcement: audit", text)
            for h in hosts:
                self.assertNotIn("*", h, f"{p.name}: no wildcard hosts")
                self.assertIn(h, {"host.openshell.internal", "api.github.com", "${LLM_HOST}"}, p.name)

    def test_holmes_reads_only(self):
        text = (OSD / "policies" / "holmes.yaml").read_text()
        methods = re.findall(r"method: (\S+),", text)
        self.assertTrue(set(methods) <= {"GET", "POST"})
        self.assertEqual(sorted(re.findall(r'method: POST, path: "([^"]+)"', text)), ["/api/v1/query", "/api/v1/query_range"])
        self.assertNotIn("${MM_HOST_PORT}", text, "HolmesGPT never reaches chat")
        obs = (OSD / "profiles" / "deftfolk-observer-holmes.yaml").read_text()
        self.assertEqual(re.findall(r"method: (\S+),", obs), ["GET"])

    @unittest.skipUnless(yaml, "PyYAML not installed")
    def test_filesystem_policies(self):
        for p in (OSD / "policies").glob("*.yaml"):
            pol = yaml.safe_load(re.sub(r"\$\{[A-Z_]+\}", "1", p.read_text()))
            fs = pol["filesystem_policy"]
            paths = fs["read_only"] + fs["read_write"]
            self.assertNotIn("/", paths)
            self.assertFalse(any(x.startswith(("/root", "/home", "/var/run/secrets")) for x in paths), p.name)
            self.assertNotIn("/etc", fs["read_write"])
            for rule in pol.get("network_policies", {}).values():
                self.assertTrue(rule["binaries"], p.name)

    def test_hermes_known_limit_is_documented_where_it_applies(self):
        self.assertIn("REAL values", (OSD / "policies" / "hermes.yaml").read_text())
        self.assertIn("websocket", (ROOT / "docs" / "SRE.md").read_text())


class Converge(unittest.TestCase):
    """The openshell role (deploy/ansible/roles/openshell). End-to-end runs need a gateway; these check its text and
    render its templates and profiles with the same filters."""

    def test_secrets_travel_as_environment_names_never_argv(self):
        agents = (ROLE / "tasks" / "agents.yml").read_text()
        create = agents[agents.index("- name: Create or update the providers"):agents.index("- name: Existing sandboxes")]
        self.assertIn('environment: "{{ item.creds }}"', create)
        self.assertIn("--credential {{ k }}", create)
        self.assertNotRegex(create, r"--credential \{\{ k \}\}=|item\.creds\[k\]|\{\{ v \}\}")
        sandbox = agents[agents.index("- name: Converge the agent sandboxes"):agents.index("- name: Sandboxes ready")]
        self.assertIn('environment: "{{ item.secret_env }}"', sandbox)
        self.assertIn("--env-from {{ k }}", sandbox)
        self.assertNotRegex(sandbox, r"secret_env\[|secret_env\.values|--env-from \{\{ \(k")
        for block in (create, sandbox):
            self.assertIn("no_log: true", block)

    def test_spec_hash_follows_image_policy_start_mounts_env_and_secrets(self):
        agents = (ROLE / "tasks" / "agents.yml").read_text()
        expr = agents[agents.index("spec_hash: >-"):agents.index("have_hash:")]
        for part in ("item.image", "item.policy", "item.start", "item.cpu", "item.memory", "item.providers", "item.mounts", "item.env",
                     "item.secret_env | to_json(sort_keys=true)) | hash('sha256')", "item.services"):
            self.assertIn(part, expr)

    def test_llm_profile_comes_from_the_local_endpoint(self):
        src = (OSD / "profiles" / "deftfolk-llm.yaml").read_text()
        prof = filters.deftfolk_fill(src, {"PROFILE_ID": "deftfolk-llm-holmes", "LLM_ENV": "OPENAI_API_KEY", "LLM_HOST": "your-endpoint.example",
                                           "LLM_PORT": "8443", "LLM_PATH": "/v1", "LLM_BINARIES": '["/venv/bin/python*"]'}, "profile")
        self.assertIn("host: your-endpoint.example", prof)
        self.assertIn("port: 8443", prof)
        self.assertIn('path: "/v1/chat/completions"', prof)
        self.assertIn("env_vars: [OPENAI_API_KEY]", prof)
        # Without Ansible the filter raises ValueError; with Ansible installed (CI) it wraps it in AnsibleFilterError.
        with self.assertRaises(Exception) as missing:
            filters.deftfolk_fill(src, {"PROFILE_ID": "x"}, "profile")
        self.assertIn("unset values in profile", str(missing.exception))
        agents = (ROLE / "tasks" / "agents.yml").read_text()
        render_profiles = agents[agents.index("- name: Render the provider profiles"):agents.index("- name: Profiles the gateway has")]
        self.assertNotIn("DEFTFOLK_MODEL_API_KEY }}", render_profiles, "a profile names the credential, never its value")

    @unittest.skipUnless(jinja2, "jinja2 not installed (CI installs it)")
    def test_hermes_mounts_only_when_hermes_is_sandboxed(self):
        env = jinja2.Environment(trim_blocks=True, undefined=jinja2.StrictUndefined)
        tpl = env.from_string((ROLE / "templates" / "openshell-k3s.yaml.j2").read_text())
        values = {"openshell": CFG, "openshell_home": "/d/openshell", "secrets_dir": "/d/secrets", "openshell_spec_sha": "0" * 64}
        pod = tpl.render(os_where={"holmes": "sandbox", "hermes": "pod"}, **values)
        self.assertNotIn("hermes-data", pod)
        pod = tpl.render(os_where={"holmes": "sandbox", "hermes": "sandbox"}, **values)
        self.assertIn("deftfolk-hermes-data", pod)
        self.assertIn(CFG["k3s_image"], pod)
        self.assertIn("volumes-hermes.yaml", ROLE_TEXT)
        self.assertRegex(ROLE_TEXT, r"volumes-hermes\.yaml\"\n    state: absent\n  when: os_where\.hermes != 'sandbox'")

    def test_hermes_is_experimental(self):
        with mock.patch.dict("os.environ", {"DEFTFOLK_OPENSHELL_HERMES": ""}), mock.patch.object(dos, "playbook") as play:
            with self.assertRaises(SystemExit) as e:
                dos.cmd_up("hermes")
        self.assertIn("experimental", str(e.exception))
        play.assert_not_called()
        self.assertIn("lookup('ansible.builtin.env', 'DEFTFOLK_OPENSHELL_HERMES') == 'experimental'", ROLE_TEXT, "the role refuses too")

    def test_isolation_probes_cover_refusals_and_allowed_paths(self):
        probe = (ROLE / "tasks" / "probe.yml").read_text()
        self.assertIn("https://example.com/", probe)
        holmes = probe[probe.index("holmes: >-"):probe.index("hermes: >-")]
        self.assertEqual(re.findall(r"'(\w+)': \[[^\]]*, 200\]", holmes), ["prometheus"])
        for name in ("silence_write", "mattermost"):
            self.assertIn(f"'{name}'", holmes)
        hermes = probe[probe.index("hermes: >-"):probe.index("openshell_probe_python")]
        self.assertEqual(re.findall(r"'(\w+)': \[[^\]]*, 200\]", hermes), ["mattermost"])
        self.assertIn("'observer'", hermes)

    def test_rollback_keeps_volumes(self):
        calls, plays = [], []
        with mock.patch.object(dos, "run", side_effect=lambda argv, **k: calls.append(argv) or mock.Mock(returncode=0, stdout="")), \
                mock.patch.object(dos, "playbook", side_effect=lambda play, check=False, **extra: plays.append((play, extra))):
            dos.cmd_rollback("hermes")
        self.assertEqual(plays, [("openshell-down.yml", {"rollback_agent": "hermes"})])
        flat = [" ".join(c) for c in calls]
        self.assertTrue(any("-type l -delete" in c for c in flat))
        self.assertFalse(any("volume rm" in c or "pod rm" in c for c in flat))
        down = (ROLE / "tasks" / "down.yml").read_text()
        self.assertIn("combine({rollback_agent: 'pod'})", down)
        self.assertNotRegex(down, r"volume rm|\[podman, volume")


if __name__ == "__main__":
    unittest.main()
