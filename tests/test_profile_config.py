"""D-160: every profile's config.yaml and .env are rendered on the host and mounted read-only from a ConfigMap and a
Secret, instead of hundreds of `hermes config set` calls into the running container."""
import copy
import importlib.util
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures/profiles_before_d160.json"
ENVIRON = {"CONNECTED_REPOS": "o/r", "DEFTFOLK_PEER_CHAT": "1", "DEFTFOLK_TIMEZONE": "UTC", "DEFTFOLK_CASES": "",
           "WEB_EXTRACT_BACKEND": "", "FIRECRAWL_API_URL": ""}
SECRET_VALUES = ("fake-model-key", "fake-ro-token", "tok-")


def load_configure():
    spec = importlib.util.spec_from_file_location("deftfolk_configure_d160", ROOT / "deploy/bin/deftfolk_configure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def instance(directory, pack):
    """The fake instance the fixture was captured from (tests/fixtures/profiles_before_d160.json says how)."""
    secrets = directory / "secrets"
    (secrets / "apps").mkdir(parents=True)
    (directory / "config").mkdir()
    (directory / "config/models.json").write_text((ROOT / "crew/models.example.json").read_text())
    for app in ("chief-of-staff", "pm"):
        (secrets / "apps" / f"{app}.json").write_text(json.dumps({"client_id": f"Iv1.fake{app}", "installation_id": 123}))
    (secrets / "endpoint.env").write_text("DEFTFOLK_MODEL_API_KEY=fake-model-key\n")
    (secrets / "gh-readonly.token").write_text("fake-ro-token\n")
    lines = ["MM_OWNER_ID=owner123", "MM_CHANNEL_DECISIONS=chandec", "MM_CHANNEL_CREW=chancrew", "MM_OWNER_PASSWORD=x"]
    lines += [f"MM_TOKEN_{n.upper().replace('-', '_')}=tok-{n}" for n, p in pack["profiles"].items() if p.get("bot") is not False]
    (secrets / "mattermost.env").write_text("\n".join(lines) + "\n")


class Rendering(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        instance(self.dir, json.loads((ROOT / "crew/hermes/profiles.json").read_text()))
        self.c = load_configure()
        self.patches = [mock.patch.object(self.c, "DIR", self.dir), mock.patch.object(self.c, "SECRETS", self.dir / "secrets"),
                        mock.patch.object(self.c, "CREW", ROOT / "crew"), mock.patch.object(self.c, "owner_login", lambda: "owner"),
                        mock.patch.dict(os.environ, ENVIRON)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def rendered(self):
        return self.c.render_profiles(self.c.load_inputs())

    def test_rendered_profiles_match_what_configure_set_before(self):
        """The fixture is what Hermes v1.0.8 held after the previous configure's `hermes config set` calls and .env
        writes on this fake instance, read from a throwaway container: the rendered files mean exactly the same."""
        before = json.loads(FIXTURE.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            crew, home = Path(tmp) / "crew", Path(tmp) / "home"
            (crew / "hermes").mkdir(parents=True)
            (crew / "hermes/profiles.json").write_text(json.dumps(before["pack"]))
            home.mkdir()
            instance(home, before["pack"])
            with mock.patch.object(self.c, "CREW", crew), mock.patch.object(self.c, "DIR", home), \
                    mock.patch.object(self.c, "SECRETS", home / "secrets"):
                rendered = self.rendered()
        self.assertEqual(set(rendered), set(before["profiles"]))
        for name, (config, env) in rendered.items():
            with self.subTest(profile=name):
                self.assertEqual(yaml.safe_load(config), before["profiles"][name]["config"])
                lines = [line for line in env.splitlines() if line and not line.startswith("#")]
                self.assertEqual(lines, self.since_capture(before["profiles"][name]["env"], before["pack"]),
                                 "the same lines in the same order")

    def since_capture(self, env, pack):
        """D-159 changed the job profiles' .env after the capture: the feed channel is #activity (none on this
        instance), and the #team channel and the crew bots follow it."""
        out = []
        for line in env:
            if line.startswith("DEFTFOLK_CREW_CHANNEL="):
                out += ["DEFTFOLK_CREW_CHANNEL=", "DEFTFOLK_TEAM_CHANNEL=chancrew",
                        "DEFTFOLK_CREW_BOTS=" + " ".join(n for n, p in pack["profiles"].items() if p.get("bot") is not False)]
            else:
                out.append(line)
        return out

    def test_the_settings_configure_always_applied_are_there(self):
        for name, (config, env) in self.rendered().items():
            doc = yaml.safe_load(config)
            with self.subTest(profile=name):
                self.assertEqual(doc["kanban"], {"auto_decompose": False, "auto_subscribe_on_create": False, "review_dispatch": False})
                self.assertIs(doc["agent"]["bot_mode_protocol"], False)
                self.assertNotIn("memory", doc["platform_toolsets"]["cron"], "audit A4")
                self.assertEqual(doc["skills"]["creation_nudge_interval"], 0)
                self.assertIn("mcp_servers", doc)
                if "MATTERMOST_TOKEN=" in env:
                    self.assertEqual(doc["gateway"]["bot_loop_guard"], self.c.LOOP_GUARD)
                    self.assertIs(doc["platforms"]["mattermost"]["enabled"], True)
                    self.assertIn("MATTERMOST_ALLOW_BOTS=mentions\n", env)
                else:
                    self.assertNotIn("platforms", doc)

    def test_values_are_read_as_hermes_config_set_reads_them(self):
        cli = self.c.cli_value
        self.assertEqual([cli("off"), cli("true"), cli("0"), cli("131072"), cli('["a"]'), cli("x/y"), cli("1.5"), cli("")],
                         [False, True, 0, 131072, ["a"], "x/y", 1.5, ""])
        self.assertEqual(cli("Iv1.fake"), "Iv1.fake")
        self.assertEqual(yaml.safe_load(self.c.to_yaml({"a": {"b": [1, {"c": "on"}], "d": {}}, "e": []})),
                         {"a": {"b": [1, {"c": "on"}], "d": {}}, "e": []}, "strings stay strings")

    def test_the_pms_chat_reads_github_and_only_its_board_runs_and_jobs_write(self):
        # D-166, live 2026-12-25: the PM's chat, woken by a mention, wrote the same spec as the card's board run
        # (sandbox #65 and #66). Hermes gives board runs the `cli` toolsets, so only the chat loses GitHub writes.
        ctx = self.c.load_inputs()
        doc = {}
        for key, value in self.c.profile_settings("pm", ctx["pack"]["profiles"]["pm"], ctx)[0]:
            self.c.set_path(doc, key, self.c.cli_value(value))
        chat, cli, cron = (doc["platform_toolsets"][k] for k in ("mattermost", "cli", "cron"))
        self.assertIn("mcp-github-read", chat)
        self.assertNotIn("mcp-github", chat)
        self.assertIn("mcp-github", cli)
        self.assertIn("mcp-github", cron)
        full, read = doc["mcp_servers"]["github"], doc["mcp_servers"]["github-read"]
        self.assertIn("issue_write", full["tools"]["include"])
        self.assertEqual(read["args"], ["stdio", "--read-only"])
        self.assertFalse(set(read["tools"]["include"]) & self.c.GITHUB_WRITE_TOOLS)
        self.assertIn("issue_read", read["tools"]["include"])
        self.assertEqual(read["env"], full["env"], "the same App, no new credential")
        # The Chief of staff comments and starts the Engineer from chat by design: its chat keeps the full server.
        chief = {}
        for key, value in self.c.profile_settings("chief-of-staff", ctx["pack"]["profiles"]["chief-of-staff"], ctx)[0]:
            self.c.set_path(chief, key, self.c.cli_value(value))
        self.assertIn("mcp-github", chief["platform_toolsets"]["mattermost"])
        self.assertNotIn("github-read", chief["mcp_servers"])

    def test_rendering_is_deterministic(self):
        self.assertEqual(self.rendered(), self.rendered())
        first = self.c.kube_objects(self.rendered())
        self.assertEqual(self.c.rendered_digest(first), self.c.rendered_digest(self.c.kube_objects(self.rendered())))

    def test_the_configmap_holds_no_secret_and_the_secret_holds_every_env(self):
        docs = list(yaml.safe_load_all(self.c.kube_objects(self.rendered())))
        configmap = next(d for d in docs if d["kind"] == "ConfigMap")
        secret = next(d for d in docs if d["kind"] == "Secret")
        self.assertEqual(configmap["metadata"]["name"], "deftfolk-profiles")
        self.assertEqual(secret["metadata"]["name"], "deftfolk-profile-env")
        text = json.dumps(configmap)
        for value in SECRET_VALUES:
            self.assertNotIn(value, text)
        self.assertNotIn("MATTERMOST_TOKEN", text)
        self.assertIn("${GH_TOKEN}", text, "the read-only token reaches the GitHub server by reference only")
        names = json.loads((ROOT / "crew/hermes/profiles.json").read_text())["profiles"]
        self.assertEqual(set(configmap["data"]), {f"{n}.config.yaml" for n in names})
        self.assertEqual(set(secret["stringData"]), {f"{n}.env" for n in names})
        self.assertIn("MATTERMOST_TOKEN=tok-pm\n", secret["stringData"]["pm.env"])
        self.assertIn("DEFTFOLK_MODEL_API_KEY=fake-model-key\n", secret["stringData"]["researcher.env"])

    def test_render_kube_refuses_what_configure_refuses_and_starts_empty_before_the_first_configure(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.c.render_kube()
        self.assertIn("kind: Secret", out.getvalue())
        (self.dir / "config/models.json").unlink()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.c.render_kube()
        docs = list(yaml.safe_load_all(out.getvalue()))
        self.assertEqual({k: v for d in docs for k, v in d.get("data", {}).items()}["pm.config.yaml"], "{}\n")
        self.assertIn("run 'deftfolk configure'", err.getvalue())
        broken = copy.deepcopy(json.loads((ROOT / "crew/hermes/profiles.json").read_text()))
        broken["profiles"]["researcher"]["toolsets"].append("terminal")
        with tempfile.TemporaryDirectory() as crew:
            (Path(crew) / "hermes").mkdir()
            (Path(crew) / "hermes/profiles.json").write_text(json.dumps(broken))
            with mock.patch.object(self.c, "CREW", Path(crew)), self.assertRaises(SystemExit):
                self.c.render_kube()

    stores = "/opt/data/profiles/pm/cron/jobs.json\n/opt/data/profiles/cto/cron/jobs.json\n"

    def configure_calls(self, played):
        calls, self.batches = [], []
        (self.dir / "run").mkdir(exist_ok=True)
        (self.dir / "run/profiles.sha256").write_text(played + "\n")
        listing = "\n".join(f"  {n}  model  running" for n in json.loads((ROOT / "crew/hermes/profiles.json").read_text())["profiles"])
        with mock.patch.object(self.c, "hermes", lambda *a: calls.append(("hermes",) + a) or listing), \
                mock.patch.object(self.c, "hermes_batch", lambda cmds: calls.append(("batch", len(cmds))) or self.batches.append(cmds)), \
                mock.patch.object(self.c, "run", lambda args, **k: calls.append(("run",) + tuple(args)) or self.stores), \
                mock.patch.object(self.c.subprocess, "run", lambda args, **k: calls.append(("run",) + tuple(args))
                                  or mock.Mock(returncode=0)), \
                mock.patch.object(self.c, "prune_jobs", lambda *a: None), mock.patch.object(self.c, "apply_job", lambda *a: None), \
                mock.patch.object(self.c, "resume_jobs", lambda *a: None), mock.patch.object(self.c, "paused_jobs", lambda *a: []), \
                redirect_stdout(io.StringIO()):
            self.c.configure_hermes()
        return calls

    def test_configure_is_idempotent_and_replays_the_pod_only_on_a_change(self):
        digest = self.c.rendered_digest(self.c.kube_objects(self.rendered()))
        unchanged = self.configure_calls(digest)
        self.assertFalse([c for c in unchanged if c[0] == "run" and ("up" in c or "restart" in c)], "nothing changed: no up, no restart")
        self.assertFalse([c for c in unchanged if c[:2] == ("hermes", "config")], "no `hermes config set` per profile")
        self.assertIn(("batch", 3), unchanged, "the root board settings, in one exec")
        changed = self.configure_calls("0" * 64)
        ups = [c for c in changed if c[0] == "run" and c[1] != "podman"]
        self.assertEqual(len(ups), 1)
        self.assertEqual(ups[0][1:], (str(ROOT / "deploy/bin/deftfolk"), "up"))

    def test_every_profiles_conversations_pick_up_the_current_soul_and_skills(self):
        # D-166, live 2026-12-25: a three-day-old direct-message session kept the system prompt Hermes stored for it and
        # ignored a skill the upgrade had replaced; a fresh session followed it. Configure, run by every upgrade, asks
        # each profile's continuing sessions to rebuild their prompt, whether or not the rendered profiles changed.
        profiles = list(json.loads((ROOT / "crew/hermes/profiles.json").read_text())["profiles"])
        digest = self.c.rendered_digest(self.c.kube_objects(self.rendered()))
        for played in (digest, "0" * 64):
            with self.subTest(changed=played != digest):
                self.configure_calls(played)
                refresh = [b for b in self.batches if b and b[0][2:] == ["sessions", "refresh-prompts"]]
                self.assertEqual(len(refresh), 1, "one exec for every profile")
                self.assertEqual(refresh[0], [["-p", name, "sessions", "refresh-prompts"] for name in profiles])

    def test_jobs_are_reconciled_only_where_the_pack_has_jobs_or_hermes_has_a_store(self):
        pack = {"profiles": {"chief-of-staff": {"jobs": [{"name": "a"}]}, "pm": {}, "cto": {}, "fde": {}}}
        with mock.patch.object(self.c, "run", lambda *a, **k: "/opt/data/profiles/cto/cron/jobs.json\n"):
            self.assertEqual(self.c.job_profiles(pack), ["chief-of-staff", "cto"], "cto: a job the pack dropped is pruned")
        with mock.patch.object(self.c, "run", lambda *a, **k: ""):
            self.assertEqual(self.c.job_profiles(pack), list(pack["profiles"]), "no store found: list every profile")


class Pod(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "deploy/kube/deftfolk.yaml").read_text()
        filled = re.sub(r"\$\{([A-Z_]+)\}", "1", self.text)
        self.pod = next(d for d in yaml.safe_load_all(filled) if d["kind"] == "Pod")
        self.containers = {c["name"]: c for c in self.pod["spec"]["containers"]}
        self.volumes = {v["name"]: v for v in self.pod["spec"]["volumes"]}

    def test_every_profile_reads_its_settings_from_read_only_single_files(self):
        names = json.loads((ROOT / "crew/hermes/profiles.json").read_text())["profiles"]
        mounts = {m["mountPath"]: m for m in self.containers["hermes"]["volumeMounts"]}
        for name in names:
            with self.subTest(profile=name):
                for path, volume, key in ((f"/opt/data/profiles/{name}/config.yaml", "profile-config", f"{name}.config.yaml"),
                                          (f"/opt/data/profiles/{name}/.env", "profile-env", f"{name}.env")):
                    self.assertEqual(mounts[path], {"name": volume, "mountPath": path, "subPath": key, "readOnly": True})

    def test_the_volumes_come_from_the_configmap_and_the_secret_with_their_modes(self):
        self.assertEqual(self.volumes["profile-config"], {"name": "profile-config",
                                                          "configMap": {"name": "deftfolk-profiles", "defaultMode": 0o444}})
        self.assertEqual(self.volumes["profile-env"], {"name": "profile-env",
                                                       "secret": {"secretName": "deftfolk-profile-env", "defaultMode": 0o444}})

    def test_the_worker_sees_only_the_chief_of_staffs_env(self):
        env = [m for m in self.containers["worker"]["volumeMounts"] if m["name"] in ("profile-env", "profile-config")]
        self.assertEqual(env, [{"name": "profile-env", "mountPath": "/opt/data/profiles/chief-of-staff/.env",
                                "subPath": "chief-of-staff.env", "readOnly": True}])
        for name, container in self.containers.items():
            if name not in ("hermes", "worker"):
                self.assertFalse([m for m in container.get("volumeMounts", []) if m["name"].startswith("profile-")], name)

    def test_up_appends_the_rendered_objects_and_records_what_it_played(self):
        cli = (ROOT / "deploy/bin/deftfolk").read_text()
        up = cli.split("cmd_up() {")[1].split("\n}\n")[0]
        self.assertIn("deftfolk_configure.py\" render-kube", up)
        self.assertIn('{ render; cat "$objects"; } | podman kube play --replace -', up)
        self.assertIn("profiles.sha256", up)
        self.assertLess(up.index("render-kube"), up.index("podman pod stop"), "a refused pack changes nothing")
        self.assertLess(up.index("profile_layout"), up.index("podman kube play"))
        self.assertIn("umask 077", up, "the rendered file holds tokens")

    def test_the_migration_moves_old_env_files_out_of_reach_and_keeps_state(self):
        cli = (ROOT / "deploy/bin/deftfolk").read_text()
        layout = cli.split("PROFILE_LAYOUT='")[1].split("'\n")[0]
        self.assertIn("mv $f /data/pre-d160/$d.env", layout)
        self.assertIn("chown 0:0 /data/pre-d160; chmod 700 /data/pre-d160", layout, "outside profiles/, which the image re-owns")
        for kept in ("state.db", "memories", "sessions", "config.yaml", "board", "rm "):
            self.assertNotIn(kept, layout, "only .env moves; nothing is deleted")

    def test_restore_accepts_only_the_rendered_and_crew_files_as_skipped(self):
        cli = (ROOT / "deploy/bin/deftfolk").read_text()
        self.assertEqual(cli.count(r"profiles/[a-z-]+/(SOUL\.md|skills/|scripts/|config\.yaml|\.env)"), 2)


if __name__ == "__main__":
    unittest.main()
