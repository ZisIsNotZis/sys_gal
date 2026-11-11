"""私人立场只能由自己的可见依据产生，跨日保留而不冒充事实。"""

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
from engine.surface import block, judgments, recent, render_block
from stories.s2_borrow_note.scenario import DEFAULT_SEED


class SubjectiveContinuityTests(unittest.TestCase):
    def setUp(self):
        self.world = load(DEFAULT_SEED)
        self.log = EventLog()
        self.source = self.world.beliefs["jia"][0][1]
        self.statement = "我愿意先听乙解释，但还不准备改原借条。"

    def reflect(self, **overrides):
        args = {"statement": self.statement, "source": self.source}
        args.update(overrides)
        return submit(self.world, self.log, "jia", "reflect", args)

    def test_private_judgment_never_changes_facts_or_other_minds(self):
        before = copy.deepcopy(checkpoint.snapshot_world(self.world))
        receipt = self.reflect()
        self.assertTrue(receipt.ok, receipt.reason)
        after = checkpoint.snapshot_world(self.world)
        before["memory"]["jia"] = after["memory"]["jia"]
        self.assertEqual(before, after)
        self.assertEqual({a["op"] for a in receipt.event.atoms}, {"remember"})
        self.assertEqual({a["e"] for a in receipt.event.atoms}, {"jia"})
        self.assertNotIn(self.statement, render_block(block(self.world, "yi")))
        self.assertNotIn(self.statement, render_block(block(self.world, "bing")))

    def test_statement_is_labeled_subjective_and_not_known_fact(self):
        self.assertTrue(self.reflect().ok)
        ctx = block(self.world, "jia")
        self.assertNotIn(self.statement, " ".join(ctx["beliefs"]))
        self.assertNotIn(self.statement, " ".join(recent(self.world, "jia")))
        self.assertIn(self.statement, " ".join(ctx["judgments"]))
        self.assertIn(self.source, " ".join(ctx["judgments"]))
        self.assertIn("【你自己的判断（可能错）】", render_block(ctx))

    def test_exact_own_perception_is_valid_evidence(self):
        receipt = submit(self.world, self.log, "yi", "speak", {"text": "我现在还不了。"})
        self.assertTrue(receipt.ok)
        source = self.world.memory["jia"][-1][1]
        self.assertTrue(self.reflect(source=source).ok)

    def test_fabricated_source_and_event_ids_do_not_write_anything(self):
        for source in ("event:1", "乙答应了立即还钱。", self.source + "（已证实）"):
            with self.subTest(source=source):
                before = self.world.digest()
                receipt = self.reflect(source=source)
                self.assertFalse(receipt.ok)
                self.assertEqual(before, self.world.digest())
                self.assertFalse(self.log.events[-1].atoms)

    def test_another_persons_private_belief_cannot_be_cited(self):
        self.assertFalse(self.reflect(source=self.world.beliefs["yi"][0][1]).ok)

    def test_a_previous_judgment_cannot_launder_itself_into_evidence(self):
        self.assertTrue(self.reflect().ok)
        own_judgment_record = self.world.memory["jia"][-1][1]
        before = self.world.digest()
        self.assertFalse(self.reflect(source=own_judgment_record).ok)
        self.assertFalse(self.reflect(source=self.statement).ok)
        self.assertEqual(before, self.world.digest())

    def test_invalid_or_long_statements_do_not_mutate(self):
        for statement in (None, {}, "", " ", "a" * 161, "一行\n另一行"):
            with self.subTest(statement=statement):
                before = self.world.digest()
                self.assertFalse(self.reflect(statement=statement).ok)
                self.assertEqual(before, self.world.digest())

    def test_next_day_checkpoint_resume_and_replay_preserve_subjective_history(self):
        self.assertTrue(self.reflect().ok)
        advance_to(self.world, self.log, 1440 + 600)
        payload = json.loads(json.dumps(checkpoint.snapshot(self.world, self.log)))
        restored, restored_log = checkpoint.restore(payload)
        self.assertEqual(block(self.world, "jia"), block(restored, "jia"))
        self.assertIn("2026-03-17", block(restored, "jia")["glance"]["time"])
        self.assertIn(self.statement, " ".join(judgments(restored, "jia")))
        updated = {"statement": "我仍然愿意听解释，但今天需要明确的安排。", "source": self.source}
        self.assertTrue(submit(self.world, self.log, "jia", "reflect", dict(updated)).ok)
        self.assertTrue(submit(restored, restored_log, "jia", "reflect", dict(updated)).ok)
        self.assertEqual(dump_log(self.log), dump_log(restored_log))
        self.assertEqual(self.world.digest(), restored.digest())
        replayed = replay(lambda: load(DEFAULT_SEED), restored_log)
        self.assertEqual(self.world.digest(), replayed.digest())
        self.assertEqual(judgments(self.world, "jia"), judgments(replayed, "jia"))

    def test_no_automatic_relationship_change_without_a_choice(self):
        advance_to(self.world, self.log, 1440 + 600)
        self.assertEqual(judgments(self.world, "jia"), [])

    def test_tool_explains_privacy_evidence_and_short_statement(self):
        tool = next(t["function"] for t in tool_specs() if t["function"]["name"] == "reflect")
        self.assertEqual(tool["parameters"]["required"], ["statement", "source"])
        self.assertIn("思维过程", tool["description"])
        self.assertIn("可能错", tool["description"])


if __name__ == "__main__":
    unittest.main()
