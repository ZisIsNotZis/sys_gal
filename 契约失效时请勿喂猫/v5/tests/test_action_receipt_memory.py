"""动作回执是本人当时收到的历史，不是当前世界或结清判定。"""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.core import apply_atom
from engine.events import Event, EventLog, replay
from engine.seed import build
from engine.surface import action_receipts, block, render_block


def world():
    return build({"story": "receipts", "date": "2026-06-01", "start_clock": 0,
                  "places": [{"id": "room", "name": "屋内"}],
                  "people": [{"id": x, "name": x, "parent": "room"} for x in ("a", "b")],
                  "objects": [{"id": "cash", "name": "纸币", "parent": "a"},
                              {"id": "book", "name": "账册", "parent": "room"}]})


class ActionReceiptMemoryTests(unittest.TestCase):
    def setUp(self):
        self.w, self.log = world(), EventLog()

    def add(self, actor="a", kind="intent", what="place", atoms=None):
        atoms = atoms or []
        for atom in atoms:
            apply_atom(self.w, atom)
        self.log.append(Event(len(self.log) + 1, 1, kind, actor, what, tuple(atoms)))

    def receipt(self, text, at=12, actor="a"):
        return {"op": "remember", "e": actor, "at": at, "v": text}

    def place(self):
        self.add(atoms=[{"op": "move", "e": "cash", "to": "book"},
                        self.receipt("你把纸币放进了账册里。")])

    def test_old_receipt_survives_noise_and_uses_perception_time(self):
        self.place()
        for i in range(15):
            self.add(actor="b", what="speak", atoms=[self.receipt(f"噪声{i}", 30+i)])
        before = self.w.digest()
        ctx = block(self.w, "a", log=self.log)
        self.assertNotIn("你把纸币", " ".join(ctx["recent"]))
        self.assertEqual(ctx["action_receipts"], ["2026-06-01 00:12 你把纸币放进了账册里。"])
        self.assertNotIn("action_receipts", block(self.w, "b", log=self.log))
        self.assertEqual(before, self.w.digest())

    def test_own_later_take_replaces_place_but_unseen_other_move_does_not(self):
        self.place()
        self.add(actor="b", atoms=[{"op": "move", "e": "cash", "to": "b"},
                                  self.receipt("你拿走了纸币。", actor="b")])
        self.assertIn("放进", " ".join(action_receipts(self.w, self.log, "a")))
        self.assertNotIn("拿走", " ".join(action_receipts(self.w, self.log, "a")))
        self.add(what="take", atoms=[{"op": "move", "e": "cash", "to": "a"},
                                    self.receipt("你取回了纸币。", 50)])
        self.assertEqual(action_receipts(self.w, self.log, "a"), ["2026-06-01 00:50 你取回了纸币。"])

    def test_refused_interrupted_speech_and_unacknowledged_changes_excluded(self):
        for kind in ("refused", "interrupted", "failed"):
            self.add(kind=kind, atoms=[{"op": "set", "e": "book", "k": "marked", "v": True},
                                      self.receipt("未做成")])
        self.add(what="speak", atoms=[self.receipt("你低声说了私话。")])
        self.add(atoms=[{"op": "set", "e": "book", "k": "marked", "v": False}])
        self.assertEqual(action_receipts(self.w, self.log, "a"), [])

    def test_consult_is_literal_not_inferred_and_composite_event_deduplicates(self):
        text = "私人咨询答复：「台账记载22:05；这是记录原文，不是导出差异原因。」"
        self.add(what="consult", atoms=[{"op": "set", "e": "book", "k": "quota", "v": 0},
                                       {"op": "set", "e": "cash", "k": "marked", "v": True},
                                       self.receipt(text)])
        rows = action_receipts(self.w, self.log, "a")
        self.assertEqual(rows, ["2026-06-01 00:12 " + text])
        rendered = render_block(block(self.w, "a", log=self.log))
        self.assertIn("不代表当前状态或事项结清", rendered)
        self.assertNotIn("quota", rendered)
        self.assertNotIn("谁喜欢谁", rendered)

    def test_actual_user_matches_block_and_old_log_prefix_restore(self):
        self.place()
        saved = EventLog.from_json(copy.deepcopy(self.log.to_json()))
        restored = replay(world, saved)
        self.assertEqual(block(restored, "a", log=saved), block(self.w, "a", log=self.log))
        turn = agent_turn(restored, saved, "a", MockProvider([Decision("wait", {})]), {})
        self.assertEqual(turn.context["turn"], render_block(turn.context["block"]))
        self.assertEqual(turn.context["request_messages"][-1]["content"], turn.context["turn"])
        self.assertIn("你把纸币放进", turn.context["turn"])

    def test_latest_entity_selection_is_bounded_to_32_events(self):
        for i in range(40):
            # Selection depends only on recorded own receipts, not current entities.
            self.log.append(Event(i+1, i, "intent", "a", "set", (
                {"op": "set", "e": f"internal{i}", "k": "x", "v": True},
                self.receipt(f"回执{i}", i))))
        rows = action_receipts(self.w, self.log, "a")
        self.assertEqual(len(rows), 32)
        self.assertTrue(rows[0].endswith("回执8"))
        self.assertNotIn("internal", " ".join(rows))


if __name__ == "__main__":
    unittest.main()
