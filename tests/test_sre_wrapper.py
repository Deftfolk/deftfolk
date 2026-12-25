"""`deftfolk sre` on sre-core (deploy/bin/deftfolk_sre.py, D-164; journey: Deftfolk/skills journeys/incident.md): the pin is
checked, provenance is verified fail-closed, the extracted collection must match the pinned sha256, the previous core is
kept, the kill switch is a file, unsupported commands refuse, and no secret reaches argv or the terminal. Temp dirs and
fakes only: no network, no podman, no Ansible."""
from __future__ import annotations
import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy" / "bin"))
import deftfolk_sre as ds  # noqa: E402

TARBALL = b"collection bytes"
PIN = {"image": "ghcr.io/deftfolk/sre-core@sha256:" + "a" * 64, "commit": "b" * 40,
       "collection": "deftfolk-sre_core-9.9.9.tar.gz", "collection_sha256": hashlib.sha256(TARBALL).hexdigest()}


def fake_core(dest: Path, tarball: bytes = TARBALL, marker: str = "new") -> None:
    (dest / ds.PLAYBOOKS).mkdir(parents=True)
    for play in ("install.yml", "down.yml", "test.yml"):
        (dest / ds.PLAYBOOKS / play).write_text("- hosts: localhost\n")
    (dest / "dist").mkdir()
    (dest / "dist" / PIN["collection"]).write_bytes(tarball)
    (dest / "marker").write_text(marker)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "state"
        p = mock.patch.object(ds, "state_root", return_value=self.root)
        p.start()
        self.addCleanup(p.stop)

    def gh(self, rc=0):
        """`gh` present; `gh attestation verify` exits rc. Returns the list of commands run."""
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return mock.Mock(returncode=rc if argv[0] == "gh" else 0, stdout="", stderr="no attestation" if rc else "")
        for p in (mock.patch.object(ds.shutil, "which", return_value="/usr/bin/gh"), mock.patch.object(ds, "run", side_effect=run)):
            p.start()
            self.addCleanup(p.stop)
        return calls


class Pin(Base):
    def test_the_repository_pin_is_valid(self):
        pin = ds.load_pin()
        self.assertRegex(pin["image"], ds.IMAGE)

    def test_a_malformed_pin_is_refused(self):
        for key, bad in (("image", "ghcr.io/deftfolk/sre-core:latest"), ("image", "docker.io/evil/sre-core@sha256:" + "a" * 64),
                         ("commit", "main"), ("collection", "../x.tar.gz"), ("collection_sha256", "0" * 63)):
            f = self.root.parent / "pin.json"
            f.write_text(json.dumps({**PIN, key: bad}))
            with self.subTest(key=key, value=bad), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                ds.load_pin(f)

    def test_the_core_matches_only_with_the_pinned_checksum(self):
        good, bad = self.root / "good", self.root / "bad"
        fake_core(good)
        fake_core(bad, tarball=b"tampered")
        self.assertTrue(ds.core_matches(good, PIN))
        self.assertFalse(ds.core_matches(bad, PIN))
        self.assertFalse(ds.core_matches(self.root / "missing", PIN))


class Provenance(Base):
    def test_verified_with_the_main_branch_and_hosted_runners(self):
        calls = self.gh(0)
        with contextlib.redirect_stdout(io.StringIO()):
            ds.verify_provenance(PIN["image"])
        self.assertEqual(calls, [["gh", "attestation", "verify", f"oci://{PIN['image']}", "--repo", "Deftfolk/sre-core",
                                  "--deny-self-hosted-runners", "--source-ref", "refs/heads/main"]])

    def test_fails_closed(self):
        self.gh(1)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            ds.verify_provenance(PIN["image"])
        self.assertIn("NOT verified", err.getvalue())
        with mock.patch.object(ds.shutil, "which", return_value=None), self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            ds.verify_provenance(PIN["image"])

    def test_gh_reads_podmans_registry_login_by_symlink(self):
        """The image is private: gh sees podman's login through a symlinked DOCKER_CONFIG, never a copy of it."""
        self.root.mkdir(parents=True, exist_ok=True)
        auth = self.root / "auth.json"
        auth.write_text('{"auths": {}}')
        seen = {}

        def run(argv, **kw):
            cfg = Path(kw["env"]["DOCKER_CONFIG"]) / "config.json"
            seen.update(link=cfg.is_symlink(), target=cfg.resolve())
            return mock.Mock(returncode=0, stdout="", stderr="")
        env = {k: v for k, v in os.environ.items() if k != "DOCKER_CONFIG"}
        with mock.patch.dict(os.environ, {**env, "REGISTRY_AUTH_FILE": str(auth)}, clear=True), \
                mock.patch.object(ds.shutil, "which", return_value="/usr/bin/gh"), \
                mock.patch.object(ds, "run", side_effect=run), contextlib.redirect_stdout(io.StringIO()):
            ds.verify_provenance(PIN["image"])
        self.assertEqual(seen, {"link": True, "target": auth.resolve()})

    def test_nothing_is_extracted_without_provenance(self):
        self.gh(1)
        with mock.patch.object(ds, "extract") as extract, self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            ds.ensure_core(PIN, self.root)
        extract.assert_not_called()


class Extract(Base):
    def test_a_new_release_replaces_the_core_and_keeps_the_previous(self):
        self.gh(0)
        fake_core(self.root / "core", tarball=b"older release", marker="old")
        with mock.patch.object(ds, "extract", side_effect=lambda image, dest: fake_core(dest)), \
                contextlib.redirect_stdout(io.StringIO()):
            core = ds.ensure_core(PIN, self.root)
        self.assertEqual(core, self.root / "core")
        self.assertEqual((core / "marker").read_text(), "new")
        self.assertEqual((self.root / "core.prev" / "marker").read_text(), "old")
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(".core.")], [], "no temporary left")

    def test_a_tampered_collection_is_refused_and_the_core_kept(self):
        self.gh(0)
        fake_core(self.root / "core", tarball=b"older release", marker="old")
        with mock.patch.object(ds, "extract", side_effect=lambda image, dest: fake_core(dest, tarball=b"tampered")), \
                self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err, \
                contextlib.redirect_stdout(io.StringIO()):
            ds.ensure_core(PIN, self.root)
        self.assertIn("does not match the pinned sha256", err.getvalue())
        self.assertEqual((self.root / "core" / "marker").read_text(), "old")
        self.assertFalse((self.root / "core.prev").exists())
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(".core.")], [])

    def test_the_pinned_core_is_not_extracted_again(self):
        calls = self.gh(0)
        fake_core(self.root / "core")
        with mock.patch.object(ds, "extract") as extract, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ds.ensure_core(PIN, self.root), self.root / "core")
        extract.assert_not_called()
        self.assertEqual(calls[0][:3], ["gh", "attestation", "verify"], "provenance is verified on every use")

    def test_plan_changes_nothing(self):
        self.gh(0)
        fake_core(self.root / "core", tarball=b"older release", marker="old")
        seen = []
        with mock.patch.object(ds, "extract", side_effect=lambda image, dest: fake_core(dest)), \
                mock.patch.object(ds, "playbook", side_effect=lambda core, play, pin, check=False, skip_eval=False:
                                  seen.append((core.exists(), (core / "marker").read_text(), play, check))), \
                contextlib.redirect_stdout(io.StringIO()):
            ds.cmd_plan(PIN)
        self.assertEqual(seen, [(True, "new", "install.yml", True)])
        self.assertEqual((self.root / "core" / "marker").read_text(), "old")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["core"], "the temporary core is removed")


class Playbooks(Base):
    def test_extra_vars_are_paths_and_switches(self):
        argv = ds.playbook_argv("/venv/bin/ansible-playbook", self.root / "core", "install.yml", PIN, check=True)
        self.assertEqual(argv[1], str(self.root / "core" / ds.PLAYBOOKS / "install.yml"))
        self.assertEqual(argv[2:4], ["--check", "--diff"])
        extra = json.loads(argv[-1])
        self.assertEqual(extra, {"sre_pack_file": str(ds.PACK_FILE), "sre_secrets_dir": str(self.root / "secrets"),
                                 "sre_core_dir": str(self.root / "core"), "sre_image": PIN["image"], "sre_actuator_mode": "execute",
                                 "sre_extra_env": {"DEFTFOLK_DIR": str(ds.instance_dir())}})
        with mock.patch.dict("os.environ", {"SRE_ACTUATOR_MODE": "dry-run"}):
            skip = json.loads(ds.playbook_argv("x", self.root / "core", "install.yml", PIN, skip_eval=True)[-1])
        self.assertEqual((skip["skip_eval"], skip["sre_actuator_mode"]), (True, "dry-run"))
        with mock.patch.dict("os.environ", {"SRE_ACTUATOR_MODE": "yolo"}), self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            ds.playbook_argv("x", self.root / "core", "install.yml", PIN)

    def test_the_host_jobs_get_this_instance_directory(self):
        """The observer's plugin reads the instance's pin and switch: a custom DEFTFOLK_DIR must reach the host jobs."""
        with mock.patch.dict("os.environ", {"DEFTFOLK_DIR": str(self.root / "instance")}):
            extra = json.loads(ds.playbook_argv("x", self.root / "core", "install.yml", PIN)[-1])
        self.assertEqual(extra["sre_extra_env"], {"DEFTFOLK_DIR": str((self.root / "instance").resolve())})

    def test_commands_run_the_core_playbooks(self):
        fake_core(self.root / "core")
        cases = [(["up"], ("install.yml", False, False)), (["up", "--skip-eval"], ("install.yml", False, True)),
                 (["down"], ("down.yml", False, False)), (["test"], ("test.yml", False, False))]
        for argv, want in cases:
            with self.subTest(argv=argv), mock.patch.object(ds, "load_pin", return_value=PIN), \
                    mock.patch.object(ds, "ensure_core", return_value=self.root / "core"), \
                    mock.patch.object(ds, "playbook") as play, contextlib.redirect_stderr(io.StringIO()):
                ds.main(argv)
            play.assert_called_once_with(self.root / "core", want[0], PIN, **({"skip_eval": want[2]} if argv[0] == "up" else {}))

    def test_up_refuses_unknown_arguments_and_down_needs_a_core(self):
        with mock.patch.object(ds, "load_pin", return_value=PIN), mock.patch.object(ds, "playbook") as play, \
                contextlib.redirect_stderr(io.StringIO()):
            for argv in (["up", "--force"], ["down"], ["test"]):
                with self.subTest(argv=argv), self.assertRaises(SystemExit):
                    ds.main(argv)
        play.assert_not_called()

    def test_uninstall_stops_and_says_removal_is_manual(self):
        fake_core(self.root / "core")
        with mock.patch.object(ds, "load_pin", return_value=PIN), mock.patch.object(ds, "playbook") as play, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            ds.main(["uninstall"])
        play.assert_called_once_with(self.root / "core", "down.yml", PIN)
        self.assertIn("removal is manual", out.getvalue())
        self.assertIn(ds.ISSUES, out.getvalue())


class Runtime(Base):
    def test_kill_switch_is_the_disabled_file(self):
        f = self.root / "sre" / "config" / "disabled"
        with contextlib.redirect_stdout(io.StringIO()):
            ds.main(["disable"])
            self.assertTrue(f.is_file())
            ds.main(["enable"])
            self.assertFalse(f.exists())
            ds.main(["enable"])   # idempotent

    def test_propose_and_reset_refuse(self):
        for argv in (["propose", "restart_container", "searxng", "--reason", "x"], ["actions", "reset", "a", "t"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()) as err:
                ds.main(argv)
            self.assertEqual(e.exception.code, 2)
            self.assertIn("not supported by sre-core yet", err.getvalue())
            self.assertIn("/issues/59", err.getvalue())

    def test_actions_status_prints_known_plain_fields_only(self):
        audit = self.root / "sre" / "actuator" / "audit.jsonl"
        audit.parent.mkdir(parents=True)
        rec = {"at": "2026-12-25T17:17:00Z", "event": "executed", "action": "restart_container", "params": {"target": "searxng"},
               "level": "APPROVE", "id": "act-1", "signed": {"sig": "SECRET-SIGNATURE"}, "detail": "SECRET-DETAIL"}
        audit.write_text("not json\n" + json.dumps(rec) + "\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ds.main(["actions"])
        self.assertIn("event=executed action=restart_container target=searxng level=APPROVE id=act-1", out.getvalue())
        self.assertNotIn("SECRET", out.getvalue())

    def test_ask_needs_a_question(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            ds.main(["ask", "  "])

    def test_unknown_command_prints_the_usage(self):
        with self.assertRaises(SystemExit) as e:
            ds.main(["frobnicate"])
        self.assertEqual(e.exception.code, ds.__doc__)

    def test_last_eval_reads_the_pass_rate(self):
        self.assertIn("none", ds.last_eval(self.root))
        (self.root / "sre" / "eval").mkdir(parents=True)
        (self.root / "sre" / "eval" / "last.json").write_text(json.dumps({"pass_rate": 0.9333, "passed": 14, "cases": 15}))
        self.assertTrue(ds.last_eval(self.root).startswith("93% (14/15)"))

    def test_the_wrapper_holds_no_sre_implementation(self):
        src = (ROOT / "deploy" / "bin" / "deftfolk_sre.py").read_text()
        found = re.findall(r"deploy/sre(?![-\w])|\"deploy\" / \"sre\"(?!-)|import render|sre_bridge|sre_actuator\.py", src)
        self.assertEqual(found, [], "the wrapper delegates to sre-core")
        self.assertNotIn("print(key", src)


if __name__ == "__main__":
    unittest.main()
