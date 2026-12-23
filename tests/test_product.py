import copy
import tempfile
import unittest
from pathlib import Path
from office.product import compile_plan, read, read_plan
from office.deploy import render, template, validate
from office.fleet import verify_fleet
from office.preflight import verify

REFERENCE = Path(__file__).resolve().parents[1] / "examples/altoguarda/product.json"


def fixture(plan, offset=0):
    site = template(plan)
    site.update(url="https://chat.example.org", team_id="a"*26, owner_id="b"*26,
                provider="custom", model="example")
    for k in ("bots", "channels"):
        for item in site[k]:
            offset += 1
            site[k][item] = str(offset).zfill(26)
    return site


class Product(unittest.TestCase):
    def setUp(self):
        self.data = read(REFERENCE)
        self.plan = read_plan(REFERENCE)
        self.minimal = dict(apiVersion="deftfolk/v1", product="test",
                            objective="Isolation fixture", workflows=["discovery"])

    def test_incremental_activation(self):
        plan = compile_plan(self.minimal)
        self.assertEqual(set(plan["agents"]), {"test--product", "test--chief-of-staff"})
        self.assertEqual(plan["local_skills"], {})
        self.assertEqual(len(self.plan["agents"]), 5)
        self.assertEqual(len(template(self.plan)["channels"]) + len(self.plan["service_only"]), 9)
        self.assertEqual(len(self.plan["workflows"]), 5)

    def test_product_boundaries(self):
        other = compile_plan(self.minimal)
        with self.assertRaises(ValueError):
            validate(fixture(self.plan), other)
        with tempfile.TemporaryDirectory() as t:
            for i, plan in enumerate((self.plan, other)):
                root = Path(t) / plan["product"]
                site = fixture(plan, 100*i)
                render(site, root, plan)
                for home in root.iterdir():
                    soul = (home / "SOUL.md").read_text()
                    self.assertIn(plan["objective"], soul)
                    self.assertNotIn((other, self.plan)[i]["objective"], soul)
                    self.assertFalse((home / "skills/session-review/SKILL.md").exists())
                    self.assertNotIn(plan["service_only"][0], site["channels"])
            self.assertEqual(read_plan(REFERENCE), self.plan)

    def test_fleet_collision(self):
        other = compile_plan(self.minimal)
        pairs = [(self.plan, fixture(self.plan)), (other, fixture(other, 100))]
        self.assertEqual(verify_fleet(pairs), 2)
        for k in ("channels", "bots"):
            conflicting = copy.deepcopy(pairs)
            conflicting[1][1][k][next(iter(pairs[1][1][k]))] = next(iter(pairs[0][1][k].values()))
            with self.assertRaises(ValueError):
                verify_fleet(conflicting)
        with self.assertRaises(ValueError):
            verify_fleet(pairs + pairs)

    def test_reject_overrides(self):
        for change in ({"product": "../x"}, {"apiVersion": "deftfolk/v2"},
                       {"tools": ["terminal"]}, {"policy": {}}, {"token": "x"},
                       {"workflows": ["unknown"]}, {"workflows": []},
                       {"channels": {"alerts": ["analyst"]}},
                       {"channels": {"review": ["analyst"]}},
                       {"channels": {"sample": ["unknown"]}},
                       {"specialists": {"reviewer": {}}}, {"channels": {"desk": ["analyst"]}},
                       {"skills": {"evidence-check": {}}},
                       {"extensions": {"delivery": []}},
                       {"extensions": {"proposal": [["analyst", "experiment", "a"]]*2}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                compile_plan({**self.data, **change})

    def test_review_and_gate(self):
        delivery = self.plan["workflows"]["delivery"]
        self.assertEqual([step[0] for step in delivery[1:5]],
                         ["altoguarda--engineer", "altoguarda--reviewer",
                          "altoguarda--platform", "owner"])
        self.assertFalse(self.plan["policy"]["external_execution"])
        self.data["extensions"]["research-review"][0][1] = "implementation"
        with self.assertRaises(ValueError):
            compile_plan(self.data)

    def test_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product.json"
            path.write_text('{"product":"a","product":"b"}')
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                read_plan(path)

    def test_deny_public_channel(self):
        site = fixture(self.plan)
        name = "altoguarda--operations"
        me = dict(id=site["bots"][name], is_bot=True, username=name, delete_at=0)
        cid = site["channels"]["altoguarda--business"]
        channel = dict(id=cid, name="altoguarda--business", type="O", team_id=site["team_id"], delete_at=0)
        with self.assertRaisesRegex(ValueError, "channel type"):
            verify(site, name, {"users/me": me, "channels/"+cid: channel}.__getitem__, self.plan)

    def test_role_before_new_bot(self):
        data = {**self.minimal, "skills": self.data["skills"],
                "add_roles": {"product": {"session-analyst": ["session-review"]}}}
        plan = compile_plan(data)
        self.assertEqual(len(plan["agents"]), 2)
        self.assertIn("session-analyst", plan["agents"]["test--product"]["roles"])
        self.assertNotIn("implementation", plan["shared_skill_digests"])
        self.assertIn("requirements", plan["shared_skill_digests"])
        data["add_roles"]["product"]["session-analyst"] = ["implementation"]
        with self.assertRaises(ValueError):
            compile_plan(data)

    def test_external_roles_never_render(self):
        external = self.plan["product_providers"]
        self.assertEqual({k.split("--")[1] for k in external},
                         {"engineer", "analyst", "reviewer", "platform"})
        self.assertEqual(external["altoguarda--platform"]["skills"]["incident"],
                         "alt-infra/holmes-readonly")
        self.assertTrue(external.keys().isdisjoint(template(self.plan)["bots"]))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"release"
            render(fixture(self.plan), path, self.plan)
            self.assertEqual({p.name for p in path.iterdir()}, self.plan["agents"].keys())

    def test_fail_closed_for_unsafe_bindings(self):
        for assignee, skill, ref in [
            ("engineer", "implementation", None),
            ("engineer", "implementation", "https://example.org"),
            ("platform", "incident", None),
            ("owner", "decision", "external/approve"),
            ("reviewer", "diff-review", "alt-agi/approve"),
            ("analyst", "extra", "other/service"),
        ]:
            providers = copy.deepcopy(self.data["providers"])
            if ref is None:
                providers[assignee].pop(skill)
            else:
                providers.setdefault(assignee, {})[skill] = ref
            with self.subTest(assignee=assignee, skill=skill), self.assertRaises(ValueError):
                compile_plan({**self.data, "providers": providers})
        del self.data["providers"]["engineer"]
        with self.assertRaisesRegex(ValueError, "product-owned"):
            compile_plan(self.data)

    def test_handoff_is_a_proposal(self):
        from office.handoff import propose
        for workflow, step, expected in (("delivery", 2, "alt-agi/pi-reviewed-fix"),
                                         ("incident", 1, "alt-infra/holmes-readonly"),
                                         ("delivery", 4, "alt-infra/release-evidence")):
            request = propose(self.plan, workflow, step, "WORK-1")
            self.assertEqual(request["provider"], expected)
            self.assertIs(request["authorized"], False)
            self.assertNotIn("local_skills", request)
        for step in (0, -1, 1, 5, 10):
            with self.assertRaises(ValueError):
                propose(self.plan, "delivery", step, "WORK-1")

    def test_delegated_employees_require_providers(self):
        design = {**self.minimal, "extensions": {"design-only": [
            ["engineer", "api-contract", "Draft only"],
            ["owner", "decision", "Stop or accept the draft"]]}}
        with self.assertRaisesRegex(ValueError, "engineer requires a product-owned provider"):
            compile_plan(design)
        design["providers"] = {"engineer": {"api-contract": "repo/draft"}}
        plan = compile_plan(design)
        self.assertNotIn("test--engineer", plan["agents"])
        self.assertIn("test--engineer", plan["product_providers"])

    def test_split_review_is_rejected(self):
        data = {**self.minimal, "extensions": {
            "build": [["engineer", "implementation", "A revision"],
                      ["owner", "decision", "Accept or stop"]],
            "check": [["reviewer", "diff-review", "A verdict"],
                      ["owner", "decision", "Accept or stop"]]},
                "providers": {"engineer": {"implementation": "same-co/patch"},
                              "reviewer": {"diff-review": "same-co/verdict"}}}
        with self.assertRaisesRegex(ValueError, "independent review"):
            compile_plan(data)
        data["extensions"]["build"].insert(1, ["reviewer", "diff-review", "A verdict"])
        data["extensions"]["audit"] = [["reviewer", "evidence-check", "A note"],
                                       ["owner", "decision", "Accept or stop"]]
        data["providers"]["reviewer"] = {"diff-review": "other-co/verdict",
                                         "evidence-check": "same-co/note"}
        with self.assertRaisesRegex(ValueError, "distinct providers"):
            compile_plan(data)

    def test_restore_requires_prior_owner_decision(self):
        providers = {"platform": {"restore": "ops/drill"},
                     "reviewer": {"regression": "review/result"}}
        early = {**self.minimal, "providers": providers, "extensions": {"recover": [
            ["platform", "restore", "A drill"],
            ["reviewer", "regression", "A check"],
            ["owner", "decision", "Stop"]]}}
        with self.assertRaisesRegex(ValueError, "Owner decision required before restore"):
            compile_plan(early)
        later = {**self.minimal, "providers": providers, "extensions": {"recover": [
            ["owner", "decision", "Authorize one drill"],
            ["platform", "restore", "A drill"],
            ["reviewer", "regression", "A check"],
            ["owner", "decision", "Close or stop"]]}}
        plan = compile_plan(later)
        self.assertNotIn("test--platform", plan["agents"])

    def test_name_substring_is_rejected(self):
        data = copy.deepcopy(self.data)
        data["specialists"]["op"] = {"manager": "chief-of-staff", "mission": "Track open loops.",
                                     "roles": {"scribe": ["status-digest"]}}
        data["channels"] = {"notes": ["op"]}
        data["extensions"]["notes"] = [["op", "status-digest", "Open loops"],
                                       ["owner", "decision", "Accept or stop"]]
        with self.assertRaisesRegex(ValueError, "substring"):
            compile_plan(data)

    def test_secrets_digests_and_pin(self):
        leaked = {**self.minimal, "objective": "Rotate ghp_abcdefghijklmnopqrstuvwxyz123456"}
        with self.assertRaisesRegex(ValueError, "secret"):
            compile_plan(leaked)
        self.assertEqual(len(self.plan["local_skill_digests"]["session-review"]), 64)
        self.assertIsNone(self.plan["workspace"])
        self.assertEqual(compile_plan(self.data), compile_plan(copy.deepcopy(self.data)))

    def test_chat_home_rejects_executing_skill(self):
        plan = copy.deepcopy(self.plan)
        plan["agents"]["altoguarda--product"]["skills_by_role"]["product-manager"].append(
            "implementation")
        plan["shared_skill_requirements"]["implementation"] = {
            "version": "1.0.0", "mode": "isolated", "capability": "workspace.patch+tests.run"}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "executing skill"):
                render(fixture(plan), Path(directory) / "release", plan)
