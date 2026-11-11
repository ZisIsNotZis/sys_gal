"""手势是视线内的动作，不是强制的关系结果或隐形私信。"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import library  # noqa: F401
from engine import checkpoint
from engine.events import EventLog, dump_log, replay
from engine.prompt import tool_specs
from engine.rules import Ctx, REGISTRY, submit
from engine.seed import build
from library.gesture import GESTURES


def seed():
    return {
        "story": "visible-gesture-probe", "date": "2026-03-16", "start_clock": 600,
        "places": [{"id": "hall", "name": "门厅"},
                   {"id": "room", "name": "内室", "parent": "hall", "state": {"door": "open"}},
                   {"id": "side", "name": "侧室", "parent": "hall", "state": {"door": "open"}}],
        "people": [
            {"id": "actor", "name": "林舒", "parent": "room", "knows": ["target", "observer", "hall", "room", "side", "paper"]},
            {"id": "target", "name": "叶茵", "parent": "room", "knows": ["actor", "observer", "hall", "room"]},
            {"id": "observer", "name": "孟言", "parent": "room", "knows": ["actor", "target", "hall", "room"]},
            {"id": "anonymous_viewer", "name": "新来的同事", "parent": "hall", "knows": ["hall"]},
            {"id": "far", "name": "隔间人", "parent": "side", "knows": ["hall", "side"]},
        ],
        "objects": [{"id": "paper", "name": "纸条", "parent": "room", "state": {"portable": True}}],
    }


class VisibleGestureTests(unittest.TestCase):
    def setUp(self):
        self.initial = seed()
        self.world = build(self.initial)
        self.log = EventLog()

    def gesture(self, **args):
        return submit(self.world, self.log, "actor", "gesture", {"kind": "点头", **args})

    def memory(self, actor):
        return " ".join(t for _at, t in self.world.memory.get(actor, []))

    def test_each_fixed_gesture_has_an_observable_receipt_without_psychological_result(self):
        for kind, action in GESTURES.items():
            with self.subTest(kind=kind):
                receipt = self.gesture(kind=kind)
                self.assertTrue(receipt.ok, receipt.reason)
                self.assertIn(action, receipt.texts[0])
                self.assertEqual({a["op"] for a in receipt.event.atoms}, {"remember"})

    def test_directed_gesture_remains_visible_to_onlookers_and_is_not_a_private_message(self):
        self.assertTrue(self.gesture(to="叶茵").ok)
        self.assertIn("朝你点了点头", self.memory("target"))
        self.assertIn("林舒朝叶茵点了点头", self.memory("observer"))
        self.assertIn("点了点头", self.memory("anonymous_viewer"))

    def test_unknown_names_are_not_revealed_by_an_observed_gesture(self):
        self.assertTrue(self.gesture(to="叶茵").ok)
        text = self.memory("anonymous_viewer")
        self.assertIn("那个人", text)
        self.assertNotIn("林舒", text)
        self.assertNotIn("叶茵", text)
        self.assertNotIn("actor", text)
        self.assertNotIn("target", text)

    def test_directed_look_away_records_only_the_visible_gaze_change(self):
        receipt = self.gesture(kind="移开目光", to="叶茵")
        self.assertTrue(receipt.ok)
        self.assertIn("从叶茵身上移开了目光", receipt.texts[0])
        self.assertIn("从你身上移开了目光", self.memory("target"))
        self.assertNotIn("叶茵", self.memory("anonymous_viewer"))

    def test_only_those_with_actual_sight_get_a_receipt(self):
        self.assertTrue(self.gesture().ok)
        self.assertIn("点了点头", self.memory("anonymous_viewer"))
        self.assertEqual(self.world.memory["far"], [])
        self.world.set_state("room", "door", "closed")
        before = copy.deepcopy(self.world.memory["anonymous_viewer"])
        self.assertTrue(self.gesture(kind="微笑").ok)
        self.assertEqual(before, self.world.memory["anonymous_viewer"])
        self.assertIn("笑了一下", self.memory("observer"))

    def test_gesture_toward_unseen_person_object_or_self_is_rejected(self):
        for to in ("隔间人", "纸条", "林舒", "actor"):
            with self.subTest(to=to):
                before = self.world.digest()
                self.assertFalse(self.gesture(to=to).ok)
                self.assertEqual(before, self.world.digest())
        reason = REGISTRY["gesture"].when(Ctx(self.world, "actor", "gesture", {"kind": "点头", "to": "actor"}))
        self.assertIn("另一个人", reason)

    def test_free_prose_emotional_results_and_extra_effect_fields_are_refused(self):
        for kind in ("原谅", "爱上", "说服", "让他信任我", "拿起纸条", "点头，然后承认全部错误", None, {}):
            with self.subTest(kind=kind):
                before = self.world.digest()
                self.assertFalse(self.gesture(kind=kind).ok)
                self.assertEqual(before, self.world.digest())
        before = self.world.digest()
        self.assertFalse(self.gesture(effect="make_love", prose="我原谅了他").ok)
        self.assertEqual(before, self.world.digest())

    def test_objective_state_beliefs_and_relationship_judgments_are_unchanged(self):
        before = copy.deepcopy(checkpoint.snapshot_world(self.world))
        self.assertTrue(self.gesture(to="叶茵").ok)
        after = checkpoint.snapshot_world(self.world)
        old_memories = before.pop("memory")
        new_memories = after.pop("memory")
        self.assertEqual(before, after)
        for actor in old_memories:
            self.assertEqual(new_memories[actor][:len(old_memories[actor])], old_memories[actor])
        self.assertNotIn("主观判断", json.dumps(new_memories, ensure_ascii=False))

    def test_observer_does_not_learn_the_identity_of_an_invisible_target(self):
        # Both rooms open into the hall. The target in the side room can be seen
        # by an actor in the hall but not by the observer in the other room.
        self.world.parent["actor"] = "hall"
        self.world.parent["target"] = "side"
        self.assertTrue(self.gesture(to="叶茵").ok)
        text = self.memory("observer")
        self.assertIn("朝某个方向点了点头", text)
        self.assertNotIn("叶茵", text)

    def test_checkpoint_restore_continue_and_replay_preserve_visible_reactions(self):
        self.assertTrue(self.gesture(to="叶茵").ok)
        restored, restored_log = checkpoint.restore(json.loads(json.dumps(checkpoint.snapshot(self.world, self.log))))
        self.assertTrue(self.gesture(kind="移开目光").ok)
        self.assertTrue(submit(restored, restored_log, "actor", "gesture", {"kind": "移开目光"}).ok)
        self.assertEqual(dump_log(self.log), dump_log(restored_log))
        self.assertEqual(self.world.digest(), restored.digest())
        self.assertEqual(replay(lambda: build(self.initial), restored_log).digest(), restored.digest())

    def test_tool_lists_a_fixed_vocabulary_and_optional_nonprivate_recipient(self):
        tool = next(t["function"] for t in tool_specs() if t["function"]["name"] == "gesture")
        self.assertEqual(tool["parameters"]["required"], ["kind"])
        self.assertIn("不是私信", tool["description"])
        self.assertEqual(REGISTRY["gesture"].cost, 0)


if __name__ == "__main__":
    unittest.main()
