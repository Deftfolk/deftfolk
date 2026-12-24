"""No endpoint, key, token or credential may reach git (owner rule, 2026-12-23).

The local check compares every tracked file with the values in the gitignored instance (.local or ~/.deftfolk) when it
exists, so the values themselves never appear in the repository. The generic check runs everywhere, including CI.
"""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_HOSTS = {"your-endpoint.example", "chat.example.org", "example.org", "api.openai.com", "platform.openai.com"}


GENERATED = re.compile(r"^\.github/(workflows/(engineer|reviewer|release-growth)(\.lock\.yml|\.md)|aw/)")


def tracked_files():
    """Tracked files, minus the workflows gh-aw generates when Deftfolk connects to itself: D-113 allows the endpoint
    there (gh-aw compiles it into its firewall). Keys are still checked everywhere by test_no_credential_shapes."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    for name in filter(None, out.split("\0")):
        if GENERATED.match(name):
            continue
        path = ROOT / name
        if path.is_file():
            try:
                yield name, path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue


def instance_dirs():
    for d in (ROOT / ".local" / "instance", ROOT / ".local", Path(os.environ.get("DEFTFOLK_DIR", Path.home() / ".deftfolk"))):
        if (d / "secrets").is_dir() or (d / "config").is_dir():
            yield d


def local_values():
    """Endpoint details and every secret value of the local instance (never printed)."""
    values = set()
    for d in instance_dirs():
        models = d / "config" / "models.json"
        if models.exists():
            m = json.loads(models.read_text())
            values |= {m.get("model_base_url", ""), m.get("model_host", "")}
            values |= {v.rsplit("/", 1)[0] + "/" for k, v in m.items() if k.endswith("_model") and "/" in str(v)}
        for f in (d / "secrets").rglob("*") if (d / "secrets").is_dir() else []:
            if not f.is_file():
                continue
            text = f.read_text(errors="ignore")
            if f.suffix == ".pem":
                values |= {line for line in text.splitlines() if len(line) >= 40 and "-----" not in line}
            elif f.suffix in (".env", ".token", ".pass", ""):
                values |= {line.split("=", 1)[-1].strip() for line in text.splitlines() if line.strip() and not line.startswith("#")}
    return {v for v in values if len(v) >= 12 and v not in ALLOWED_HOSTS and not v.startswith("https://your-endpoint")}


CREDENTIAL = re.compile(r"(sk-[A-Za-z0-9_-]{32,}|github_pat_[A-Za-z0-9_]{40,}|gh[pousr]_[A-Za-z0-9]{36,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
                        r"|xox[abpr]-[A-Za-z0-9-]{20,}|AKIA[0-9A-Z]{16}|glpat-[A-Za-z0-9_-]{20,}"
                        r"|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{5,}|Bearer [A-Za-z0-9._~+/-]{24,})")
# The keys that carry the endpoint in crew/models.example.json and the deploy files, and its placeholder host.
EXAMPLE = json.loads((ROOT / "crew/models.example.json").read_text())
PLACEHOLDER_HOST = EXAMPLE["model_host"]
ENDPOINT_KEYS = [k for k in EXAMPLE if k.startswith("model_")] + ["OPENAI_BASE_URL", "DEFTFOLK_MODEL_BASE_URL"]
ENDPOINT_SETTING = re.compile(r"[\"']?\b(" + "|".join(ENDPOINT_KEYS) + r")[\"']?\s*[:=]\s*[\"']?([^\s\"',}]+)")


def endpoint_values(text):
    """Values set for an endpoint key that are not a placeholder, a template or a variable reference."""
    out = []
    for _, value in ENDPOINT_SETTING.findall(text):
        host = re.sub(r"^[a-z]+://", "", value).split("/")[0].split(":")[0]
        reserved = host.rsplit(".", 1)[-1] in ("example", "test", "invalid", "localhost")  # RFC 2606 names
        if "{{" in value or "$" in value or value.startswith("...") or host in ALLOWED_HOSTS | {PLACEHOLDER_HOST} or reserved:
            continue
        if "." in host or re.fullmatch(r"[0-9.]+", host):
            out.append(value)
    return out


class NoLeaks(unittest.TestCase):
    def test_no_local_endpoint_or_secret_in_tracked_files(self):
        values = local_values()
        if not values:
            self.skipTest("no local instance to compare with")
        hits = sorted({name for name, text in tracked_files() for v in values if v in text})
        self.assertEqual(hits, [], "tracked files contain a local endpoint, model ID prefix or secret value")

    def test_no_model_endpoint_urls(self):
        for name, text in tracked_files():
            for host in re.findall(r"https://([a-z0-9.-]+\.[a-z]{2,})(?::\d+)?/v1\b", text):
                self.assertIn(host, ALLOWED_HOSTS, f"{name}: model endpoint URLs belong in the local config, not git")

    def test_shapes_catch_real_looking_values(self):  # L3: the generic checks must be able to fail, with or without an instance
        samples = ["sk-" + "a1" * 20, "sk-proj-" + "Ab3_" * 10, "github_pat_" + "x1" * 30, "ghp_" + "Z9" * 18,
                   "-----BEGIN RSA " + "PRIVATE KEY-----", "xoxb-" + "1234-" * 5, "AKIA" + "ABCDEFGH" * 2,
                   "glpat-" + "q" * 20, "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxIn0.sig", "Bearer " + "t0k" * 10]
        for s in samples:
            self.assertRegex(s, CREDENTIAL, s[:6])
        for line in ('"model_base_url": "https://llm.' + 'acme-ai.net/v1"', "OPENAI_BASE_URL: https://10.0.0." + "5:8000/v1",
                     "DEFTFOLK_MODEL_BASE_URL=http://inference." + "corp.internal/v1", '"model_host": "gpu.' + 'acme-ai.net"'):
            self.assertTrue(endpoint_values(line), line)
        for line in ('"model_base_url": "https://your-endpoint.example/v1"', "OPENAI_BASE_URL: {{model_base_url}}",
                     "DEFTFOLK_MODEL_BASE_URL=...", '"model_host": "your-endpoint.example"', "OPENAI_BASE_URL: ${{ x }}",
                     "-e OPENAI_BASE_URL=\"$$DEFTFOLK_MODEL_BASE_URL\""):
            self.assertFalse(endpoint_values(line), line)

    def test_endpoint_keys_hold_only_placeholders(self):  # L3: real endpoint values never sit under the example's keys
        hits = sorted({f"{name}: {v}" for name, text in tracked_files() if name != "tests/test_no_leaks.py"
                       for v in endpoint_values(text)})
        self.assertEqual(hits, [], "endpoint settings in git must be placeholders like the example config's")

    def test_no_credential_shapes(self):
        shapes = CREDENTIAL
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        everything = [(n, (ROOT / n).read_text(errors="ignore")) for n in filter(None, out.split("\0")) if (ROOT / n).is_file()]
        for name, text in everything:  # keys are checked in every file, generated workflows included
            if name.startswith("tests/"):
                continue  # tests carry deliberately fake tokens
            self.assertNotRegex(text, shapes, f"{name}: looks like a credential")
