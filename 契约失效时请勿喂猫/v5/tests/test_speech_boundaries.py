"""视野不是声学通行证；私话需要同处的真实听者。"""

from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import library  # noqa: F401
from engine.events import EventLog
from engine.resolve import in_sight
from engine.rules import Ctx, REGISTRY, submit
from engine.seed import build


def seed():
    return {
        "story": "speech-boundary-probe", "date": "2026-03-16", "start_clock": 600,
        "places": [{"id": "porch", "name": "雨棚"},
                   {"id": "room", "name": "柜台间", "parent": "porch", "state": {"door": "open"}}],
        "people": [
            {"id": "speaker", "name": "说话人", "parent": "room",
             "knows": ["listener", "observer", "outside", "porch", "room", "paper"]},
            {"id": "listener", "name": "听者", "parent": "room",
             "knows": ["speaker", "observer", "outside", "porch", "room"]},
            {"id": "observer", "name": "旁人", "parent": "room",
             "knows": ["speaker", "listener", "outside", "porch", "room"]},
            {"id": "outside", "name": "棚下人", "parent": "porch",
             "knows": ["speaker", "listener", "observer", "porch", "room"]},
        ],
        "objects": [{"id": "paper", "name": "纸条", "parent": "room"}],
    }


class SpeechBoundaryTests(unittest.TestCase):
    phrase = "那天下午是我先动的那只箱子。"

    def setUp(self):
        self.world = build(seed())
        self.log = EventLog()

    def memory(self, actor):
        return " ".join(text for _at, text in self.world.memory.get(actor, []))

    def speak(self, **args):
        return submit(self.world, self.log, "speaker", "speak", {"text": self.phrase, **args})

    def test_same_place_private_words_reach_only_the_two_participants(self):
        self.assertTrue(self.speak(to="听者").ok)
        self.assertIn(self.phrase, self.memory("speaker"))
        self.assertIn(self.phrase, self.memory("listener"))
        for other in ("observer", "outside"):
            self.assertNotIn(self.phrase, self.memory(other))
            self.assertIn("听不清内容", self.memory(other))

    def test_open_door_visibility_does_not_allow_private_remote_delivery(self):
        self.assertTrue(in_sight(self.world, "speaker", "outside"))
        before = self.world.digest()
        memories = copy.deepcopy(self.world.memory)
        receipt = self.speak(to="棚下人")
        self.assertFalse(receipt.ok)
        self.assertIn("不在同一处", receipt.reason)
        self.assertTrue(receipt.hints)
        self.assertIn("先走到", receipt.hints[0])
        self.assertEqual(before, self.world.digest())
        self.assertEqual(memories, self.world.memory)
        self.assertEqual(receipt.event.atoms, ())

    def test_closed_door_neither_delivers_private_words_nor_marks_an_unseen_activity(self):
        self.world.set_state("room", "door", "closed")
        before = self.world.digest()
        receipt = self.speak(to="棚下人")
        self.assertFalse(receipt.ok)
        self.assertEqual(before, self.world.digest())
        self.assertEqual(self.world.memory["outside"], [])

    def test_objects_and_self_cannot_become_phantom_listeners(self):
        for target in ("纸条", "说话人", "speaker"):
            with self.subTest(target=target):
                before = self.world.digest()
                memories = copy.deepcopy(self.world.memory)
                receipt = self.speak(to=target)
                self.assertFalse(receipt.ok)
                self.assertEqual(before, self.world.digest())
                self.assertEqual(memories, self.world.memory)
                self.assertNotIn("paper", self.world.memory)
                self.assertEqual(receipt.event.atoms, ())

    def test_rule_itself_rejects_self_even_if_resolution_were_to_allow_it(self):
        reason = REGISTRY["speak"].when(Ctx(self.world, "speaker", "speak",
                                          {"text": self.phrase, "to": "speaker"}))
        self.assertIn("不是你自己", reason)

    def test_public_normal_speech_delivers_words_only_inside_the_same_place(self):
        self.assertTrue(self.speak().ok)
        for actor in ("speaker", "listener", "observer"):
            self.assertIn(self.phrase, self.memory(actor))
        self.assertNotIn(self.phrase, self.memory("outside"))
        self.assertIn("在说话，你听不清内容", self.memory("outside"))

    def test_closed_door_blocks_public_speech_but_does_not_block_same_room(self):
        self.world.set_state("room", "door", "closed")
        self.assertTrue(self.speak().ok)
        self.assertIn(self.phrase, self.memory("listener"))
        self.assertEqual(self.world.memory["outside"], [])

    def test_approaching_makes_the_same_private_request_possible(self):
        self.assertFalse(self.speak(to="棚下人").ok)
        self.assertTrue(submit(self.world, self.log, "speaker", "move", {"target": "雨棚"}).ok)
        self.assertTrue(self.speak(to="棚下人").ok)
        self.assertIn(self.phrase, self.memory("outside"))
        self.assertNotIn(self.phrase, self.memory("observer"))

    def test_listener_can_choose_to_repeat_private_words_in_public(self):
        self.assertTrue(self.speak(to="听者").ok)
        self.assertNotIn(self.phrase, self.memory("observer"))
        receipt = submit(self.world, self.log, "listener", "speak", {"text": self.phrase})
        self.assertTrue(receipt.ok)
        self.assertIn(self.phrase, self.memory("observer"))
        self.assertNotIn(self.phrase, self.memory("outside"))

    def test_announcement_keeps_its_existing_same_place_scope(self):
        receipt = submit(self.world, self.log, "speaker", "announce", {"text": self.phrase})
        self.assertTrue(receipt.ok)
        self.assertIn(self.phrase, self.memory("listener"))
        self.assertIn(self.phrase, self.memory("observer"))
        self.assertNotIn(self.phrase, self.memory("outside"))


if __name__ == "__main__":
    unittest.main()
