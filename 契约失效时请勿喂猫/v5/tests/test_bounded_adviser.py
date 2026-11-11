"""有限咨询原型的契约、私密边界、额度及可重放性。"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import library  # noqa: F401
from engine import checkpoint
from engine.events import EventLog, dump_log, replay
from engine.render import describe, pairing_report
from engine.resolve import in_sight, known_but_unseen, nameable, resolve, visible
from engine.rules import REGISTRY, submit
from engine.seed import build
from engine.surface import block, render_block


def seed():
    return {
        "story": "bounded-consultation-probe", "date": "2026-03-16", "start_clock": 600,
        "places": [{"id": "room", "name": "值班室"}],
        "people": [
            {"id": "owner", "parent": "room", "name": "值班人",
             "knows": ["room", "other", "adviser", "rules"]},
            {"id": "other", "parent": "room", "name": "访客",
             "knows": ["room", "owner", "adviser", "rules", "inside"]},
        ],
        "objects": [
            {"id": "adviser", "name": "私人规则终端", "parent": "owner",
             "prose": "一枚无声的薄片", "state": {
                 "private_to": "owner", "adviser_for": "owner", "consult_quota": 2,
                 "adviser_answers": [{"question": "窗口何时受理？", "answer": "窗口每天九点受理。",
                                      "source": "rules"}]}},
            {"id": "rules", "name": "受理章程", "parent": "room",
             "state": {"marks": [{"text": "窗口每天九点受理。", "ink": "printed", "style": "printed"}]}},
            {"id": "inside", "name": "内部咨询卡", "parent": "adviser"},
        ],
    }


class BoundedAdviserTests(unittest.TestCase):
    def setUp(self):
        self.initial = seed()
        self.world = build(self.initial)
        self.log = EventLog()

    def consult(self, actor="owner", question="窗口何时受理？", **extra):
        return submit(self.world, self.log, actor, "consult",
                      {"target": "私人规则终端", "question": question, **extra})

    def test_binding_and_answer_table_never_leak_through_glance_or_description(self):
        owner_view = render_block(block(self.world, "owner"))
        other_view = render_block(block(self.world, "other"))
        self.assertIn("私人规则终端", owner_view)
        for text in (owner_view, other_view, describe(self.world, "adviser", "owner", detail=True),
                     describe(self.world, "adviser", "other", detail=True)):
            self.assertNotIn("窗口每天九点", text)
            self.assertNotIn("adviser_for", text)
            self.assertNotIn("consult_quota", text)
            self.assertNotIn("adviser_answers", text)
        self.assertNotIn("私人规则终端", other_view)
        self.assertNotIn("内部咨询卡", other_view)
        self.assertEqual(pairing_report({"private_to", "adviser_for", "consult_quota", "adviser_answers"}), [])

    def test_private_subtree_is_not_visible_or_nameable_even_if_previously_known(self):
        for eid in ("adviser", "inside"):
            self.assertNotIn(eid, visible(self.world, "other"))
            self.assertFalse(in_sight(self.world, "other", eid))
            self.assertFalse(nameable(self.world, "other", eid))
            self.assertFalse(resolve(self.world, "other", eid))
            self.assertEqual(known_but_unseen(self.world, "other", eid), [])

    def test_private_place_cannot_bypass_visibility_through_door_fallback(self):
        self.world.entities["adviser"] = type(self.world.entities["adviser"])(
            id="adviser", name="私人规则终端", kind="place")
        self.world.parent["adviser"] = "room"
        self.assertFalse(nameable(self.world, "other", "adviser"))
        self.assertFalse(resolve(self.world, "other", "adviser"))

    def test_non_owner_and_guessed_ids_are_rejected_without_using_quota(self):
        for target in ("adviser", "私人规则终端", "inside", "made-up-id"):
            before = self.world.digest()
            receipt = submit(self.world, self.log, "other", "consult",
                             {"target": target, "question": "窗口何时受理？"})
            self.assertFalse(receipt.ok)
            self.assertEqual(self.world.digest(), before)
            self.assertNotIn("窗口每天九点", str(receipt.texts))
        self.assertEqual(self.world.get("adviser", "consult_quota"), 2)

    def test_exact_known_whitelist_answer_is_private_and_decrements_only_quota(self):
        before = copy.deepcopy(checkpoint.snapshot_world(self.world))
        receipt = self.consult()
        self.assertTrue(receipt.ok, receipt.reason)
        self.assertIn("窗口每天九点受理。", receipt.texts[0])
        after = checkpoint.snapshot_world(self.world)
        before["memory"]["owner"] = after["memory"]["owner"]
        before["state"]["adviser"]["consult_quota"] = 1
        self.assertEqual(before, after)
        self.assertEqual({a["op"] for a in receipt.event.atoms}, {"set", "remember"})
        self.assertEqual([a for a in receipt.event.atoms if a["op"] == "set"],
                         [{"op": "set", "e": "adviser", "k": "consult_quota", "v": 1}])
        self.assertEqual({a["e"] for a in receipt.event.atoms if a["op"] == "remember"}, {"owner"})

    def test_unknown_question_signature_and_romance_requests_are_honestly_refused(self):
        for question in ("谁在通知书上签字？", "谁爱我？", "窗口何时受理", "请推理窗口何时受理？"):
            with self.subTest(question=question):
                before = self.world.digest()
                receipt = self.consult(question=question)
                self.assertFalse(receipt.ok)
                self.assertIn("不知道", receipt.reason)
                self.assertEqual(self.world.digest(), before)
                self.assertEqual(self.world.get("adviser", "consult_quota"), 2)

    def test_quota_exhaustion_and_unknown_query_never_make_quota_negative(self):
        self.assertTrue(self.consult().ok)
        self.assertTrue(self.consult().ok)
        self.assertFalse(self.consult().ok)
        self.assertIn("不扣额度", self.consult(question="不在约定中").reason)
        self.assertEqual(self.world.get("adviser", "consult_quota"), 0)

    def test_both_adviser_and_answer_source_must_be_known_to_the_bound_person(self):
        for omitted in ("adviser", "rules"):
            with self.subTest(omitted=omitted):
                self.world = build(self.initial)
                self.world.knowledge["owner"].remove(omitted)
                before = self.world.digest()
                self.assertFalse(self.consult().ok)
                self.assertEqual(self.world.digest(), before)

    def test_source_hidden_by_another_binding_is_not_a_knowledge_loophole(self):
        self.world.set_state("rules", "private_to", "other")
        self.assertFalse(self.consult().ok)
        self.assertEqual(self.world.get("adviser", "consult_quota"), 2)

    def test_runtime_answers_cannot_be_forged_by_extra_arguments(self):
        before = self.world.digest()
        self.assertFalse(self.consult(answer="是访客签的", effects="make_love").ok)
        self.assertEqual(self.world.digest(), before)

    def test_invalid_contracts_and_forged_table_fields_fail_closed(self):
        mutations = [
            {"private_to": ["owner"]}, {"adviser_for": "other"},
            {"consult_quota": -1}, {"consult_quota": True}, {"consult_quota": 1000},
            {"adviser_answers": {"窗口何时受理？": "九点"}},
            {"adviser_answers": [{"question": "窗口何时受理？", "answer": "九点", "source": "rules", "effect": "reveal"}]},
            {"adviser_answers": [{"question": "窗口何时受理？", "answer": "九点", "source": "unknown-source"}]},
            {"adviser_answers": [{"question": "窗口何时受理？", "answer": "九点", "source": "rules"}] * 2},
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                self.world = build(self.initial)
                self.world.state["adviser"].update(mutation)
                before = self.world.digest()
                self.assertFalse(self.consult().ok)
                self.assertEqual(self.world.digest(), before)

    def test_seed_whitelist_controls_answer_not_a_hidden_truth_lookup(self):
        first = self.consult().texts
        alternate = copy.deepcopy(self.initial)
        alternate["objects"][0]["state"]["adviser_answers"][0]["answer"] = "今日窗口暂不受理。"
        self.world = build(alternate)
        second = self.consult().texts
        self.assertNotEqual(first, second)
        self.assertIn("今日窗口暂不受理。", second[0])
        self.assertIn("窗口每天九点受理。", self.world.get("rules", "marks")[0]["text"])
        # It returns the declared answer, not a semantic scan of the public record.

    def test_answer_is_plain_text_never_executable_code(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "not-executed"
            code = f"__import__('pathlib').Path({str(marker)!r}).write_text('bad')"
            self.world.state["adviser"]["adviser_answers"][0]["answer"] = code
            receipt = self.consult()
            self.assertTrue(receipt.ok)
            self.assertIn(code, receipt.texts[0])
            self.assertFalse(marker.exists())
            self.assertTrue(all(a["op"] in {"set", "remember"} for a in receipt.event.atoms))

    def test_checkpoint_restore_continue_and_replay_preserve_quota_and_private_answers(self):
        self.assertTrue(self.consult().ok)
        restored, restored_log = checkpoint.restore(json.loads(json.dumps(checkpoint.snapshot(self.world, self.log))))
        continued = submit(restored, restored_log, "owner", "consult",
                           {"target": "私人规则终端", "question": "窗口何时受理？"})
        uninterrupted = self.consult()
        self.assertEqual(continued.texts, uninterrupted.texts)
        self.assertEqual(dump_log(restored_log), dump_log(self.log))
        self.assertEqual(restored.digest(), self.world.digest())
        self.assertEqual(replay(lambda: build(self.initial), restored_log).digest(), restored.digest())

    def test_declared_second_use_is_not_misrepresented_as_a_run(self):
        self.assertEqual(REGISTRY["consult"].used_by, ("s7_campus_12d", "s6_parcel_station"))
        self.assertNotIn("好感", REGISTRY["consult"].doc)


if __name__ == "__main__":
    unittest.main()
