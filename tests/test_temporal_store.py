"""D-165: Temporal on PostgreSQL in the pod, the cut-over from the SQLite dev server, and the backup of its databases.

Offline: the pod YAML and the CLI are read as files; `deftfolk up` and `backup` run with podman, psql and restic as fakes
on PATH, and the schema job's script runs against fake admin tools. Nothing touches the live stack. The throwaway-pod
run with the real images is reported in the decision record, not here.
"""
import dataclasses
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "deploy/bin/deftfolk"
POD = (ROOT / "deploy/kube/deftfolk.yaml").read_text()
SERVER = "docker.io/temporalio/server@sha256:2626fe0b9d50c6db7337f079442c9ac2ea2b141306d16ba4ed1645e73b8e2139"
ADMIN = "docker.io/temporalio/admin-tools@sha256:23566c9013ff7d89f9e6cb30c92361e2f34110ebb52d0236a56b75fe8bd4fc08"
DEV = "docker.io/temporalio/temporal@sha256:ab03d4a30532dab7c630599232e4c85b860e8bc874e0d3cb839855d7c373ac00"
sys.path.insert(0, str(ROOT / "deploy/bin"))
import deftfolk_temporal as dt  # noqa: E402


def container(name):
    return POD.split(f"    - name: {name}\n")[1].split("\n    - name: ")[0].split("\n  volumes:")[0]


def configmap_key(key):
    """A block scalar of the deftfolk-temporal ConfigMap, dedented."""
    block = POD.split("  name: deftfolk-temporal\ndata:\n")[1].split("\n---\n")[0]
    lines = block.split(f"  {key}: |\n")[1].splitlines()
    body = []
    for line in lines:
        if line and not line.startswith("    "):
            break
        body.append(line[4:])
    return "\n".join(body).strip() + "\n"


class Pod(unittest.TestCase):
    """The server, its schema job, the database and the secret wiring in the pod YAML."""

    def test_the_server_is_the_pinned_official_image_on_postgres(self):
        server = container("temporal")
        self.assertIn(f"image: {SERVER}", server)
        self.assertNotIn("start-dev", POD, "no dev server any more")
        self.assertNotIn(DEV, POD)
        self.assertIn("--config-file /etc/temporal/config/temporal.yaml --allow-no-auth start", server)
        self.assertIn("until nc -z 127.0.0.1 7299", server, "the server waits for the schema job's gate")
        self.assertIn("securityContext: {runAsUser: 1000, runAsGroup: 1000}", server)
        admin = container("temporal-admin")
        self.assertIn(f"image: {ADMIN}", admin)
        self.assertEqual(SERVER.split("server@")[0], ADMIN.split("admin-tools@")[0], "both official temporalio images")
        config = configmap_key("temporal.yaml")
        self.assertTrue(config.startswith("# enable-template\n"))
        self.assertEqual(re.findall(r"pluginName: (\S+)", config), ["postgres12", "postgres12"])
        self.assertEqual(re.findall(r"databaseName: (\S+)", config), ["temporal", "temporal_visibility"])
        self.assertEqual(set(re.findall(r"connectAddr: \"([^\"]+)\"", config)), {"127.0.0.1:5432"}, "the pod's postgres")
        self.assertEqual(set(re.findall(r"user: (\S+)", config)), {"temporal"}, "its own role, never mmuser")
        self.assertIn("numHistoryShards: 4", config)

    def test_every_temporal_port_stays_on_the_pods_loopback(self):
        config = configmap_key("temporal.yaml")
        services = re.findall(r"^\s+(frontend|matching|history|worker):\n\s+rpc: \{([^}]*)\}", config, re.M)
        self.assertEqual([s for s, _ in services], ["frontend", "matching", "history", "worker"])
        for name, rpc in services:
            self.assertIn("bindOnIP: 127.0.0.1", rpc, name)
        self.assertIn("grpcPort: 7233", dict(services)["frontend"], "the worker's and the UI's address is unchanged")
        self.assertIn("httpPort: 7243", dict(services)["frontend"])
        self.assertIn("broadcastAddress: 127.0.0.1", config)
        for name in ("temporal", "temporal-admin"):
            self.assertNotIn("hostPort", container(name), name)
        self.assertIn("nc -lk -s 127.0.0.1 -p 7299", configmap_key("temporal-schema.sh"), "the gate is loopback only")
        worker = container("worker")
        self.assertIn('{name: TEMPORAL_ADDRESS, value: "127.0.0.1:7233"}', worker, "worker connection settings unchanged")

    def test_the_password_is_a_secret_reference_never_a_value(self):
        self.assertIn("kind: Secret\nmetadata:\n  name: deftfolk-temporal-db\nstringData:\n  password: ${TEMPORAL_DB_PASSWORD}\n", POD)
        ref = "valueFrom: {secretKeyRef: {name: deftfolk-temporal-db, key: password}}"
        self.assertIn("- name: POSTGRES_PWD\n          " + ref, container("temporal"))
        self.assertIn("- name: SQL_PASSWORD\n          " + ref, container("temporal-admin"))
        config = configmap_key("temporal.yaml")
        self.assertEqual(re.findall(r"password: (.*)", config), ['{{ env "POSTGRES_PWD" | quote }}'] * 2)
        self.assertNotIn("TEMPORAL_DB_PASSWORD", "\n".join(container(c) for c in ("temporal", "temporal-admin", "worker")))
        self.assertNotIn("deftfolk-temporal-db", container("worker"), "the worker never sees the database password")
        self.assertNotIn("deftfolk-temporal-db", container("temporal-ui"))

    def test_the_sqlite_volume_is_kept_but_no_longer_mounted(self):
        self.assertNotIn("claimName: deftfolk-temporal-data", POD)
        self.assertNotIn("temporal-data", container("temporal"))
        cli = CLI.read_text()
        self.assertIn("deftfolk-temporal-data", cli.split("VOLUMES=")[1].split("\n")[0], "up keeps it for a rollback")
        self.assertNotRegex(cli, r"volume rm[^\n]*temporal")

    def test_the_office_view_still_reads_the_same_server(self):
        ui = container("temporal-ui")
        self.assertIn('{name: TEMPORAL_ADDRESS, value: "127.0.0.1:7233"}', ui)
        self.assertIn('{name: TEMPORAL_DISABLE_WRITE_ACTIONS, value: "true"}', ui)
        self.assertNotIn("SQL_PASSWORD", ui)

    def test_the_rendered_yaml_has_no_unfilled_or_literal_secret(self):
        placeholders = set(re.findall(r"\$\{([A-Z_]+)\}", POD))
        self.assertIn("TEMPORAL_DB_PASSWORD", placeholders)
        self.assertIn("TEMPORAL_CUTOVER_AT", placeholders)
        schema = configmap_key("temporal-schema.sh")
        self.assertNotIn("${", schema, "the CLI's render fills ${...}; the script uses $VAR only")


class Schema(unittest.TestCase):
    """The schema job is idempotent: versioning tables once, every versioned step, the gate, then the namespace."""
    script = configmap_key("temporal-schema.sh")

    def run_job(self, tmp, fail_first=0):
        bin_, log, state = tmp / "bin", tmp / "log", tmp / "state"
        bin_.mkdir(exist_ok=True)
        state.mkdir(exist_ok=True)
        fakes = {
            "temporal-sql-tool": f'''echo "sql $*" >> "{log}"
n=$(cat "{state}/fails" 2>/dev/null || echo {fail_first}); if [ "$n" -gt 0 ]; then echo $((n - 1)) > "{state}/fails"; echo "dial tcp: connection refused" >&2; exit 1; fi
echo 0 > "{state}/fails"''',
            "temporal": f'''echo "cli $*" >> "{log}"
case "$*" in *"cluster health"*) exit 0 ;; *"namespace describe"*) [ -f "{state}/ns" ] ;; *"namespace create"*) touch "{state}/ns" ;; esac''',
            "nc": f'echo "nc $*" >> "{log}"',
            "sleep": "exit 0",
        }
        for name, body in fakes.items():
            (bin_ / name).write_text("#!/bin/sh\n" + body + "\n")
            (bin_ / name).chmod(0o755)
        log.write_text("")
        r = subprocess.run(["sh", "-c", self.script], capture_output=True, text=True, timeout=30,
                           env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "SQL_PASSWORD": "pw"})
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("pw", r.stdout.replace("postgres", ""))
        return log.read_text().splitlines(), r.stdout

    def test_setup_then_every_versioned_step_then_the_gate_then_the_namespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls, out = self.run_job(Path(tmp), fail_first=2)
            sql = [c for c in calls if c.startswith("sql ")]
            v12 = "/etc/temporal/schema/postgresql/v12"
            self.assertEqual(sql, ["sql --db temporal setup-schema -v 0.0"] * 3 + [  # waits while PostgreSQL is not there
                f"sql --db temporal update-schema -d {v12}/temporal/versioned",
                "sql --db temporal_visibility setup-schema -v 0.0",
                f"sql --db temporal_visibility update-schema -d {v12}/visibility/versioned"])
            self.assertIn("waiting for PostgreSQL", out)
            gate = calls.index("nc -lk -s 127.0.0.1 -p 7299 -e true")
            self.assertGreater(gate, calls.index(f"sql --db temporal_visibility update-schema -d {v12}/visibility/versioned"))
            self.assertLess(gate, calls.index("cli operator namespace create -n default --retention 720h"))
            # a second start (every pod start runs it) changes nothing it already has
            again, _ = self.run_job(Path(tmp))
            self.assertNotIn("cli operator namespace create -n default --retention 720h", again)
            self.assertIn("cli operator namespace describe -n default", again)

    def test_it_never_drops_or_overwrites(self):
        self.assertNotRegex(self.script, r"--overwrite|\b-o\b|drop-database|DROP ")
        self.assertIn("setup-schema -v 0.0", self.script)
        self.assertIn('update-schema -d "$schema/temporal/versioned"', self.script)

    def test_the_role_and_databases_sql_is_idempotent_and_least_privilege(self):
        text = dt.sql("ab12")
        self.assertIn("WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'temporal')\\gexec", text)
        for db in ("temporal", "temporal_visibility"):
            self.assertIn(f"WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '{db}')\\gexec", text)
        self.assertIn("NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION", text)
        self.assertIn("REVOKE CONNECT ON DATABASE mattermost FROM PUBLIC;", text)
        self.assertNotRegex(text, r"(?m)^CREATE |DROP |GRANT ALL|SUPERUSER(?! )|\bmmuser\b")
        for bad in ("", "x'; DROP ROLE mmuser; --", "ABC", "a b"):
            with self.subTest(password=bad), self.assertRaises(SystemExit):
                dt.sql(bad)

    def test_the_listing_reader_names_running_drafts(self):
        with tempfile.TemporaryDirectory() as tmp:
            listing = Path(tmp) / "l.json"
            rows = [{"execution": {"workflowId": "office"}, "type": {"name": "OfficeWorkflow"}},
                    {"execution": {"workflowId": "draft-c9"}, "type": {"name": "DraftWorkflow"}}]
            listing.write_text(json.dumps(rows, indent=1))
            self.assertEqual([dt.wid(r) for r in dt.rows(str(listing)) if dt.kind(r) == "DraftWorkflow"], ["draft-c9"])
            listing.write_text("\n".join(json.dumps(r) for r in rows))  # one object per line (older CLIs)
            self.assertEqual(len(dt.rows(str(listing))), 2)
            listing.write_text("")
            self.assertEqual(dt.rows(str(listing)), [])


FAKE_PODMAN = r'''#!/usr/bin/env bash
echo "podman $*" >> "$LOG"
case "$*" in
  "container inspect -f {{.ImageName}} deftfolk-temporal") [ -n "$STORE_IMAGE" ] && echo "$STORE_IMAGE"; exit 0 ;;
  *"exec deftfolk-temporal temporal workflow list"*) [ -z "$LIST_FAILS" ] || exit 1; cat "$LIST" ; exit 0 ;;
  *"exec -i deftfolk-postgres psql"*) cat >> "$LOG.sql"; exit 0 ;;
  *"exec deftfolk-postgres pg_dump"*) echo "CREATE TABLE t (id int); -- $*"; exit 0 ;;
  *"exec deftfolk-temporal-admin temporal operator namespace describe"*) exit 0 ;;
  "kube play --replace -") cat > "$LOG.pod"; exit 0 ;;
  "pod ps"*) echo Running ;;
  "container exists"*) exit 1 ;;
esac
exit 0
'''
FAKE_PY = r'''#!/usr/bin/env bash
case "$1" in *deftfolk_configure.py) exit 0 ;; esac
exec "$REAL_PY" "$@"
'''


class CutOver(unittest.TestCase):
    """`deftfolk up` moves an install off the dev server once: worker first, running workflows recorded, drafts drained."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home, fakes = root / "home", root / "bin"
        for d in (self.home / "secrets/hermes-apps", self.home / "secrets/apps", fakes):
            d.mkdir(parents=True)
        (self.home / "config.env").write_text(f"HERMES_IMAGE=localhost/hermes:test\nRESTIC_REPOSITORY={root}/restic\n")
        (self.home / "secrets/mattermost.env").write_text("MM_DB_PASSWORD=x\n")
        (self.home / "secrets/hermes-apps/chief-of-staff.pem").write_text("key\n")
        (self.home / "secrets/apps/chief-of-staff.json").write_text("{}\n")
        (self.home / "secrets/restic.pass").write_text("p\n")
        for name, body in (("podman", FAKE_PODMAN), ("python3", FAKE_PY)):
            (fakes / name).write_text(body)
            (fakes / name).chmod(0o755)
        self.log, self.list = root / "log", root / "list.json"
        self.env = {**os.environ, "PATH": f"{fakes}:{os.environ['PATH']}", "DEFTFOLK_DIR": str(self.home), "LOG": str(self.log),
                    "LIST": str(self.list), "REAL_PY": sys.executable, "DEFTFOLK_CREW_REF": "worktree", "STORE_IMAGE": ""}
        for k in ("DEFTFOLK_DELEGATED", "CREW_DIR", "DEFTFOLK_TEMPORAL_CUTOVER", "TEMPORAL_DB_PASSWORD"):
            self.env.pop(k, None)

    def up(self, store, running=(), **env):
        self.list.write_text(json.dumps([{"execution": {"workflowId": w}, "type": {"name": t}} for w, t in running]))
        self.log.write_text("")
        for f in (Path(f"{self.log}.pod"), Path(f"{self.log}.sql")):
            f.unlink(missing_ok=True)
        image = {"sqlite": DEV, "postgres": SERVER, "none": ""}[store]
        return subprocess.run([str(CLI), "up"], capture_output=True, text=True, timeout=120,
                              env={**self.env, "STORE_IMAGE": image, **env})

    def calls(self):
        return self.log.read_text().splitlines()

    def index(self, calls, needle):
        return next(i for i, c in enumerate(calls) if needle in c)

    def test_the_move_stops_the_worker_records_the_running_workflows_and_marks_the_time(self):
        r = self.up("sqlite", [("office", "OfficeWorkflow"), ("delivery-o.r-7", "DeliveryWorkflow")])
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls()
        self.assertLess(self.index(calls, "stop deftfolk-worker"), self.index(calls, "temporal workflow list"))
        self.assertLess(self.index(calls, "temporal workflow list"), self.index(calls, "pod stop deftfolk"))
        self.assertLess(self.index(calls, "kube play"), self.index(calls, "exec -i deftfolk-postgres psql"))
        at = (self.home / "temporal-cutover/at").read_text().strip()
        self.assertRegex(at, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        recorded = json.loads((self.home / f"temporal-cutover/{at}-running.json").read_text())
        self.assertEqual(len(recorded), 2)
        self.assertIn("2 running workflows (DeliveryWorkflow x1, OfficeWorkflow x1)", r.stdout)
        self.assertEqual(oct((self.home / "temporal-cutover").stat().st_mode & 0o777), "0o700")
        pod = Path(f"{self.log}.pod").read_text()
        self.assertIn(f'{{name: DEFTFOLK_TEMPORAL_CUTOVER, value: "{at}"}}', pod, "the worker's posts look back past the move")
        self.assertNotIn("volume rm", self.log.read_text())
        # the generated password reaches psql on stdin and the Secret, never an argument, the log or the output
        password = (self.home / "secrets/temporal-db.env").read_text().split("=", 1)[1].strip()
        self.assertEqual(oct((self.home / "secrets/temporal-db.env").stat().st_mode & 0o777), "0o600")
        self.assertIn(f"PASSWORD '{password}'", Path(f"{self.log}.sql").read_text())
        self.assertIn(f"password: {password}\n", pod)
        for text in (self.log.read_text(), r.stdout, r.stderr):
            self.assertNotIn(password, text)

    def test_a_running_draft_holds_the_move_and_changes_nothing(self):
        r = self.up("sqlite", [("office", "OfficeWorkflow"), ("draft-c42", "DraftWorkflow")])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("a draft is being proposed (draft-c42)", r.stderr)
        calls = self.calls()
        self.assertLess(self.index(calls, "stop deftfolk-worker"), self.index(calls, "start deftfolk-worker"), "the worker is back")
        self.assertFalse(any("kube play" in c or "pod stop" in c for c in calls), "nothing else changed")
        self.assertFalse((self.home / "temporal-cutover/at").exists())

    def test_force_moves_anyway_and_an_unreadable_dev_server_refuses_without_it(self):
        r = self.up("sqlite", [("draft-c42", "DraftWorkflow")], DEFTFOLK_TEMPORAL_CUTOVER="force")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.home / "temporal-cutover/at").exists())
        (self.home / "temporal-cutover/at").unlink()
        r = self.up("sqlite", LIST_FAILS="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cannot list the dev server's running workflows", r.stderr)
        self.assertFalse(any("kube play" in c for c in self.calls()))

    def test_once_on_postgres_up_never_touches_the_cut_over_again(self):
        self.assertEqual(self.up("sqlite").returncode, 0)
        at = (self.home / "temporal-cutover/at").read_text()
        for store in ("postgres", "none"):  # an upgrade later on, and a first install
            r = self.up(store)
            self.assertEqual(r.returncode, 0, r.stderr)
            calls = self.calls()
            self.assertFalse(any("temporal workflow list" in c for c in calls), store)
            self.assertLess(self.index(calls, "kube play"), self.index(calls, "exec -i deftfolk-postgres psql"), store)
            self.assertEqual((self.home / "temporal-cutover/at").read_text(), at)

    def test_a_first_install_has_no_cut_over_time(self):
        r = self.up("none")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('{name: DEFTFOLK_TEMPORAL_CUTOVER, value: ""}', Path(f"{self.log}.pod").read_text())
        self.assertFalse((self.home / "temporal-cutover").exists())

    def test_backup_dumps_both_databases_without_pausing(self):
        r = subprocess.run([str(CLI), "backup"], capture_output=True, text=True, timeout=120,
                           env={**self.env, "STORE_IMAGE": SERVER})
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls()
        for db in ("temporal", "temporal_visibility"):
            self.assertTrue(any(f"exec deftfolk-postgres pg_dump -U mmuser -d {db} --clean --if-exists" == c[len("podman "):]
                                for c in calls), db)
        self.assertFalse(any(" pause " in f" {c} " for c in calls), "pg_dump is consistent on its own")
        self.assertLess(self.index(calls, "pg_dump -U mmuser -d temporal_visibility"), self.index(calls, "backup --quiet --tag deftfolk"))


class Restore(unittest.TestCase):
    cli = CLI.read_text()
    restore = cli.split("cmd_restore()")[1].split("\ncmd_expose()")[0]

    def test_restore_puts_each_store_back_only_into_itself(self):
        pg = self.restore.index('if [ "$store" = postgres ]')
        self.assertLess(pg, self.restore.index('podman stop "$POD-worker" "$POD-temporal"'))
        block = self.restore[pg:self.restore.index('elif [ "$store" = sqlite ]')]
        self.assertLess(block.index('podman stop "$POD-worker" "$POD-temporal"'), block.index("psql"))
        self.assertIn("--single-transaction", block)
        self.assertIn("for db in temporal temporal_visibility", block)
        self.assertLess(block.index("psql"), block.index('podman start "$POD-temporal"'))
        self.assertIn("the office rebuilds the workflows from GitHub and the board", self.restore)
        self.assertLess(self.restore.index("temporal-postgres/temporal.sql"), self.restore.index("board_layout"))


class PostsAfterTheMove(unittest.TestCase):
    """The office and deliveries start afresh on PostgreSQL; a post the owner already has is not repeated."""

    def setUp(self):
        try:
            from temporalio.testing import ActivityEnvironment
            sys.path[:0] = [str(ROOT / p) for p in ("crew/process", "crew/scripts/chief-of-staff", "crew/scripts/common")]
            import activities as acts
            import test_process
        except ImportError as e:
            if os.environ.get("DEFTFOLK_REQUIRE_TEMPORAL") == "1":
                self.fail(f"DEFTFOLK_REQUIRE_TEMPORAL=1, but temporalio is not installed ({e})")
            self.skipTest(f"temporalio is not installed ({e})")
        self.acts, self.env_cls, self.fake = acts, ActivityEnvironment, test_process.FakeMattermost

    def post_once(self, server, cutover, scheduled, wid="delivery-o.r-7"):
        acts = self.acts
        chat = acts.Mattermost("http://mm.test", "token", {"decisions": "D", "activity": "C"})
        a = acts.Activities(None, None, chat, lambda: False, "owner", cutover=cutover)
        env = self.env_cls()
        env.info = dataclasses.replace(env.info, workflow_id=wid, scheduled_time=scheduled,
                                       current_attempt_scheduled_time=scheduled)
        with mock.patch.object(acts.urllib.request, "urlopen", server):
            env.run(a.tell_crew, "Office: retrying every poll", "failing: specs")

    def test_a_post_from_before_the_move_is_found_and_not_repeated(self):
        cut = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
        server = self.fake()
        server.now = lambda: (cut - timedelta(days=2)).timestamp()
        self.post_once(server, None, cut - timedelta(days=2))  # told on the dev server two days before the move
        self.assertEqual(len(server.posts), 1)
        server.now = lambda: (cut + timedelta(hours=1)).timestamp()
        self.post_once(server, cut, cut + timedelta(hours=1))  # the fresh office tells it again after the move
        self.assertEqual(len(server.posts), 1, "found by its key: the same workflow id, channel, key and text")
        self.post_once(server, cut, cut + timedelta(hours=1), wid="office")  # another workflow's post is its own
        self.assertEqual(len(server.posts), 2)

    def test_without_the_move_or_after_its_window_the_window_is_the_activitys_own(self):
        cut = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
        server = self.fake()
        server.now = lambda: (cut - timedelta(days=2)).timestamp()
        self.post_once(server, None, cut - timedelta(days=2))
        server.now = lambda: (cut + timedelta(hours=1)).timestamp()
        self.post_once(server, None, cut + timedelta(hours=1))  # no cut-over recorded: as before D-165
        self.assertEqual(len(server.posts), 2)
        later = cut + self.acts.CUTOVER_WINDOW + timedelta(hours=1)
        server.now = lambda: later.timestamp()
        self.post_once(server, cut, later)  # long after the move: a deliberate repeat is posted
        self.assertEqual(len(server.posts), 3)

    def test_the_cut_over_time_is_read_strictly(self):
        self.assertEqual(self.acts.cutover_time("2026-12-26T12:00:00Z"), datetime(2026, 12, 26, 12, tzinfo=timezone.utc))
        for bad in ("", None, "yesterday", "  "):
            self.assertIsNone(self.acts.cutover_time(bad))
        worker = (ROOT / "crew/process/worker.py").read_text()
        self.assertIn('cutover=acts.cutover_time(os.environ.get("DEFTFOLK_TEMPORAL_CUTOVER"))', worker)
        self.assertIn("await connect(", worker, "the worker waits for the server and the namespace")


class Docs(unittest.TestCase):
    def test_the_move_and_its_losses_are_written_down(self):
        doc = (ROOT / "docs/temporal.md").read_text()
        for needle in ("What the move loses", "timer", "reminder", "Rollback", "future work", "pg_dump",
                       "DEFTFOLK_TEMPORAL_CUTOVER=force", "temporal-sql-tool"):
            self.assertIn(needle, doc)
        self.assertIn("(temporal.md)", (ROOT / "docs/architecture.md").read_text())
        model = (ROOT / "docs/threat-model.md").read_text()
        self.assertIn("temporal-db.env", model)


if __name__ == "__main__":
    unittest.main()
