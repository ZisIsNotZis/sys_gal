"""Exact partial evidence may support a private attitude, never a new fact."""
import copy
import json
import unittest

import library  # noqa: F401
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, dump_log, replay
from engine.rules import submit
from engine.seed import build
from engine.surface import judgment_record, clock_label


FRAGMENT = "我只确认这份纸的现状。"
ORIGINAL = "我只确认这份纸的现状。昨天是谁动过，我没有亲眼看见。"


def seed():
    return {"date": "2026-03-16", "start_clock": 600,
            "places": [{"id": "room", "name": "屋内"}],
            "people": [{"id": p, "name": name, "parent": "room",
                        "knows": ["a", "b", "c", "paper"],
                        **({"believes": [{"about": "paper", "says":
                             "我原先相信这张纸没有改过，但我愿意先看原件。"}]}
                           if p == "a" else {})}
                       for p, name in (("a", "甲"), ("b", "乙"), ("c", "丙"))],
            "objects": [{"id": "paper", "name": "纸", "parent": "room",
                         "state": {"marks": [{"text": ORIGINAL, "ink": "printed",
                                               "style": "printed"}]}}]}


class ReflectionFragmentTests(unittest.TestCase):
    def setUp(self):
        self.world, self.log = build(seed()), EventLog()

    def reflect(self, source, actor="a"):
        return submit(self.world, self.log, actor, "reflect",
                      {"statement": "我先保留意见，再看原件。", "source": source})

    def reject_without_mutation(self, source, actor="a"):
        before = self.world.digest()
        result = self.reflect(source, actor)
        self.assertFalse(result.ok)
        self.assertEqual(self.world.digest(), before)
        self.assertEqual(result.event.atoms, ())
        return result

    def test_read_fragment_keeps_full_original_and_time_then_replays_and_resumes(self):
        self.assertTrue(submit(self.world, self.log, "a", "read", {"target": "paper"}).ok)
        at, original = self.world.memory["a"][-1]
        before = copy.deepcopy(snapshot(self.world, self.log))
        self.assertTrue(self.reflect(FRAGMENT).ok)
        record = judgment_record(self.world.memory["a"][-1][1])
        self.assertEqual(record["source"], f"{clock_label(at, self.world.date)} {original}")
        self.assertIn("昨天是谁动过", record["source"])
        resumed, log = restore(json.loads(json.dumps(before)))
        self.assertTrue(submit(resumed, log, "a", "reflect", {
            "statement": "我先保留意见，再看原件。", "source": FRAGMENT}).ok)
        self.assertEqual(dump_log(log), dump_log(self.log))
        self.assertEqual(resumed.digest(), self.world.digest())
        self.assertEqual(replay(lambda: build(seed()), self.log).digest(), self.world.digest())
        self.assertFalse(any(judgment_record(t) for _at, t in self.world.memory["b"]))

    def test_unique_heard_fragment_and_initial_belief_fragment_are_accepted(self):
        submit(self.world, self.log, "b", "speak", {"to": "a", "text": ORIGINAL})
        original = self.world.memory["a"][-1][1]
        self.assertTrue(self.reflect(FRAGMENT).ok)
        self.assertIn(original, judgment_record(self.world.memory["a"][-1][1])["source"])
        belief = self.world.beliefs["a"][0][1]
        self.assertTrue(self.reflect("我原先相信这张纸没有改过").ok)
        self.assertEqual(judgment_record(self.world.memory["a"][-1][1])["source"], belief)

    def test_different_speakers_and_different_originals_are_ambiguous(self):
        for speaker, text in (("b", ORIGINAL), ("c", ORIGINAL),
                              ("b", FRAGMENT + "但我愿意再查一遍。")):
            submit(self.world, self.log, speaker, "speak", {"to": "a", "text": text})
        result = self.reject_without_mutation(FRAGMENT)
        self.assertIn("多条", result.reason)
        self.assertEqual(len(result.hints), 3)
        for hint in result.hints:
            self.assertTrue(any(text in hint for _at, text in self.world.memory["a"]))
        # An exact full delivered original identifies the speaker and context.
        exact = next(text for _at, text in self.world.memory["a"] if text.startswith("乙"))
        self.assertTrue(self.reflect(exact).ok)

    def test_known_speaker_repeats_keep_latest_full_original_without_extra_format_gate(self):
        for _ in range(2):
            submit(self.world, self.log, "b", "speak", {"to": "a", "text": ORIGINAL})
        at, original = self.world.memory["a"][-1]
        canonical = f"{clock_label(at, self.world.date)} {original}"
        self.assertTrue(self.reflect(FRAGMENT).ok)
        self.assertEqual(judgment_record(self.world.memory["a"][-1][1])["source"], canonical)

    def test_two_unknown_speakers_with_identical_rendered_words_remain_ambiguous(self):
        self.world.knowledge["a"] = ["paper"]
        for speaker in ("b", "c"):
            submit(self.world, self.log, speaker, "speak", {"to": "a", "text": ORIGINAL})
        words = [text for _at, text in self.world.memory["a"] if ORIGINAL in text]
        self.assertEqual(len(words), 2)
        self.assertEqual(words[0], words[1])
        self.assertEqual(len(self.reject_without_mutation(FRAGMENT).hints), 2)

    def test_existing_whole_quote_path_still_accepts_repeated_words(self):
        for speaker in ("b", "c"):
            submit(self.world, self.log, speaker, "speak", {"to": "a", "text": ORIGINAL})
        self.assertTrue(self.reflect(ORIGINAL).ok)

    def test_one_outer_quote_pair_does_not_change_the_exact_fragment(self):
        submit(self.world, self.log, "a", "read", {"target": "paper"})
        self.assertTrue(self.reflect("「" + FRAGMENT + "」").ok)

    def test_unheard_private_quote_short_anchor_paraphrase_and_splice_are_rejected(self):
        submit(self.world, self.log, "b", "speak", {"to": "c", "text": ORIGINAL})
        self.reject_without_mutation(FRAGMENT)
        submit(self.world, self.log, "a", "read", {"target": "paper"})
        for source in ("这份纸的现状", "我只核实这份纸的现状。",
                       "我只确认昨天是谁动过", "event:1"):
            with self.subTest(source=source):
                self.reject_without_mutation(source)

    def test_judgment_and_recall_output_cannot_launder_a_new_source(self):
        submit(self.world, self.log, "a", "read", {"target": "paper"})
        self.assertTrue(self.reflect(FRAGMENT).ok)
        self.reject_without_mutation("我先保留意见，再看原件。")
        self.reject_without_mutation(self.world.memory["a"][-1][1])
        result = submit(self.world, self.log, "a", "recall", {"query": "纸"})
        self.assertTrue(result.ok)
        self.reject_without_mutation(result.texts[0])
        self.reject_without_mutation("这里只返回原文，不补全缺失")


if __name__ == "__main__":
    unittest.main()
