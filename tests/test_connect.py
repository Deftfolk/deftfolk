"""Unit tests for repository connection (S2): AT-03 refusal, NT-14 installation conformance, drift detection.

GitHub is replaced by recorded responses, so these run offline in `make check`.
"""
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("deftfolk_connect", ROOT / "deploy/bin/deftfolk_connect.py")
connect = importlib.util.module_from_spec(spec)
spec.loader.exec_module(connect)

PACK = {k: v for k, v in json.loads((ROOT / "crew/apps.json").read_text()).items() if not k.startswith("_")}
SLUG = "Org/app"


def repo(private=False, admin=True):
    return {"private": private, "archived": False, "default_branch": "main", "permissions": {"admin": admin},
            "owner": {"login": "Org", "type": "Organization"}}


class Fixture:
    """Builds a fake GitHub for preflight()."""

    def __init__(self, private=False, plan="free", installs=None):
        self.private, self.plan = private, plan
        self.installs = installs or {a: ({"repository_selection": "selected", "permissions": dict(p)}, [SLUG])
                                     for a, p in PACK.items()}
        self.calls = []

    def gh_api(self, path, method="GET", body=None, check=True):
        self.calls.append((method, path))
        assert method == "GET", f"preflight must not change anything: {method} {path}"
        if path == f"repos/{SLUG}":
            return repo(self.private)
        if path == "orgs/Org":
            return {"plan": {"name": self.plan}}
        if path.endswith("/actions/permissions"):
            return {"enabled": True}
        if "/contents/AGENTS.md" in path:
            return {"content": ""}
        if path == f"repos/{SLUG}/commits/main":
            return {"sha": "abc"}
        if "/check-runs" in path:
            return {"check_runs": [{"conclusion": "success"}]}
        raise AssertionError(path)

    def run(self, secrets_dir):
        rep = connect.Report()
        with mock.patch.object(connect, "gh_api", self.gh_api), \
             mock.patch.object(connect, "installation_view", lambda app: self.installs[app]), \
             mock.patch.object(connect, "SECRETS", secrets_dir):
            connect.preflight(SLUG, rep, [SLUG])
        return rep


class ConnectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.secrets = Path(self.tmp.name)
        (self.secrets / "apps").mkdir()
        for app in PACK:
            (self.secrets / "apps" / f"{app}.json").write_text("{}")
        (self.secrets / "endpoint.env").write_text("DEFTFOLK_MODEL_API_KEY=x\n")

    def tearDown(self):
        self.tmp.cleanup()

    def failures(self, fx):
        return [(what, detail) for ok, what, detail in fx.run(self.secrets).items if ok is False]

    def test_ready_repository_passes_without_writes(self):
        fx = Fixture()
        self.assertEqual(self.failures(fx), [])
        self.assertTrue(all(m == "GET" for m, _ in fx.calls))

    def test_private_repository_on_free_is_refused(self):  # AT-03
        fails = self.failures(Fixture(private=True, plan="free"))
        self.assertTrue(any("D-75" in w and "private" in d for w, d in fails), fails)

    def test_private_repository_on_paid_plan_is_allowed(self):
        self.assertEqual(self.failures(Fixture(private=True, plan="team")), [])

    def test_app_installed_beyond_connected_repositories_is_reported(self):  # NT-14
        fx = Fixture()
        fx.installs["reviewer"] = (fx.installs["reviewer"][0], [SLUG, "Org/other"])
        self.assertTrue(any("reviewer" in w and "Org/other" in d for w, d in self.failures(fx)))

    def test_unused_app_with_excess_access_still_fails(self):  # NT-14 applies to every App
        fx = Fixture()
        fx.installs["release-growth"] = ({"repository_selection": "selected",
                                          "permissions": {**PACK["release-growth"], "administration": "read"}}, [SLUG])
        self.assertTrue(any("release-growth" in w for w, _ in self.failures(fx)))

    def test_all_repositories_is_a_warning_not_a_failure(self):  # D-132 amends NT-14's selected-repositories rule
        fx = Fixture()
        fx.installs = {a: ({"repository_selection": "all", "permissions": dict(p)}, [SLUG, "Org/other"]) for a, p in PACK.items()}
        rep = fx.run(self.secrets)
        self.assertEqual([i for i in rep.items if i[0] is False], [])
        self.assertTrue(any(ok is None and "all repositories" in w for ok, w, _ in rep.items))
        fx.installs["pm"] = ({"repository_selection": "all", "permissions": {**PACK["pm"], "contents": "write"}}, [SLUG])
        self.assertTrue(any(w == "App pm" for w, _ in self.failures(fx)), "permissions are still checked")

    def test_over_permission_and_administration_fail(self):
        fx = Fixture()
        perms = {**PACK["pm"], "contents": "write", "administration": "write"}
        fx.installs["pm"] = ({"repository_selection": "selected", "permissions": perms}, [SLUG])
        detail = next(d for w, d in self.failures(fx) if w == "App pm")
        self.assertIn("contents:write", detail)
        self.assertIn("administration", detail)

    def test_required_app_missing_from_repository_fails(self):
        fx = Fixture()
        fx.installs["engineer"] = (fx.installs["engineer"][0], [])
        self.assertTrue(any(w == "App engineer" and "not installed" in d for w, d in self.failures(fx)))

    def test_missing_permission_on_unused_app_is_only_a_note(self):
        fx = Fixture()
        perms = {k: v for k, v in PACK["release-growth"].items() if k != "checks"}
        fx.installs["release-growth"] = ({"repository_selection": "selected", "permissions": perms}, [SLUG])
        used = [a for a in connect.required_apps() if a != "release-growth"]
        with mock.patch.object(connect, "required_apps", lambda fork=False: used):
            self.assertEqual(self.failures(fx), [])

    def test_missing_permission_on_required_app_fails(self):  # S5: release-growth is required once its workflow ships
        fx = Fixture()
        perms = {k: v for k, v in PACK["release-growth"].items() if k != "checks"}
        fx.installs["release-growth"] = ({"repository_selection": "selected", "permissions": perms}, [SLUG])
        self.assertIn(("App release-growth", "missing permissions: checks:read"), self.failures(fx))

    def test_compiled_permission_gaps(self):  # D-107: a short App fails at run time, so connect refuses first
        step = ("      - name: Generate GitHub App token\n        uses: actions/create-github-app-token@abc # v3\n"
                "        with:\n          client-id: ${{ vars.RELEASE_GROWTH_APP_CLIENT_ID }}\n"
                "          permission-contents: write\n          permission-pull-requests: write\n"
                "          permission-issues: read\n      - name: Next\n        run: true\n")
        lock = step + step.replace("permission-issues: read", "permission-issues: write")
        self.assertEqual(connect.requested_app_permissions(lock),
                         {"RELEASE_GROWTH": {"contents": "write", "pull_requests": "write", "issues": "write"}})
        self.assertEqual(connect.app_permission_gaps({".github/workflows/r.lock.yml": lock}), [])
        greedy = lock.replace("permission-contents: write", "permission-administration: write")
        self.assertEqual(connect.app_permission_gaps({".github/workflows/r.lock.yml": greedy}),
                         ["release-growth in r.lock.yml needs administration:write"])
        unknown = lock.replace("RELEASE_GROWTH_APP", "STRANGER_APP")
        self.assertIn("STRANGER in r.lock.yml needs an entry in crew/apps.json",
                      connect.app_permission_gaps({".github/workflows/r.lock.yml": unknown}))

    def test_lock_refresh(self):
        def lock(stop, h="h"):
            meta = {"frontmatter_hash": h, "body_hash": "b", "compiler_version": "v1", "stop_time": stop.strftime("%Y-%m-%d %H:%M:%S")}
            return "# gh-aw-metadata: " + json.dumps(meta) + "\n"
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        self.assertTrue(connect.lock_is_current(lock(now + timedelta(days=25)), lock(now + timedelta(days=30))))
        self.assertFalse(connect.lock_is_current(lock(now + timedelta(days=3)), lock(now + timedelta(days=30))))
        self.assertFalse(connect.lock_is_current(lock(now + timedelta(days=25), "old"), lock(now + timedelta(days=30))))
        self.assertFalse(connect.lock_is_current(None, lock(now)))

    def test_protection_drift(self):
        good = {"required_status_checks": {"contexts": ["test"], "checks": [{"context": "test", "app_id": 15368}]},
                "required_pull_request_reviews": {"require_code_owner_reviews": True, "require_last_push_approval": True,
                                                  "dismiss_stale_reviews": True, "required_approving_review_count": 1},
                "restrictions": {"users": [{"login": "me"}], "apps": [], "teams": []},
                "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False}}
        self.assertTrue(connect.protection_matches(good, "me"))
        for broken in ({**good, "restrictions": {"users": [{"login": "me"}], "apps": [{"slug": "x"}], "teams": []}},
                       {**good, "allow_force_pushes": {"enabled": True}},
                       {**good, "required_status_checks": {"contexts": []}},
                       {**good, "required_status_checks": {"contexts": ["test"], "checks": [{"context": "test", "app_id": None}]}},
                       {**good, "required_pull_request_reviews": {**good["required_pull_request_reviews"], "require_last_push_approval": False}}):
            self.assertFalse(connect.protection_matches(broken, "me"))
        self.assertFalse(connect.protection_matches(None, "me"))

    def test_protection_body_never_lets_apps_push(self):
        body = connect.protection_body("me")
        self.assertEqual(body["restrictions"], {"users": ["me"], "teams": [], "apps": []})
        self.assertTrue(body["required_pull_request_reviews"]["require_last_push_approval"])

    def test_remember_adds_once(self):
        cfg = Path(self.tmp.name) / "config.env"
        cfg.write_text("A=1\nCONNECTED_REPOS=\n")
        with mock.patch.object(connect, "CONFIG", cfg):
            connect.remember("Org/a")
            connect.remember("Org/b")
            connect.remember("Org/a")
        self.assertIn('CONNECTED_REPOS="Org/a Org/b"', cfg.read_text())


if __name__ == "__main__":
    unittest.main()


class EndpointLeak(unittest.TestCase):  # owner rule: no model endpoint in a public repository
    def test_compiled_files_with_endpoint_are_detected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "config").mkdir()
            (Path(d) / "config/models.json").write_text(json.dumps(
                {"model_host": "models.private-gateway.test", "builder_model": "vendor/team/models/m1"}))
            with mock.patch.object(connect, "DIR", Path(d)):
                files = {".github/workflows/a.lock.yml": "allowDomains: models.private-gateway.test",
                         ".github/CODEOWNERS": "vendor/team/models/m1", "docs/x.md": "models.private-gateway.test",
                         "c.txt": "nothing here"}
                self.assertEqual(connect.endpoint_leaks(files), [".github/CODEOWNERS", "docs/x.md"],
                                 "only generated workflow files may carry the endpoint (D-113)")


class ApplyUsesEachChangesOwnValue(unittest.TestCase):  # regression: apply used a stale value for variables
    def test_variable_value_comes_from_its_change(self):
        calls = []
        with mock.patch.object(connect, "run", lambda args, **kw: calls.append(args) or mock.Mock(stdout="")), \
                mock.patch.object(connect, "gh_api", lambda *a, **k: {}), mock.patch.object(connect, "env_file", lambda p: {}), \
                mock.patch.object(connect, "remember", lambda s: None):
            connect.apply("o/r", {"default_branch": "main"}, "owner",
                          [("label", "x", {"color": "fff", "description": "d"}), ("variable", "DEFTFOLK_OWNER", "owner")])
        self.assertIn(["gh", "variable", "set", "DEFTFOLK_OWNER", "-R", "o/r", "--body", "owner"], calls)
