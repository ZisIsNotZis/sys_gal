"""Copies consume one deliberately chosen loose sheet and name the actual copy."""
import copy
import re
import unittest

import library
from engine.agent import Decision, MockProvider, agent_turn
from engine.events import EventLog, replay
from engine.prompt import tool_specs
from engine.resolve import in_sight, resolve
from engine.rules import REGISTRY, submit
from engine.seed import build


def seed(extra=()):
    return {"story": "copy-paper-probe", "date": "2026-06-01", "start_clock": 600,
            "places": [{"id": "room", "name": "屋子"}],
            "people": [{"id": "a", "name": "甲", "parent": "room", "knows": ["b", "room"]},
                       {"id": "b", "name": "乙", "parent": "room", "knows": ["a", "room"]}],
            "objects": [
                {"id": "source", "name": "原文纸", "parent": "room", "state": {
                    "marks": [{"text": "正文应当读后才知道", "ink": "ink", "style": "secret_hand"}]}},
                {"id": "carbon", "name": "复写纸", "parent": "room", "state": {"copies": True}},
                {"id": "sheet", "name": "白色单页", "parent": "a", "state": {"accepts": ["ink"]}},
                *copy.deepcopy(list(extra))]}


class CopyPaperSelectionTests(unittest.TestCase):
    def start(self, data):
        self.initial = data
        self.world, self.log = build(data), EventLog()

    def action(self, **args):
        return submit(self.world, self.log, "a", "copy", {"target": "原文纸", **args})

    def unchanged_refusal(self, **args):
        before = self.world.digest()
        receipt = self.action(**args)
        self.assertFalse(receipt.ok)
        self.assertEqual(self.world.digest(), before)
        self.assertFalse(any(atom.get("op") in ("create", "destroy", "move", "set", "clock")
                             for event in self.log for atom in event.atoms))
        return receipt

    def test_first_copy_receipt_name_resolves_and_mock_actor_can_deliver_it(self):
        self.start(seed())
        original = copy.deepcopy(self.world.state["source"])
        history = {}
        first = agent_turn(self.world, self.log, "a", MockProvider([
            Decision("copy", {"target": "原文纸"})]), history)
        self.assertTrue(first.receipt.ok, first.receipt.reason)
        text = first.receipt.texts[0]
        self.assertIn("白色单页", text)
        name = re.search(r"成了(抄件\d+)", text).group(1)
        self.assertEqual(name, "抄件1")
        self.assertEqual(resolve(self.world, "a", name).eid, "copy_1")
        self.assertNotIn("正文应当读后才知道", text)
        self.assertNotIn("secret_hand", text)
        self.assertNotIn("2026", text)
        second = agent_turn(self.world, self.log, "a", MockProvider([
            Decision("give", {"target": name, "to": "乙"})]), history)
        self.assertTrue(second.receipt.ok, second.receipt.reason)
        self.assertEqual(self.world.container("copy_1"), "b")
        self.assertEqual(self.world.state["source"], original)
        self.assertEqual(self.world.get("copy_1", "marks"), original["marks"])
        self.assertNotIn("sheet", self.world.entities)
        self.assertEqual(replay(lambda: build(self.initial), self.log).digest(), self.world.digest())

    def test_multiple_sheets_require_choice_and_list_full_legal_names(self):
        self.start(seed([{"id": "sheet2", "name": "黄色单页", "parent": "a",
                          "state": {"accepts": ["ink"], "marks": []}}]))
        receipt = self.unchanged_refusal()
        self.assertIn("paper", receipt.reason)
        self.assertIn("白色单页", " ".join(receipt.hints))
        self.assertIn("黄色单页", " ".join(receipt.hints))
        copied = self.action(paper="黄色单页")
        self.assertTrue(copied.ok, copied.reason)
        self.assertIn("黄色单页", copied.texts[0])
        self.assertIn("sheet", self.world.entities)
        self.assertNotIn("sheet2", self.world.entities)
        self.assertEqual(self.world.flags["copy_seq"], 1)
        next_copy = self.action()
        self.assertTrue(next_copy.ok, next_copy.reason)
        self.assertIn("成了抄件2", next_copy.texts[0])
        self.assertEqual(resolve(self.world, "a", "抄件2").eid, "copy_2")
        self.assertEqual(replay(lambda: build(self.initial), self.log).digest(), self.world.digest())

    def test_containers_and_their_contents_cannot_be_destroyed_as_blank_paper(self):
        for extra in (
            [{"id": "envelope", "name": "空信封", "parent": "a", "state": {"accepts": ["ink"], "closed": False}}],
            [{"id": "envelope", "name": "装纸信封", "parent": "a", "state": {"accepts": ["ink"]}},
             {"id": "inside", "name": "内件", "parent": "envelope"}],
            [{"id": "envelope", "name": "空登记本", "parent": "a", "state": {"accepts": ["ink"], "records": True}}],
        ):
            with self.subTest(extra=extra):
                self.start(seed(extra))
                self.unchanged_refusal(paper=extra[0]["name"])
                self.assertIn("envelope", self.world.entities)
                # Automatic selection also skips the unsuitable object.
                self.assertTrue(self.action().ok)
                self.assertIn("envelope", self.world.entities)
                if len(extra) > 1:
                    self.assertEqual(self.world.container("inside"), "envelope")

    def test_specified_written_fixed_other_held_and_unheld_papers_refuse_atomically(self):
        cases = [
            {"parent": "a", "state": {"accepts": ["ink"], "marks": [{"text": "已有字", "ink": "printed"}]}},
            {"parent": "a", "state": {"accepts": ["ink"], "portable": False}},
            {"parent": "b", "state": {"accepts": ["ink"]}},
            {"parent": "room", "state": {"accepts": ["ink"]}},
            {"parent": "a", "state": {"accepts": ["ink"], "closed": True}},
        ]
        for case in cases:
            with self.subTest(case=case):
                self.start(seed([{"id": "bad", "name": "另纸", **case}]))
                self.unchanged_refusal(paper="另纸")

    def test_no_loose_sheet_does_not_fall_back_to_empty_envelope(self):
        data = seed([{"id": "envelope", "name": "空信封", "parent": "a",
                      "state": {"closed": False, "accepts": ["ink"]}}])
        data["objects"] = [o for o in data["objects"] if o["id"] != "sheet"]
        self.start(data)
        self.assertIn("空白单页", self.unchanged_refusal().reason)
        self.assertIn("envelope", self.world.entities)
        self.assertNotIn("copy_seq", self.world.flags)

    def test_private_paper_in_hand_is_not_listed_or_automatically_consumed(self):
        self.start(seed([{"id": "private", "name": "隐私单页", "parent": "a",
                          "state": {"private_to": "b", "accepts": ["ink"]}}]))
        self.assertTrue(self.action().ok)
        self.assertIn("private", self.world.entities)

    def test_source_or_carbon_visible_through_open_door_is_not_physically_reachable(self):
        for distant in ("source", "carbon"):
            with self.subTest(distant=distant):
                data = seed()
                data["places"].append({"id": "hall", "name": "隔屋", "parent": "room",
                                       "state": {"door": "open"}})
                next(o for o in data["objects"] if o["id"] == distant)["parent"] = "hall"
                self.start(data)
                self.assertTrue(in_sight(self.world, "a", distant))
                receipt = self.unchanged_refusal()
                self.assertIn("同处", receipt.reason)
                self.assertIn("sheet", self.world.entities)

    def test_schema_keeps_source_and_exposes_optional_resolved_paper(self):
        spec = next(t["function"]["parameters"] for t in tool_specs()
                    if t["function"]["name"] == "copy")
        self.assertEqual(spec["required"], ["target"])
        self.assertIn("paper", spec["properties"])
        self.assertEqual(REGISTRY["copy"].entity_args, ("target", "paper"))


if __name__ == "__main__":
    unittest.main()
