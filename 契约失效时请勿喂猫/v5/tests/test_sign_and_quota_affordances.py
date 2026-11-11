"""Actionable signature refusals and private, current consultation budgets."""
import unittest

from test_bounded_adviser import seed
from engine.events import EventLog, replay
from engine.render import describe
from engine.resolve import visible
from engine.rules import submit
from engine.seed import build
from engine.surface import block, render_block


class SignAndQuotaAffordanceTests(unittest.TestCase):
    def test_signature_refusal_preserves_world_and_points_to_executable_write(self):
        initial = seed()
        initial["objects"] += [
            {"id": "paper", "name": "便笺", "parent": "room",
             "state": {"accepts": ["ink"]}},
            {"id": "pen", "name": "签字笔", "parent": "owner",
             "state": {"implement": "ink"}},
        ]
        initial["people"][0]["knows"] += ["paper", "pen"]
        world, log = build(initial), EventLog()
        before = world.digest()
        receipt = submit(world, log, "owner", "sign", {"target": "便笺", "text": "值班人"})
        self.assertFalse(receipt.ok)
        self.assertEqual(world.digest(), before)
        self.assertIn("write", receipt.reason)
        self.assertIn("text", receipt.reason)
        self.assertIn("不构成登记", receipt.reason)
        written = submit(world, log, "owner", "write",
                         {"target": "便笺", "text": "值班人", "with": "签字笔"})
        self.assertTrue(written.ok, written.reason)
        self.assertEqual(world.get("paper", "marks")[0]["text"], "值班人")
        self.assertFalse(world.get("paper", "records"))
        self.assertEqual(replay(lambda: build(initial), log.events).digest(), world.digest())

    def test_nonwritable_object_does_not_promise_write_will_work(self):
        world, log = build(seed()), EventLog()
        before = world.digest()
        receipt = submit(world, log, "owner", "sign", {"target": "受理章程", "text": "值班人"})
        self.assertFalse(receipt.ok)
        self.assertNotIn("write", receipt.reason)
        self.assertEqual(world.digest(), before)

    def test_owner_sees_one_then_zero_and_refused_consult_does_not_change_world(self):
        initial = seed()
        initial["objects"][0]["state"]["consult_quota"] = 1
        world, log = build(initial), EventLog()
        self.assertIn("剩余咨询额度：1次", describe(world, "adviser", "owner"))
        self.assertIn("剩余咨询额度：1次", render_block(block(world, "owner")))
        receipt = submit(world, log, "owner", "consult",
                         {"target": "私人规则终端", "question": "窗口何时受理？"})
        self.assertTrue(receipt.ok, receipt.reason)
        self.assertIn("剩余咨询额度：0次", describe(world, "adviser", "owner", detail=True))
        self.assertIn("剩余咨询额度：0次", render_block(block(world, "owner")))
        before = world.digest()
        refused = submit(world, log, "owner", "consult",
                         {"target": "私人规则终端", "question": "窗口何时受理？"})
        self.assertFalse(refused.ok)
        self.assertEqual(world.digest(), before)
        self.assertEqual(replay(lambda: build(initial), log.events).digest(), world.digest())

    def test_other_cannot_see_quota_or_answers_even_when_holding_private_adviser(self):
        world, log = build(seed()), EventLog()
        world.parent["adviser"] = "other"
        for detail in (False, True):
            text = describe(world, "adviser", "other", detail=detail)
            self.assertNotIn("剩余", text)
            self.assertNotIn("私人规则终端", text)
            self.assertNotIn("窗口每天九点", text)
        self.assertNotIn("adviser", visible(world, "other"))
        view = render_block(block(world, "other"))
        self.assertNotIn("剩余咨询额度", view)
        self.assertNotIn("私人规则终端", view)
        before = world.digest()
        receipt = submit(world, log, "other", "consult",
                         {"target": "私人规则终端", "question": "窗口何时受理？"})
        self.assertFalse(receipt.ok)
        self.assertEqual(world.digest(), before)


if __name__ == "__main__":
    unittest.main()
