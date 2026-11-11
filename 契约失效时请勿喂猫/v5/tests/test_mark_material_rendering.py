"""纸面的字迹材料不是纸面上放着的书写工具。"""
from pathlib import Path
import copy
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from library.renderers import _marks_detail, _marks_glance
from engine.core import Entity, World
from engine.events import EventLog
from engine.rules import submit
from engine.surface import glance


class MarkMaterialRenderingTests(unittest.TestCase):
    def test_seventeen_ink_entries_are_material_counts_not_seventeen_pens(self):
        marks = [{"text": f"秘密{i}", "ink": "ink", "style": "private_hand"} for i in range(17)]
        rendered = _marks_detail(marks)
        self.assertEqual(rendered, "纸面字迹共 17 条：墨水字迹 17 条")
        self.assertNotIn("钢笔", rendered)
        self.assertNotIn("秘密", rendered)
        self.assertEqual(_marks_glance(marks), "上面有字")

    def test_single_printed_and_mixed_materials_preserve_counts_without_metadata(self):
        for material, label in (("ink", "墨水字迹"), ("graphite", "铅笔字迹"), ("printed", "印刷")):
            self.assertEqual(_marks_detail([{"ink": material}]), f"纸面字迹共 1 条：{label} 1 条")
        marks = [{"text": "正文秘密", "ink": ink, "style": "作者代号", "at": 999}
                 for ink in ("printed", "ink", "graphite", "ink")]
        before = copy.deepcopy(marks)
        rendered = _marks_detail(marks)
        self.assertEqual(rendered, "纸面字迹共 4 条：印刷 1 条、墨水字迹 2 条、铅笔字迹 1 条")
        for hidden in ("正文秘密", "作者代号", "999"):
            self.assertNotIn(hidden, rendered)
        self.assertEqual(marks, before)

    def test_actual_examine_keeps_content_for_read_and_glance_stays_coarse(self):
        w, log = World(), EventLog()
        w.add(Entity("room", "place", "屋内"))
        w.add(Entity("a", "person", "甲"), parent="room")
        w.add(Entity("b", "person", "乙"), parent="room")
        w.add(Entity("book", "object", "登记簿"), parent="room", state={
            "marks": [{"ink": "ink", "text": "只有读后才知的正文", "style": "secret_author"}] * 17})
        entities, marks = dict(w.entities), copy.deepcopy(w.get("book", "marks"))
        seen = str(glance(w, "a"))
        self.assertIn("上面有字", seen)
        self.assertNotIn("17", seen)
        self.assertNotIn("墨水字迹", seen)
        receipt = submit(w, log, "a", "examine", {"target": "登记簿"})
        self.assertTrue(receipt.ok)
        self.assertIn("墨水字迹 17 条", str(receipt.texts))
        self.assertNotIn("只有读后才知的正文", str(receipt.texts))
        self.assertNotIn("secret_author", str(receipt.texts))
        receipt = submit(w, log, "a", "read", {"target": "登记簿"})
        self.assertTrue(receipt.ok)
        self.assertIn("只有读后才知的正文", str(receipt.texts))
        self.assertNotIn("只有读后才知的正文", str(w.memory["b"]))
        self.assertEqual(w.entities, entities)
        self.assertEqual(w.get("book", "marks"), marks)


if __name__ == "__main__":
    unittest.main()
