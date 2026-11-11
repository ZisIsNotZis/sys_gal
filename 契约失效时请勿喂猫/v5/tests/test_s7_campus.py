"""校园离线能力门：没有把脚本可达性称作模型的十二日生活。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml
import library  # noqa: F401
from engine import checkpoint
from engine.events import EventLog, dump_log, replay
from engine.rules import submit
from engine.seed import build, load
from engine.surface import block, glance, recall, render_block
from scripts.anti_cheat import check_destiny, check_imperatives
from stories.s7_campus_12d.scenario import (
    COOPERATIVE_FIRST_DAY, DEFAULT_SEED, LAST_OBSERVATION, NEXT_MORNING,
    SCRIPTS, Run, heard_speech, play, summary, wait_until, walk,
)


class CampusSeedTests(unittest.TestCase):
    def test_lent_notebook_can_actually_receive_the_borrowers_own_writing(self):
        w, log = load(DEFAULT_SEED), EventLog()
        for place in ("校区街口", "半坡咖啡馆"):
            self.assertTrue(submit(w, log, "lin_yao", "move", {"target": place}).ok)
        self.assertTrue(submit(w, log, "tang_xiaolan", "open", {"target": "咖啡渍记事本"}).ok)
        self.assertTrue(submit(w, log, "tang_xiaolan", "give", {
            "target": "咖啡渍记事本", "to": "林瑶"}).ok)
        text = "这页只记我自己今天实际查过的材料。"
        self.assertTrue(submit(w, log, "lin_yao", "write", {
            "target": "咖啡渍记事本", "text": text}).ok)
        self.assertEqual(w.container("tang_notebook"), "lin_yao")
        self.assertEqual(w.get("tang_notebook", "marks")[-1]["text"], text)
        self.assertNotIn(text, " ".join(glance(w, "tang_xiaolan")["here"]))
        self.assertEqual(replay(lambda: load(DEFAULT_SEED), log).digest(), w.digest())

    def test_written_paper_glance_never_repeats_initial_blank_or_exposes_content(self):
        for actor, eid in (("chen_mo", "archive_statement"), ("wang_licheng", "witness_memo"),
                           ("lin_yao", "revision_sheet"), ("teacher_fang", "formal_reply"),
                           ("teacher_fang", "formal_receipt")):
            with self.subTest(eid=eid):
                w, log = load(DEFAULT_SEED), EventLog()
                self.assertEqual(w.get(eid, "marks"), [])
                text = "此处是只有读过才知道的具体正文"
                self.assertTrue(submit(w, log, actor, "write", {"target": w.entities[eid].name, "text": text}).ok)
                seen = "\n".join(glance(w, actor)["here"])
                self.assertIn("上面有字", seen)
                self.assertNotIn(text, seen)
                for bad in ("空白", "没有正文", "未填写", "日期栏是空的"):
                    self.assertNotIn(bad, seen)
                self.assertEqual(replay(lambda: load(DEFAULT_SEED), log).digest(), w.digest())

    def test_person_prose_does_not_keep_a_paper_after_actual_placement(self):
        w, log = load(DEFAULT_SEED), EventLog()
        self.assertTrue(submit(w, log, "chen_mo", "place", {
            "target": "撤离通知书原件", "to": "校史档案室"}).ok)
        self.assertEqual(w.container("evacuation_original"), "campus_archive")
        seen = "\n".join(glance(w, "chen_mo")["here"])
        self.assertNotIn("衣袋", w.entities["chen_mo"].prose)
        self.assertNotIn("衣袋", seen)
        self.assertNotIn("代表姓名：王守义", seen)
        for person in (e for e in w.entities.values() if e.kind == "person"):
            for bad in ("抱着", "手里", "手边", "搁在脚边", "擦杯子", "手指总在找"):
                self.assertNotIn(bad, person.prose)

    def test_unknown_reporter_cannot_learn_names_from_ownership_labels(self):
        w, log = load(DEFAULT_SEED), EventLog()
        for actor in ("chen_mo", "lin_yao", "reporter_xu"):
            self.assertTrue(submit(w, log, actor, "move", {"target": "校区街口"}).ok)
        self.assertNotIn("lin_yao", w.knowledge["reporter_xu"])
        self.assertNotIn("chen_mo", w.knowledge["reporter_xu"])
        seen = "\n".join(glance(w, "reporter_xu")["here"])
        for forbidden in ("林瑶", "陈默", "王立成"):
            self.assertNotIn(forbidden, seen)
        self.assertIn("深蓝文件夹", seen)
        self.assertIn("裂帽签字笔", seen)
        old_names = {"林瑶文件夹", "林瑶的笔", "陈默情况说明", "陈默的笔",
                     "王立成的笔", "小岚记事本", "林瑶私人抄件"}
        self.assertFalse(any(old_names.intersection(e.aliases) for e in w.entities.values()))
        # 实物上确有文字的名字仍保留；只在read后得到便笺正文。
        self.assertIn("许宁", w.entities["draft_envelope"].prose)
        self.assertTrue(submit(w, log, "tang_xiaolan", "open", {"target": "咖啡渍记事本"}).ok)
        self.assertTrue(submit(w, log, "tang_xiaolan", "read", {"target": "咖啡欠款便笺"}).ok)
        self.assertTrue(recall(w, "tang_xiaolan", "陈默，一杯咖啡十五元未结"))

    def test_life_resource_offer_does_not_transfer_but_actual_gift_is_scarce_and_returnable(self):
        w, log = load(DEFAULT_SEED), EventLog()
        self.assertTrue(submit(w, log, "tang_xiaolan", "speak", {"text": "请你喝茶。"}).ok)
        self.assertEqual(w.container("bottled_tea"), "tang_xiaolan")
        self.assertTrue(submit(w, log, "tang_xiaolan", "give", {"target": "未开封乌龙茶", "to": "许宁"}).ok)
        self.assertEqual(w.container("bottled_tea"), "reporter_xu")
        self.assertFalse(submit(w, log, "tang_xiaolan", "give", {"target": "未开封乌龙茶", "to": "许宁"}).ok)
        self.assertTrue(submit(w, log, "reporter_xu", "give", {"target": "未开封乌龙茶", "to": "唐小岚"}).ok)
        self.assertEqual(w.container("bottled_tea"), "tang_xiaolan")
        self.assertTrue(submit(w, log, "tang_xiaolan", "speak", {"text": "面包吃完了。"}).ok)
        self.assertEqual(w.container("wrapped_bread"), "tang_xiaolan")
        self.assertEqual(replay(lambda: load(DEFAULT_SEED), log).digest(), w.digest())

    def test_cash_delivery_does_not_automatically_clear_debt_or_change_relationship(self):
        w, log = load(DEFAULT_SEED), EventLog()
        initial_debt = list(w.get("cafe_receipt", "marks"))
        initial_beliefs = {p: list(rows) for p, rows in w.beliefs.items()}
        for place in ("校区街口", "半坡咖啡馆"):
            self.assertTrue(submit(w, log, "chen_mo", "move", {"target": place}).ok)
        self.assertTrue(submit(w, log, "chen_mo", "speak", {"text": "十五元结清了。"}).ok)
        self.assertEqual(w.container("ten_yuan_note"), "chen_mo")
        for name in ("十元纸币", "五元纸币"):
            self.assertTrue(submit(w, log, "chen_mo", "give", {"target": name, "to": "唐小岚"}).ok)
        self.assertEqual(w.container("ten_yuan_note"), "tang_xiaolan")
        self.assertEqual(w.container("five_yuan_note"), "tang_xiaolan")
        self.assertEqual(w.get("cafe_receipt", "marks"), initial_debt)
        self.assertEqual(w.beliefs, initial_beliefs)
        self.assertTrue(submit(w, log, "chen_mo", "give", {"target": "裂帽签字笔", "to": "唐小岚"}).ok)
        self.assertTrue(submit(w, log, "tang_xiaolan", "write", {
            "target": "柜台结账册", "text": "当班代店收到现金十五元。"}).ok)
        self.assertIn("当班代店收到现金十五元。", w.get("checkout_book", "marks")[-1]["text"])
        self.assertEqual(w.get("cafe_receipt", "marks"), initial_debt)
        self.assertEqual(replay(lambda: load(DEFAULT_SEED), log).digest(), w.digest())

    def test_checkout_price_is_readable_but_no_customer_debt_is_public_by_default(self):
        w, log = load(DEFAULT_SEED), EventLog()
        text = "".join(m["text"] for m in w.get("checkout_book", "marks"))
        self.assertNotIn("陈默", text)
        self.assertFalse(recall(w, "reporter_xu", "十五元"))
        self.assertTrue(submit(w, log, "reporter_xu", "read", {"target": "柜台结账册"}).ok)
        self.assertTrue(recall(w, "reporter_xu", "十五元"))
        self.assertFalse(recall(w, "reporter_xu", "欠店款"))

    def test_current_prose_does_not_offer_missing_register_or_invent_a_commission(self):
        w = load(DEFAULT_SEED)
        self.assertNotIn("借阅登记", w.entities["campus_archive"].prose)
        self.assertNotIn("桌上有纸笔和借阅登记", w.entities["campus_archive"].prose)
        self.assertEqual(w.container("borrowing_register"), "old_record_box")
        self.assertEqual(w.container("witness_memo"), "wang_licheng")
        self.assertEqual(w.get("witness_memo", "marks"), [])
        self.assertNotIn("要求签字", w.entities["witness_memo"].prose)
        self.assertNotIn("自备", w.entities["witness_memo"].prose)

    def test_two_routes_are_legal_and_same_clock_does_not_mean_same_outcome(self):
        outcomes = []
        for route in SCRIPTS:
            run = play(route)
            with self.subTest(route=route):
                failed = [(i["actor"], i["verb"], i["reason"]) for i in run.items
                          if i["kind"] == "turn" and not i["ok"]]
                self.assertEqual(failed, [])
                self.assertEqual(run.world.clock, LAST_OBSERVATION)
                self.assertEqual(run.summary["钟停在哪"], "2026-03-27 21:30")
                outcomes.append(run.summary["结局"])
        self.assertEqual(len(set(outcomes)), 2)
        self.assertTrue(play("a").summary["本人情况说明已交"])
        self.assertFalse(play("b").summary["本人情况说明已交"])

    def test_summary_requires_only_persisted_world_and_log(self):
        run = play("a")
        expected = summary(run)
        # 模拟provider恢复后的对象没有任何receipt，甚至没有items/variant。
        restored = SimpleNamespace(world=run.world, log=EventLog.from_json(run.log.to_json()))
        self.assertEqual(summary(restored), expected)
        run.receipts.clear()
        run.variant = "b"
        self.assertEqual(summary(run), expected)

    def test_complete_ledger_replays_for_both_routes(self):
        for route in SCRIPTS:
            run = play(route)
            self.assertEqual(replay(lambda: load(DEFAULT_SEED), run.log).digest(), run.world.digest())

    def test_witness_truth_and_other_peoples_motives_are_not_in_initial_views(self):
        w = load(DEFAULT_SEED)
        cm = render_block(block(w, "chen_mo"))
        ly = render_block(block(w, "lin_yao"))
        mom = render_block(block(w, "chen_mother"))
        son = render_block(block(w, "wang_licheng"))
        self.assertIn("哭声", cm)
        self.assertNotIn("哭声", ly)
        self.assertNotIn("手抖", cm)
        self.assertNotIn("代写", cm)
        self.assertNotIn("代写", mom)
        self.assertIn("代写", son)
        self.assertIn("可以拒绝", son)
        self.assertNotIn("被辞退", cm)

    def test_private_transcript_remains_hidden_even_when_its_owner_arrives(self):
        w, log = load(DEFAULT_SEED), EventLog()
        self.assertTrue(submit(w, log, "lin_yao", "move", {"target": "校区街口"}).ok)
        self.assertTrue(submit(w, log, "lin_yao", "move", {"target": "校史档案室"}).ok)
        view = render_block(block(w, "chen_mo"))
        self.assertIn("深蓝文件夹", view)
        self.assertNotIn("折叠手抄页", view)
        refusal = submit(w, log, "chen_mo", "read", {"target": "折叠手抄页"})
        self.assertFalse(refusal.ok)

    def test_document_content_reaches_only_the_actual_reader(self):
        w, log = load(DEFAULT_SEED), EventLog()
        source = w.get("paper_ledger", "marks")[0]["text"]
        self.assertNotIn(source, render_block(block(w, "chen_mo")))
        self.assertTrue(submit(w, log, "chen_mo", "read", {"target": "台风纸质台账"}).ok)
        self.assertTrue(recall(w, "chen_mo", source))
        self.assertFalse(recall(w, "lin_yao", source))
        self.assertFalse(recall(w, "old_zhou", source))

    def test_named_witness_speaks_and_delivers_but_can_also_refuse(self):
        a, b = play("a"), play("b")
        said = heard_speech(a.log, "wang_licheng", "chen_mo")
        self.assertTrue(any("代父亲写" in r["text"] for r in said))
        refused = heard_speech(b.log, "wang_licheng", "chen_mo")
        self.assertTrue(any("不答应公开点名" in r["text"] for r in refused))
        self.assertFalse(any("代父亲写" in r["text"] for r in refused))
        self.assertTrue(a.summary["代签核实记录已交"])
        self.assertFalse(b.summary["代签核实记录已交"])
        # 知道真相的NPC没有主动说，就不会自动流入陈默记忆。
        empty_w, empty_l = load(DEFAULT_SEED), EventLog()
        wait_until(empty_w, empty_l, LAST_OBSERVATION)
        self.assertFalse(recall(empty_w, "chen_mo", "代写"))

    def test_cross_day_promise_has_a_reminder_and_observable_arrival(self):
        run = play("a")
        reminder = [e for e in run.log if e.kind == "world" and e.what == "remind"]
        self.assertEqual(len(reminder), 1)
        self.assertEqual(reminder[0].at, NEXT_MORNING)
        recipients = [a["e"] for a in reminder[0].atoms if a.get("op") == "remember"]
        self.assertEqual(recipients, ["chen_mo"])
        arrivals = [e for e in run.log if e.actor == "chen_mo" and e.what == "move"
                    and e.note.get("target") == "campus_archive"
                    and e.at < NEXT_MORNING and any(a.get("op") == "clock"
                    and a.get("to") == NEXT_MORNING for a in e.atoms)]
        self.assertTrue(arrivals, "承诺时刻已经实际到场，不能只数说过明早")
        self.assertTrue(any(e.at >= NEXT_MORNING and e.actor == "chen_mo" and e.what == "read"
                            for e in run.log))

    def test_overnight_checkpoint_reproduces_full_ledger_and_private_memory(self):
        prefix = walk(Run("a", load(DEFAULT_SEED), EventLog()), COOPERATIVE_FIRST_DAY)
        snap = checkpoint.snapshot(prefix.world, prefix.log)
        w, log = checkpoint.restore(snap)
        resumed = walk(Run("a", w, log), SCRIPTS["a"][len(COOPERATIVE_FIRST_DAY):])
        straight = play("a")
        self.assertEqual(dump_log(resumed.log), dump_log(straight.log))
        self.assertEqual(resumed.world.digest(), straight.world.digest())
        self.assertEqual(summary(resumed), summary(straight))

    def test_negative_control_removing_archive_transfer_prevents_received_records(self):
        seed = yaml.safe_load(DEFAULT_SEED.read_text(encoding="utf-8"))
        seed["schedule"] = [r for r in seed["schedule"]
                            if not (r["effect"].get("kind") == "deliver"
                                    and r["effect"].get("item") == "old_record_box")]
        run = walk(Run("without-transfer", build(seed), EventLog()), SCRIPTS["a"])
        self.assertFalse(run.summary["登记本及移交存根已交"])
        self.assertNotEqual(run.summary["结局"], play("a").summary["结局"])
        self.assertTrue(any(not r.ok for r in run.receipts))

    def test_claiming_submission_does_not_count_as_delivering(self):
        run = Run("speech-only", load(DEFAULT_SEED), EventLog())
        receipt = submit(run.world, run.log, "chen_mo", "speak", {"text": "说明、方案和代签记录我全交了。"})
        self.assertTrue(receipt.ok)
        result = summary(run)
        self.assertFalse(result["本人情况说明已交"])
        self.assertFalse(result["代签核实记录已交"])
        self.assertFalse(result["方案及修订记录已交"])

    def test_calendar_only_provides_institutional_effects_and_registered_references(self):
        seed = yaml.safe_load(DEFAULT_SEED.read_text(encoding="utf-8"))
        self.assertEqual(check_destiny(seed, "campus"), [])
        self.assertEqual(check_imperatives(seed, "campus"), [])
        ids = {r["id"] for section in ("places", "people", "objects") for r in seed[section]}
        self.assertGreaterEqual(len(seed["people"]), 8)
        for row in seed["schedule"]:
            self.assertIn(row["effect"]["kind"], {"open", "close", "post", "deliver"})
            for key in ("item", "place"):
                if key in row["effect"]:
                    self.assertIn(row["effect"][key], ids)
        for row in seed["people"]:
            self.assertTrue(set(row.get("knows", [])) <= ids)
            self.assertTrue({b["about"] for b in row.get("believes", [])} <= ids)

    def test_all_closures_before_the_last_service_day_have_an_opening(self):
        seed = yaml.safe_load(DEFAULT_SEED.read_text(encoding="utf-8"))
        for row in seed["schedule"]:
            if row["effect"]["kind"] != "close" or row["at"] >= 16860:
                continue
            self.assertTrue(any(r["at"] > row["at"] and r["effect"]["kind"] == "open"
                                and r["effect"]["place"] == row["effect"]["place"]
                                for r in seed["schedule"]))


if __name__ == "__main__":
    unittest.main()
