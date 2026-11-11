"""The visible interface must distinguish holding, looking, and reading."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.core import Entity, World
from engine.events import EventLog
from engine.render import describe
from engine.rules import submit
from engine.seed import load
from engine.surface import block, render_block
from stories.s6_parcel_station.scenario import DEFAULT_SEED


class VisibleAffordanceTests(unittest.TestCase):
    def test_visible_key_names_current_holder_not_unearned_ownership(self):
        w = load(DEFAULT_SEED)
        text = render_block(block(w, "senior_clerk"))
        self.assertIn("在陈站长手里", text)
        w.parent["store_key"] = "senior_clerk"
        self.assertIn("在你手里", describe(w, "store_key", "senior_clerk"))
        self.assertIn("在林早手里", describe(w, "store_key", "new_clerk"))

    def test_holder_name_is_not_leaked_to_someone_who_does_not_know_it(self):
        w = World()
        w.add(Entity("room", "place", "屋内"))
        w.add(Entity("viewer", "person", "观察者"), parent="room")
        w.add(Entity("holder", "person", "隐秘姓名"), parent="room")
        w.add(Entity("key", "object", "小物件"), parent="holder")
        text = describe(w, "key", "viewer")
        self.assertIn("在那个人手里", text)
        self.assertNotIn("隐秘姓名", text)

    def test_targeted_examine_does_not_repeat_entire_room_or_read_text(self):
        w = load(DEFAULT_SEED)
        receipt = submit(w, EventLog(), "new_clerk", "examine", {"target": "入站回执"})
        text = " ".join(receipt.texts)
        self.assertTrue(receipt.ok)
        self.assertIn("入站回执", text)
        self.assertIn("固定着，不能拿走", text)
        self.assertNotIn("赔付现金", text)
        self.assertNotIn("昨日末批入站", text)

    def test_hidden_parcel_and_its_holder_do_not_appear_in_surface(self):
        w = load(DEFAULT_SEED)
        text = render_block(block(w, "new_clerk"))
        self.assertNotIn("长包（", text)
        self.assertNotIn("灰蓝色", text)


if __name__ == "__main__":
    unittest.main()
