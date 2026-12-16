"""主动回想只来自本人的旧经历，不把回想回执递归当成新见证。"""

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
from engine.rules import advance_to, submit
from engine.seed import load
from engine.surface import JUDGMENT_PREFIX, recent
from library.recollection import MAX_MATCHES, RECOLLECTION_PREFIX
from stories.s2_borrow_note.scenario import DEFAULT_SEED


class PrivateRecollectionTests(unittest.TestCase):
    def setUp(self):
        self.world = load(DEFAULT_SEED)
        self.log = EventLog()

    def recall(self, query, actor="jia"):
        return submit(self.world, self.log, actor, "recall", {"query": query})

    def test_opening_is_searchable_only_by_its_owner(self):
        seed = Path(__file__).resolve().parents[1] / "experiments" / "courtyard_leak.yml"
        self.world = load(seed)
        first = self.recall("答应", "chen_mo").texts
        self.assertIn("另一处还在滴水", first[0])
        self.assertIn("开局经历", first[0])
        self.assertIn(str(self.world.date), first[0])
        self.assertEqual(first, self.recall("答应", "chen_mo").texts)
        for other in ("chen_mother", "tang_xiaolan"):
            self.assertIn("没有匹配", self.recall("滴水", other).texts[0])

    def test_own_old_perception_is_retrieved_with_original_time(self):
        self.world.memory["jia"].append([1171, "乙说：明早我会回来核对。"])
        for i in range(10):
            self.world.memory["jia"].append([1172 + i, f"别的事{i}"])
        self.assertNotIn("核对", " ".join(recent(self.world, "jia")))
        advance_to(self.world, self.log, 1440 + 600)
        receipt = self.recall("核对")
        self.assertTrue(receipt.ok)
        text = receipt.texts[0]
        self.assertIn("2026-03-16 19:31", text)
        self.assertIn("乙说：明早我会回来核对。", text)
        self.assertIn("不代表现在的事实", text)
        self.assertNotIn("2026-03-17", text)

    def test_other_private_memory_and_belief_never_leak(self):
        self.world.memory["yi"].append([1171, "秘密：我把钥匙藏起来了。"])
        self.world.beliefs["yi"].append(["iou", "秘密：我认得签字的人。"])
        receipt = self.recall("秘密")
        self.assertIn("没有匹配", receipt.texts[0])
        self.assertNotIn("藏起来", receipt.texts[0])
        self.assertNotIn("签字的人", receipt.texts[0])

    def test_initial_belief_is_labeled_as_belief_without_invented_time(self):
        receipt = self.recall("三个月")
        self.assertTrue(receipt.ok)
        self.assertIn("开局原本相信（未记录形成时间）", receipt.texts[0])
        self.assertIn(self.world.beliefs["jia"][0][1], receipt.texts[0])

    def test_no_match_is_honest_and_does_not_create_one_next_time(self):
        first = self.recall("不存在的见证")
        second = self.recall("不存在的见证")
        self.assertEqual(first.texts, second.texts)
        self.assertIn("没有匹配", first.texts[0])

    def test_repeated_retrieval_does_not_duplicate_or_amplify_sources(self):
        source = "乙说：我愿意留下来核对。"
        self.world.memory["jia"].append([1172, source])
        first = self.recall("核对")
        for _ in range(12):
            later = self.recall("核对")
            self.assertEqual(first.texts, later.texts)
            self.assertEqual(later.texts[0].count(source), 1)
        # Querying the receipt's own wrapper cannot manufacture a witness.
        self.assertIn("没有匹配", self.recall(RECOLLECTION_PREFIX).texts[0])

    def test_subjective_judgment_is_not_returned_as_an_observation(self):
        row = {"statement": "我怀疑乙在撒谎。", "source": self.world.beliefs["jia"][0][1]}
        self.world.memory["jia"].append([1171, JUDGMENT_PREFIX + json.dumps(row, ensure_ascii=False)])
        text = self.recall("撒谎").texts[0]
        self.assertIn("没有匹配", text)

    def test_result_is_bounded_and_contains_latest_original_matches(self):
        for i in range(15):
            self.world.memory["jia"].append([1171 + i, f"核对条目-{i:02d}"])
        text = self.recall("核对条目").texts[0]
        self.assertEqual(text.count("当时感知："), MAX_MATCHES)
        self.assertNotIn("核对条目-06", text)
        self.assertIn("核对条目-07", text)
        self.assertIn("核对条目-14", text)

    def test_no_fact_clock_other_memory_or_relationship_is_changed(self):
        before = copy.deepcopy(checkpoint.snapshot_world(self.world))
        receipt = self.recall("三个月")
        after = checkpoint.snapshot_world(self.world)
        before["memory"]["jia"] = after["memory"]["jia"]
        self.assertEqual(before, after)
        self.assertEqual({a["op"] for a in receipt.event.atoms}, {"remember"})
        self.assertEqual({a["e"] for a in receipt.event.atoms}, {"jia"})

    def test_next_day_checkpoint_continue_and_replay_are_identical(self):
        submit(self.world, self.log, "yi", "speak", {"text": "明早我会回来核对。"})
        self.assertTrue(self.recall("核对").ok)
        advance_to(self.world, self.log, 1440 + 600)
        restored, restored_log = checkpoint.restore(json.loads(json.dumps(checkpoint.snapshot(self.world, self.log))))
        expected = self.recall("核对")
        actual = submit(restored, restored_log, "jia", "recall", {"query": "核对"})
        self.assertEqual(expected.texts, actual.texts)
        self.assertEqual(dump_log(self.log), dump_log(restored_log))
        self.assertEqual(self.world.digest(), restored.digest())
        replayed = replay(lambda: load(DEFAULT_SEED), restored_log)
        self.assertEqual(replayed.digest(), restored.digest())

    def test_invalid_query_is_rejected_without_world_effect(self):
        for query in (None, "", " ", "x" * 81, "a\nb", {}):
            with self.subTest(query=query):
                before = self.world.digest()
                self.assertFalse(self.recall(query).ok)
                self.assertEqual(before, self.world.digest())

    def test_tool_description_does_not_promise_global_or_current_truth(self):
        tool = next(t["function"] for t in tool_specs() if t["function"]["name"] == "recall")
        self.assertEqual(tool["parameters"]["required"], ["query"])
        self.assertIn("不代表现在事实", tool["description"])


if __name__ == "__main__":
    unittest.main()
