"""动作回执是本人当时收到的历史，不是当前世界或结清判定。"""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.core import Entity, apply_atom
from engine.rules import submit
from engine.checkpoint import snapshot, restore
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

    def test_written_content_survives_later_give_place_and_unrelated_state(self):
        self.add(what='write', atoms=[{'op': 'set', 'e': 'book', 'k': 'marks',
                                      'v': [{'text': '本人写下的第一行', 'ink': 'ink'}]},
                                     self.receipt('你写下了第一行。', 10)])
        self.add(what='give', atoms=[{'op': 'move', 'e': 'book', 'to': 'b'},
                                    self.receipt('你把账册交给了b。', 11)])
        self.add(what='place', atoms=[{'op': 'move', 'e': 'book', 'to': 'room'},
                                     self.receipt('你把账册放在屋内。', 12)])
        self.add(what='open', atoms=[{'op': 'set', 'e': 'book', 'k': 'closed', 'v': False},
                                    self.receipt('你打开了账册。', 13)])
        rows = action_receipts(self.w, self.log, 'a')
        self.assertEqual(rows, ['2026-06-01 00:10 你写下了第一行。',
                                '2026-06-01 00:12 你把账册放在屋内。',
                                '2026-06-01 00:13 你打开了账册。'])

    def test_actual_write_give_return_place_keeps_literal_write_not_recognize(self):
        self.w.add(Entity('pen', 'object', '笔'), parent='a',
                   state={'portable': True, 'implement': 'ink'})
        self.w.set_state('a', 'hand', 'a_hand')
        self.w.set_state('book', 'accepts', ['ink'])
        self.w.set_state('book', 'portable', True)
        self.w.knowledge['a'].append('b')
        self.w.knowledge['b'].append('a')
        def act(actor, verb, **args):
            receipt = submit(self.w, self.log, actor, verb, args, effects=library.EFFECTS)
            self.assertTrue(receipt.ok, receipt.reason)
            return receipt
        act('a', 'take', target='账册')
        written = act('a', 'write', target='账册', text='本人亲手写下的记录')
        observed = act('a', 'recognize', target='账册')
        act('a', 'give', target='账册', to='b')
        act('b', 'give', target='账册', to='a')
        act('a', 'place', target='账册', to='屋内')
        rows = action_receipts(self.w, self.log, 'a')
        self.assertTrue(any(written.texts[0] in row for row in rows))
        self.assertFalse(any(observed.texts[0] in row for row in rows))
        before = copy.deepcopy(snapshot(self.w, self.log))
        actual = agent_turn(self.w, self.log, 'a', MockProvider([Decision('wait', {})]), {})
        self.assertIn(written.texts[0], actual.context['request_messages'][-1]['content'])
        self.assertEqual(actual.context['request_messages'][-1]['content'], render_block(actual.context['block']))
        self.assertEqual(snapshot(self.w, self.log)['events'][:len(before['events'])], before['events'])

    def test_category_comes_from_marks_atoms_not_action_name_or_language(self):
        self.add(what='write', atoms=[{'op': 'set', 'e': 'book', 'k': 'marks', 'v': []},
                                     self.receipt('你写了旧行。', 10)])
        # The latest marks mutation replaces earlier content even under another
        # action name; a misleading "write" name without marks does not.
        self.add(what='unknown_edit', atoms=[{'op': 'unset', 'e': 'book', 'k': 'marks'},
                                            self.receipt('你擦去了那行。', 11)])
        self.add(what='write', atoms=[{'op': 'move', 'e': 'book', 'to': 'room'},
                                     self.receipt('你只是移了账册，并没有写字。', 12)])
        rows = action_receipts(self.w, self.log, 'a')
        self.assertNotIn('你写了旧行', ' '.join(rows))
        self.assertTrue(any('擦去了' in row for row in rows))
        self.assertEqual(len(rows), 2)

    def test_copy_creation_content_and_compound_event_deduplicate_globally(self):
        self.add(what='copy', atoms=[{'op': 'create', 'e': {'id': 'copy', 'kind': 'object', 'name': '抄件'},
                                     'to': 'a', 'state': {'marks': [{'text': '历史抄文'}]}},
                                    {'op': 'set', 'e': 'copy', 'k': 'imprint', 'v': True},
                                    self.receipt('你复写了一张抄件。', 10)])
        self.add(what='place', atoms=[{'op': 'move', 'e': 'copy', 'to': 'room'},
                                     self.receipt('你放下了抄件。', 11)])
        rows = action_receipts(self.w, self.log, 'a')
        self.assertEqual(sum('你复写了一张' in row for row in rows), 1)
        self.assertEqual(len(rows), 2)
        self.add(what='sign', atoms=[{'op': 'set', 'e': 'copy', 'k': 'marks', 'v': []},
                                    {'op': 'move', 'e': 'copy', 'to': 'a'},
                                    {'op': 'set', 'e': 'copy', 'k': 'imprint', 'v': False},
                                    self.receipt('一次复合动作的原回执。', 12)])
        self.assertEqual(action_receipts(self.w, self.log, 'a'),
                         ['2026-06-01 00:12 一次复合动作的原回执。'])

    def test_private_other_writing_recognition_and_current_truth_are_not_added(self):
        self.add(what='write', atoms=[{'op': 'set', 'e': 'book', 'k': 'marks', 'v': []},
                                     self.receipt('你写下了自己的私人记录。', 10)])
        self.add(actor='b', what='write', atoms=[{'op': 'set', 'e': 'book', 'k': 'marks',
                                                 'v': [{'text': '另一人的隐秘改写'}]},
                                                self.receipt('另一人的隐秘回执', actor='b')])
        self.add(what='recognize', atoms=[self.receipt('有一笔像是某人的字。', 11)])
        self.assertEqual(action_receipts(self.w, self.log, 'a'),
                         ['2026-06-01 00:10 你写下了自己的私人记录。'])
        self.assertEqual(action_receipts(self.w, self.log, 'b'),
                         ['2026-06-01 00:12 另一人的隐秘回执'])
        self.w.state['book']['marks'] = [{'text': '当前真相不该被查询'}]
        self.assertNotIn('当前真相', ' '.join(action_receipts(self.w, self.log, 'a')))

    def test_categories_share_32_event_limit_and_old_checkpoint_stays_unchanged(self):
        for i in range(20):
            for op in ('set', 'move'):
                atom = ({'op': 'set', 'e': f'old{i}', 'k': 'marks', 'v': []} if op == 'set'
                        else {'op': 'move', 'e': f'old{i}', 'to': 'room'})
                self.log.append(Event(len(self.log)+1, i, 'intent', 'a', 'historical',
                                      (atom, self.receipt(f'{op}-{i}', len(self.log)))))
        rows = action_receipts(self.w, self.log, 'a')
        self.assertEqual(len(rows), 32)
        self.assertTrue(rows[0].endswith('set-4'))
        saved = snapshot(self.w, self.log)
        restored, log = restore(copy.deepcopy(saved))
        before = copy.deepcopy(snapshot(restored, log))
        self.assertEqual(action_receipts(restored, log, 'a'), rows)
        self.assertEqual(snapshot(restored, log), before)


if __name__ == "__main__":
    unittest.main()
