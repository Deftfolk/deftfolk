import unittest
from office.assign import envelope, reduce
from office.evidence import digest
from office.product import read_plan

WORKSPACE = {"repository": "fixtures/app", "tracker": "issues/board",
             "telemetry": "metrics/read", "budget": 20, "forbidden": ["publish"]}
NOW = "2026-12-20T00:00:00Z"


def event(plan, workflow, step, **extra):
    _, skill, _ = plan["workflows"][workflow][step - 1]
    body = dict(product=plan["product"], work_id="ENG-42", workflow=workflow, step=step,
                revision="rev-1", sources=["issue-1"], summary=skill + " recorded",
                source="product-system", owner_decision=skill == "decision", cost=1,
                expires="2026-12-31T00:00:00Z")
    body.update(extra)
    body["digest"] = digest(body)
    return body


class Assignment(unittest.TestCase):
    def setUp(self):
        self.plan = read_plan("examples/altoguarda/product.json")

    def test_delivery_records_evidence_without_side_effects(self):
        state = None
        for step in range(1, 7):
            state = reduce(self.plan, state, event(self.plan, "delivery", step), WORKSPACE, NOW)
        self.assertEqual(state["status"], "complete")
        self.assertEqual(state["spent"], 6)
        self.assertEqual(state["side_effects"], "blocked")
        request = envelope(self.plan, "delivery", 2, WORKSPACE)
        self.assertEqual(request["harness"], "opencode")
        self.assertFalse(request["executed"])
        again = reduce(self.plan, state, event(self.plan, "delivery", 2), WORKSPACE, NOW)
        self.assertEqual(again["spent"], 6)

    def test_rejects_chat_stale_cross_product_and_replay(self):
        first = event(self.plan, "delivery", 1)
        state = reduce(self.plan, None, first, WORKSPACE, NOW)
        chat = event(self.plan, "delivery", 2, source="chat")
        with self.assertRaisesRegex(ValueError, "Chat"):
            reduce(self.plan, state, chat, WORKSPACE, NOW)
        stale = event(self.plan, "delivery", 2, expires="2020-01-01T00:00:00Z")
        with self.assertRaisesRegex(ValueError, "Stale"):
            reduce(self.plan, state, stale, WORKSPACE, NOW)
        other = event(self.plan, "delivery", 2, product="other")
        with self.assertRaisesRegex(ValueError, "Cross-product"):
            reduce(self.plan, state, other, WORKSPACE, NOW)
        changed = event(self.plan, "delivery", 1, summary="a different record")
        with self.assertRaisesRegex(ValueError, "invalidates"):
            reduce(self.plan, state, changed, WORKSPACE, NOW)
        with self.assertRaisesRegex(ValueError, "order"):
            reduce(self.plan, state, event(self.plan, "delivery", 3), WORKSPACE, NOW)

    def test_budget_and_forbidden_action(self):
        costly = event(self.plan, "delivery", 1, cost=21)
        with self.assertRaisesRegex(ValueError, "Budget"):
            reduce(self.plan, None, costly, WORKSPACE, NOW)
        bound = dict(WORKSPACE, forbidden=["spend"])
        with self.assertRaisesRegex(ValueError, "Forbidden"):
            envelope(self.plan, "commercial", 2, bound)
