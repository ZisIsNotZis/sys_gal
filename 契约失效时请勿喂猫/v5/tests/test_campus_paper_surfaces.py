"""新初始条件的纸面与设施可达性；不迁移或改写任何旧运行。"""
from pathlib import Path
import copy
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.events import EventLog, replay
from engine.rules import submit, advance_to, drain
from engine.seed import load
from engine.surface import glance
from stories.s7_campus_12d.scenario import DEFAULT_SEED


class CampusPaperSurfacesTests(unittest.TestCase):
    def setUp(self):
        self.w, self.log = load(DEFAULT_SEED), EventLog()

    def act(self, actor, verb, **args):
        receipt = submit(self.w, self.log, actor, verb, args)
        self.assertTrue(receipt.ok, receipt.reason)
        return receipt

    def test_draft_and_envelope_annotations_are_read_only_after_actual_read(self):
        original = copy.deepcopy(self.w.get("draft_article", "marks"))
        self.act("chen_mo", "move", target="校区街口")
        self.act("chen_mo", "move", target="半坡咖啡馆")
        self.act("chen_mo", "give", target="裂帽签字笔", to="唐小岚")
        for target, text in (("校报草稿", "此页只留我的待核问题。"),
                             ("草稿信封", "请当面确认是否收到。")):
            self.act("tang_xiaolan", "write", target=target, text=text)
        self.assertEqual(self.w.get("draft_article", "marks")[:-1], original)
        before = len(self.w.memory.get("reporter_xu", []))
        self.act("tang_xiaolan", "give", target="草稿信封", to="许宁")
        unread = str(glance(self.w, "reporter_xu")) + str(self.w.memory["reporter_xu"][before:])
        self.assertNotIn("此页只留我的待核问题", unread)
        self.assertNotIn("请当面确认是否收到", unread)
        for target, text in (("校报草稿", "此页只留我的待核问题。"),
                             ("草稿信封", "请当面确认是否收到。")):
            receipt = self.act("reporter_xu", "read", target=target)
            self.assertIn(text, str(receipt.texts))
        self.assertEqual(replay(lambda: load(DEFAULT_SEED), self.log).digest(), self.w.digest())

    def test_table_transfer_and_stool_alias_are_real_fixed_surfaces(self):
        self.act("chen_mo", "place", target="撤离通知书原件", to="木桌桌面")
        self.assertEqual(self.w.container("evacuation_original"), "archive_wooden_table")
        self.act("chen_mo", "move", target="校区街口")
        self.act("lin_yao", "move", target="校区街口")
        self.act("lin_yao", "move", target="校史档案室")
        self.assertNotIn("代表姓名", str(glance(self.w, "lin_yao")))
        self.act("lin_yao", "take", target="撤离通知书原件")
        self.assertEqual(self.w.container("evacuation_original"), "lin_yao")
        self.act("chen_mother", "place", target="封装饼干", to="门廊的凳子")
        self.assertEqual(self.w.container("wrapped_biscuits"), "courtyard_porch_stool")
        for actor, target in (("lin_yao", "木桌"), ("chen_mother", "门廊凳子")):
            before = self.w.digest()
            self.assertFalse(submit(self.w, self.log, actor, "take", {"target": target}).ok)
            self.assertEqual(before, self.w.digest())
        self.assertEqual(replay(lambda: load(DEFAULT_SEED), self.log).digest(), self.w.digest())

    def test_distant_and_closed_door_placement_cannot_teleport(self):
        before = self.w.digest()
        self.assertFalse(submit(self.w, self.log, "chen_mother", "place", {
            "target": "封装饼干", "to": "木桌桌面"}).ok)
        self.assertEqual(before, self.w.digest())
        self.act("chen_mo", "move", target="校区街口")
        # The seed's actual institutional closing, not an invented actor power.
        advance_to(self.w, self.log, 1020)
        drain(self.w, self.log, library.EFFECTS)
        before = self.w.digest()
        self.assertFalse(submit(self.w, self.log, "chen_mo", "place", {
            "target": "撤离通知书原件", "to": "木桌桌面"}).ok)
        self.assertEqual(before, self.w.digest())

    def test_original_readonly_document_is_not_made_writable(self):
        self.assertFalse(self.w.get("evacuation_original", "accepts"))
        self.assertFalse(submit(self.w, self.log, "chen_mo", "write", {
            "target": "撤离通知书原件", "text": "不能改写原件"}).ok)


if __name__ == "__main__":
    unittest.main()
