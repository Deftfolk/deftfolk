#!/usr/bin/env python3
"""`make sre-lint`: render the SRE config with placeholder values and check it with the PINNED tools.

promtool check rules + unit tests (rules_test.yml), promtool check config, amtool check-config and the blackbox
exporter's --config.check, each in a short-lived container with no network. Needs Podman; changes nothing in
the stack. The scratch directory sits under ~/.cache because the Podman machine shares only the home folder.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "deploy" / "bin"))


def main() -> int:
    base = Path.home() / ".cache"
    base.mkdir(exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="deftfolk-sre-lint-", dir=base))
    try:
        (scratch / "config").mkdir()
        (scratch / "secrets").mkdir()
        (scratch / "config" / "models.json").write_text(json.dumps({"coordinator_model": "publishers/example/models/placeholder"}))
        (scratch / "secrets" / "endpoint.env").write_text("DEFTFOLK_MODEL_BASE_URL=https://your-endpoint.example/v1\nDEFTFOLK_MODEL_API_KEY=placeholder\n")
        os.environ["DEFTFOLK_DIR"] = str(scratch)
        import deftfolk_sre as ds
        ds.DIR, ds.SECRETS, ds.STATE = scratch, scratch / "secrets", scratch / "sre"
        _, v, _ = ds.collect()
        files, _ = ds.render(v)
        out = scratch / "out"
        for rel, text in files.items():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / rel).write_text(text)
        shutil.copy(HERE / "rules_test.yml", out / "prometheus" / "rules_test.yml")
        sec = scratch / "sec"
        sec.mkdir()
        (sec / "webhook-token").write_text("placeholder")
        (sec / "deadman-url").write_text("https://example.org/ping")
        (sec / "model-key").write_text("placeholder")
        img = ds.IMAGES
        checks = [
            ["--entrypoint", "promtool", "-v", f"{out / 'prometheus'}:/p:ro", "-w", "/p", img["SRE_PROMETHEUS_IMAGE"], "check", "rules", "rules.yml"],
            ["--entrypoint", "promtool", "-v", f"{out / 'prometheus'}:/p:ro", "-w", "/p", img["SRE_PROMETHEUS_IMAGE"], "test", "rules", "rules_test.yml"],
            ["--entrypoint", "promtool", "-v", f"{out / 'prometheus'}:/p:ro", img["SRE_PROMETHEUS_IMAGE"], "check", "config", "--syntax-only", "/p/prometheus.yml"],
            ["--entrypoint", "amtool", "-v", f"{out / 'alertmanager'}:/a:ro", "-v", f"{sec}:/run/secrets/alertmanager:ro", img["SRE_ALERTMANAGER_IMAGE"],
             "check-config", "/a/alertmanager.yml"],
            ["--entrypoint", "/bin/blackbox_exporter", "-v", f"{HERE / 'blackbox.yml'}:/b.yml:ro", "-v", f"{sec}:/run/secrets/blackbox:ro",
             img["SRE_BLACKBOX_IMAGE"], "--config.file=/b.yml", "--config.check"],
        ]
        rc = 0
        for args in checks:
            proc = subprocess.run(["podman", "run", "--rm", "--network", "none", *args], capture_output=True, text=True)
            name = " ".join(a for a in args if not a.startswith(("-", "/", str(scratch))) and "@sha256" not in a)[:60]
            print(f"{'ok  ' if proc.returncode == 0 else 'FAIL'} {name}")
            if proc.returncode:
                print((proc.stdout + proc.stderr)[-1500:])
                rc = 1
        return rc
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
