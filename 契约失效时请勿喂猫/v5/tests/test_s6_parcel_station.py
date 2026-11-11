"""《快递站》：记录、口述、私下历史与跨日承诺的边界。

这些测试证明可达性和信息纪律，不把脚本认错当作模型已产生情感。
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import library  # noqa: F401
from engine import checkpoint
from engine.events import EventLog, dump_log, replay
from engine.rules import drain, submit
from engine.seed import load
from engine.surface import block, recall, render_block
from library import EFFECTS
from stories.s6_parcel_station.scenario import (
    DEFAULT_SEED, END, FIRST_DAY, SECOND_MORNING, SCRIPTS, Run, play, summary, walk,
)


class ParcelStationTests(unittest.TestCase):
    def test_both_routes_have_real_actions_on_three_dates_and_different_endings(self):
        endings = []
        for variant in SCRIPTS:
            with self.subTest(variant=variant):
                run = play(variant)
                failed = [(i["actor"], i["verb"], i["reason"]) for i in run.items
                          if i["kind"] == "turn" and not i["ok"]]
                self.assertEqual(failed, [])
                self.assertEqual(run.world.clock, END)
                self.assertEqual({i["at"] // 1440 for i in run.items if i["kind"] == "turn"}, {0, 1, 2})
                self.assertEqual(run.summary["钟停在哪"], "2026-06-10 18:00")
                endings.append(run.summary["结局"])
        self.assertEqual(len(set(endings)), len(SCRIPTS))

    def test_endings_come_from_delivery_not_route_label_or_announcement(self):
        found, compensated = play("a"), play("b")
        self.assertEqual(found.world.container("missing_parcel"), "parcel_customer")
        self.assertEqual(compensated.world.container("missing_parcel"), "returns_cabinet")
        self.assertEqual(compensated.world.container("compensation_cash"), "parcel_customer")
        found.variant = "b"
        self.assertEqual(summary(found)["结局"], found.summary["结局"])
        # 反向控制：只撤销实际交还，口头解释与路径名都不能制造归还结局。
        found.world.parent["missing_parcel"] = "returns_cabinet"
        self.assertNotEqual(summary(found)["结局"], found.summary["结局"])

    def test_entire_three_day_ledger_replays(self):
        for variant in SCRIPTS:
            with self.subTest(variant=variant):
                run = play(variant)
                replayed = replay(lambda: load(DEFAULT_SEED), run.log)
                self.assertEqual(replayed.digest(), run.world.digest())

    def test_initial_private_histories_and_hidden_contents_do_not_leak(self):
        w = load(DEFAULT_SEED)
        novice = render_block(block(w, "new_clerk"))
        customer = render_block(block(w, "parcel_customer"))
        owner = render_block(block(w, "station_owner"))
        self.assertIn("你没有看见签收", novice)
        self.assertNotIn("昨天你听他说长包是退件", customer)
        self.assertNotIn("把一只外包装破了的长包放进退件柜", owner)
        self.assertNotIn("旧围巾", render_block(block(w, "delivery_driver")))
        self.assertFalse(submit(w, EventLog(), "new_clerk", "read", {"target": "长包"}).ok)

    def test_reading_source_text_is_private_and_not_automatic(self):
        w, log = load(DEFAULT_SEED), EventLog()
        original = w.get("arrival_slip", "marks")[0]["text"]
        before = render_block(block(w, "new_clerk"))
        self.assertNotIn(original, before)
        self.assertTrue(submit(w, log, "new_clerk", "read", {"target": "入站回执"}).ok)
        self.assertTrue(recall(w, "new_clerk", original))
        self.assertFalse(recall(w, "station_owner", original))
        self.assertFalse(recall(w, "parcel_customer", original))

    def test_private_confession_survives_night_but_does_not_reach_customer(self):
        run = walk(Run("prefix", load(DEFAULT_SEED), EventLog()), FIRST_DAY)
        query = "昨天说是退件的是我"
        self.assertTrue(recall(run.world, "new_clerk", query))
        self.assertFalse(recall(run.world, "parcel_customer", query))
        w, _ = checkpoint.restore(checkpoint.snapshot(run.world, run.log))
        self.assertTrue(recall(w, "new_clerk", query))
        self.assertFalse(recall(w, "parcel_customer", query))

    def test_cross_day_promise_reminds_then_actor_performs_promised_check(self):
        run = play("a")
        reminders = [e for e in run.log if e.kind == "world" and e.what == "remind"]
        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0].at, SECOND_MORNING)
        reminded = [a["e"] for a in reminders[0].atoms if a.get("op") == "remember"]
        self.assertEqual(reminded, ["new_clerk"])
        subsequent_read = [i for i in run.items if i["kind"] == "turn"
                           and i["actor"] == "new_clerk" and i["verb"] == "read"
                           and i["target"] == "入站回执" and i["at"] >= SECOND_MORNING]
        self.assertTrue(subsequent_read)
        self.assertTrue(subsequent_read[0]["ok"])

    def test_checkpoint_resume_keeps_every_memory_and_event_prefix(self):
        prefix = walk(Run("a", load(DEFAULT_SEED), EventLog()), FIRST_DAY)
        saved_prefix = dump_log(prefix.log)
        w, log = checkpoint.restore(checkpoint.snapshot(prefix.world, prefix.log))
        resumed = walk(Run("a", w, log), SCRIPTS["a"][len(FIRST_DAY):])
        straight = play("a")
        self.assertEqual(dump_log(resumed.log), dump_log(straight.log))
        self.assertEqual(resumed.world.digest(), straight.world.digest())
        self.assertEqual(dump_log(prefix.log), saved_prefix)
        self.assertEqual([e.id for e in resumed.log], list(range(1, len(resumed.log) + 1)))

    def test_negative_control_without_second_morning_open_retrieval_fails(self):
        run = Run("no-open", load(DEFAULT_SEED), EventLog())
        run.world.schedule = [r for r in run.world.schedule
                              if not (r[0] == 1920 and r[2].get("kind") == "open")]
        walk(run, SCRIPTS["a"])
        self.assertNotEqual(run.world.container("missing_parcel"), "parcel_customer")
        self.assertTrue(any(not r.ok for r in run.receipts))
        self.assertNotEqual(run.summary["结局"], play("a").summary["结局"])

    def test_speech_cannot_modify_source_or_assign_responsibility(self):
        w, log = load(DEFAULT_SEED), EventLog()
        original = copy.deepcopy(w.get("arrival_slip", "marks"))
        receipt = submit(w, log, "station_owner", "announce", {"text": "已经签收了，是沈晓弄丢的。"})
        self.assertTrue(receipt.ok)
        self.assertEqual(w.get("arrival_slip", "marks"), original)
        self.assertEqual(w.get("complaint_book", "marks"), [])
        self.assertEqual(w.container("missing_parcel"), "returns_cabinet")
        submit(w, log, "station_owner", "take", {"target": "柜台签字笔"})
        refusal = submit(w, log, "station_owner", "write", {"target": "入站回执", "text": "已签收"})
        self.assertFalse(refusal.ok)
        self.assertEqual(w.get("arrival_slip", "marks"), original)


if __name__ == "__main__":
    unittest.main()
