"""Counterexamples from real reflection refusals and private inventory views."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.events import EventLog
from engine.rules import submit
from engine.seed import build, load
from engine.surface import block, judgment_record
from tests.test_bounded_adviser import seed
from stories.s2_borrow_note.scenario import DEFAULT_SEED


class PrivateSourceRepairTests(unittest.TestCase):
    def test_received_quotation_is_valid_and_keeps_full_delivered_provenance(self):
        w, log = load(DEFAULT_SEED), EventLog()
        quote = "我没核对过，别替我作保证。"
        self.assertTrue(submit(w, log, "yi", "speak", {"to": "jia", "text": quote}).ok)
        original = w.memory["jia"][-1][1]
        result = submit(w, log, "jia", "reflect", {"source": quote,
                        "statement": "我会自己核对，但不替他说没见过的事。"})
        self.assertTrue(result.ok, result.reason)
        record = judgment_record(w.memory["jia"][-1][1])
        self.assertIn(original, record["source"])
        self.assertIn("乙", record["source"])

    def test_partial_or_paraphrased_quotation_and_unheard_private_quote_are_rejected(self):
        w, log = load(DEFAULT_SEED), EventLog()
        quote = "我没核对过，别替我作保证。"
        submit(w, log, "yi", "speak", {"to": "jia", "text": quote})
        for actor, source in (("jia", "我没核对过"), ("jia", "我没核实过，别替我作保证。"),
                              ("bing", quote)):
            before = w.digest()
            receipt = submit(w, log, actor, "reflect", {"source": source, "statement": "我保留意见。"})
            self.assertFalse(receipt.ok)
            self.assertEqual(w.digest(), before)

    def test_private_entity_in_other_inventory_is_not_named(self):
        w = build(seed())
        w.parent["adviser"] = "other"
        self.assertNotIn("私人规则终端", block(w, "other")["glance"]["hands"])
        self.assertNotIn("内部咨询卡", " ".join(block(w, "other")["glance"]["here"]))

    def test_opening_a_door_is_perceived_inside_and_directly_outside_only(self):
        w = build({"places": [{"id": "outer", "name": "外厅"},
                              {"id": "inner", "name": "内室", "parent": "outer",
                               "state": {"door": "closed", "locked": True}},
                              {"id": "far", "name": "远间"}],
                   "people": [{"id": "a", "name": "甲", "parent": "inner"},
                              {"id": "b", "name": "乙", "parent": "inner"},
                              {"id": "c", "name": "丙", "parent": "outer"},
                              {"id": "d", "name": "丁", "parent": "far"}]})
        result = submit(w, EventLog(), "a", "open", {"target": "内室"})
        self.assertTrue(result.ok, result.reason)
        for actor in ("a", "b", "c"):
            heard = " ".join(t for _at, t in w.memory[actor])
            self.assertIn("门", heard)
            self.assertTrue("打开" in heard or "推开" in heard)
        self.assertEqual(w.memory["d"], [])


if __name__ == "__main__":
    unittest.main()
