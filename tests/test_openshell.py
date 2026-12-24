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
        src = (ROOT / "deploy" / "bin" / "deftfolk_openshell.py").read_text()
        self.assertIn('exec env XDG_CONFIG_HOME=', src)
        self.assertNotRegex(src, r'"\.config"|\.config/openshell"', "never the shared CLI config of other projects")
        self.assertNotRegex(src, r"os\.environ\[\"XDG_")
        self.assertIn("OPENSHELL_TELEMETRY_ENABLED=false", src)

    def test_k3s_publishes_the_gateway_on_loopback_only_and_mounts_no_socket(self):
        text = (OSD / "k3s.yaml").read_text()
        self.assertEqual(re.findall(r"hostIP: ([0-9.]+)", text), ["127.0.0.1"])
        self.assertRegex(text, r"server/manifests/deftfolk, readOnly: true")
        self.assertNotRegex(text, r"podman\.sock|docker\.sock")

    def test_never_removes_a_volume_or_a_pod(self):
        src = (ROOT / "deploy" / "bin" / "deftfolk_openshell.py").read_text()
        self.assertNotRegex(src, r'"volume", "rm"|"pod", "rm"|volume rm|pod rm')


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
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        (d / "secrets").mkdir()
        (d / "secrets" / "endpoint.env").write_text("DEFTFOLK_MODEL_BASE_URL=https://your-endpoint.example:8443/v1\nDEFTFOLK_MODEL_API_KEY=key-value-xyz\n")
        (d / "secrets" / "sre.env").write_text("SRE_OBSERVER_TOKEN=observer-token-value\nSRE_HOLMES_API_KEY=holmes-api-key-value\n")
        (d / "secrets" / "dashboard.env").write_text("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD=dash-pass-value\n")
        for k, v in {"DIR": d, "SECRETS": d / "secrets", "HOME": d / "openshell", "CLI": d / "openshell" / "os",
                     "AGENTS_FILE": d / "openshell" / "agents.json"}.items():
            p = mock.patch.object(dos, k, v)
            p.start()
            self.addCleanup(p.stop)

    def test_create_argv_carries_names_never_values(self):
        for agent in ("holmes", "hermes"):
            with mock.patch.dict("os.environ", {"HERMES_IMAGE": "localhost/deftfolk-hermes:test"}):
                spec = dos.sandbox_spec(agent)
            argv = " ".join(dos.create_argv(spec, Path("/x/policy.yaml")))
            for secret in ("key-value-xyz", "observer-token-value", "holmes-api-key-value", "dash-pass-value"):
                self.assertNotIn(secret, argv, agent)
            for k in spec["secret_env"]:
                self.assertIn(f"--env-from {k}", argv)

    def test_spec_hash_is_stable_and_follows_the_policy(self):
        a, b = dos.sandbox_spec("holmes"), dos.sandbox_spec("holmes")
        self.assertEqual(a["sha"], b["sha"])
        with mock.patch.object(dos, "ports", return_value={**dos.ports(), "SRE_PROMETHEUS_PORT": "29702"}):
            self.assertNotEqual(dos.sandbox_spec("holmes")["sha"], a["sha"])

    def test_llm_profile_comes_from_the_local_endpoint(self):
        prof = dos.render_profiles()["deftfolk-llm-holmes"]
        self.assertIn("host: your-endpoint.example", prof)
        self.assertIn("port: 8443", prof)
        self.assertIn('path: "/v1/chat/completions"', prof)
        self.assertIn("env_vars: [OPENAI_API_KEY]", prof)
        self.assertNotIn("key-value-xyz", prof)

    def test_hermes_mounts_only_when_hermes_is_sandboxed(self):
        manifests, pod = dos.render_platform({"holmes": "sandbox", "hermes": "pod"})
        self.assertNotIn("hermes-data", pod)
        self.assertNotIn("volumes-hermes.yaml", manifests)
        manifests, pod = dos.render_platform({"holmes": "sandbox", "hermes": "sandbox"})
        self.assertIn("deftfolk-hermes-data", pod)
        self.assertIn("volumes-hermes.yaml", manifests)
        self.assertNotRegex(pod, r"\$\{[A-Z_]+\}")

    def test_hermes_is_experimental(self):
        with self.assertRaises(SystemExit) as e:
            dos.cmd_up("hermes")
        self.assertIn("experimental", str(e.exception))

    def test_isolation_probes_cover_refusals_and_allowed_paths(self):
        t = dos.probe_targets("holmes")
        self.assertEqual(t["unlisted_host"][0], "https://example.com/")
        self.assertEqual({k for k, v in t.items() if v[2] == 200}, {"prometheus"})
        self.assertIn("silence_write", t)
        self.assertIn("mattermost", t)
        h = dos.probe_targets("hermes")
        self.assertEqual({k for k, v in h.items() if v[2] == 200}, {"mattermost"})
        self.assertIn("observer", h)

    def test_rollback_keeps_volumes(self):
        calls = []
        with mock.patch.object(dos, "run", side_effect=lambda argv, **k: calls.append(argv) or mock.Mock(returncode=0, stdout="")):
            dos.cmd_rollback("hermes")
        flat = [" ".join(c) for c in calls]
        self.assertTrue(any("-type l -delete" in c for c in flat))
        self.assertFalse(any("volume rm" in c or "pod rm" in c for c in flat))
        self.assertEqual(json.loads(dos.AGENTS_FILE.read_text())["hermes"], "pod")


if __name__ == "__main__":
    unittest.main()
