"""A witnessed use-up survives chatter; absent and private observers learn nothing."""
import copy
import unittest

import library
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build
from engine.surface import block, observed_removals, render_block


def seed(private=False, portions=1):
    return {'story': 'observations', 'date': '2026-03-18', 'start_clock': 1080,
            'places': [{'id': 'room', 'name': '屋内'}, {'id': 'away', 'name': '远处'}],
            'people': [{'id': a, 'name': a, 'parent': 'away' if a == 'absent' else 'room'}
                       for a in ('eater', 'witness', 'absent')],
            'objects': [{'id': 'food' + str(n), 'name': '单份' + str(n), 'parent': 'eater',
                         'state': {'portable': True, 'consumable': True,
                                   **({'private_to': 'eater'} if private else {})}}
                        for n in range(portions)]}


class ObservedRemovalMemoryTests(unittest.TestCase):
    def test_empty_inventory_survives_consumption_and_checkpoint_in_actual_request(self):
        data = seed()
        data['people'][0]['identity'] = '你手里有单份0，留作回程食物。'
        w, log = build(data), EventLog()
        history = {}
        first = agent_turn(w, log, 'eater', MockProvider([
            Decision('consume', {'target': '单份0'})]), history)
        self.assertTrue(first.receipt.ok)
        self.assertIn('【手里】单份0', first.context['request_messages'][-1]['content'])
        saved = snapshot(w, log)
        restored, restored_log = restore(copy.deepcopy(saved))
        turn = agent_turn(restored, restored_log, 'eater', MockProvider([
            Decision('wait', {})]), history)
        current = turn.context['request_messages'][-1]['content']
        self.assertIn('【手里】没有可见持有物', current)
        self.assertIn('你手里有单份0，留作回程食物。', current)
        self.assertNotIn('【手里】单份0', current)
        self.assertEqual(snapshot(w, log), saved)
        self.assertEqual(replay(lambda: build(data), log).digest(), w.digest())

    def test_empty_visible_inventory_does_not_disclose_inaccessible_held_object(self):
        w, log = build(seed(private=True)), EventLog()
        w.set_state('food0', 'private_to', 'absent')
        turn = agent_turn(w, log, 'eater', MockProvider([
            Decision('wait', {})]), {})
        current = turn.context['request_messages'][-1]['content']
        self.assertIn('【手里】没有可见持有物', current)
        self.assertNotIn('单份0', current)
        self.assertIn('food0', w.entities)

    def consume(self, w, log, name='单份0'):
        r = submit(w, log, 'eater', 'consume', {'target': name})
        self.assertTrue(r.ok, r.reason)
        return r

    def test_actual_witness_survives_chatter_in_the_real_next_request(self):
        w, log = build(seed()), EventLog()
        self.consume(w, log)
        self.assertTrue(submit(w, log, 'witness', 'speak', {'text': '吃了就好。'}).ok)
        for n in range(12):
            self.assertTrue(submit(w, log, 'eater', 'speak', {'text': '另一句话' + str(n)}).ok)
        before = w.digest()
        old = block(w, 'witness', log=log)
        self.assertNotIn('用尽', ' '.join(old['recent']))
        self.assertNotIn('吃了就好', ' '.join(old['recent']))
        self.assertEqual(before, w.digest())
        turn = agent_turn(w, log, 'witness', MockProvider([Decision('wait', {})]), {})
        actual = turn.context['request_messages'][-1]['content']
        # Direct submit's saved perception is at 18:00; do not invent the
        # later world-clock time or relabel it as a present observation.
        self.assertIn('2026-03-18 18:00 那个人用尽了单份0', actual)
        self.assertIn('当时感知，不代表现在状态', actual)
        self.assertEqual(w.digest(), restore(snapshot(w, log))[0].digest())
        self.assertEqual(replay(lambda: build(seed()), log).digest(), w.digest())

    def test_absent_private_and_the_eater_do_not_gain_observer_rows(self):
        for private in (False, True):
            w, log = build(seed(private=private)), EventLog()
            self.consume(w, log)
            self.assertEqual(observed_removals(w, log, 'absent'), [])
            self.assertEqual(observed_removals(w, log, 'eater'), [])
            if private:
                self.assertEqual(observed_removals(w, log, 'witness'), [])
            else:
                text = ' '.join(observed_removals(w, log, 'witness'))
                self.assertIn('那个人', text)
                self.assertNotIn('eater', text)

    def test_claim_and_refusal_are_not_a_witnessed_physical_result(self):
        w, log = build(seed()), EventLog()
        self.assertTrue(submit(w, log, 'eater', 'announce', {'text': '我已经吃完单份0。'}).ok)
        self.assertFalse(submit(w, log, 'witness', 'consume', {'target': '单份0'}).ok)
        self.assertEqual(observed_removals(w, log, 'witness'), [])
        self.assertIn('food0', w.entities)

    def test_old_checkpoint_rebuilds_literal_receipts_without_current_truth_or_mutation(self):
        w, log = build(seed()), EventLog()
        self.consume(w, log)
        state = snapshot(w, log)
        restored, restored_log = restore(copy.deepcopy(state))
        expected = observed_removals(w, log, 'witness')
        self.assertEqual(observed_removals(restored, restored_log, 'witness'), expected)
        self.assertEqual(render_block(block(restored, 'witness', log=restored_log)),
                         render_block(block(w, 'witness', log=log)))
        self.assertEqual(snapshot(restored, restored_log), state)
        self.assertNotIn('food0', restored.entities)

    def test_receipts_are_bounded_events_in_chronological_order(self):
        w, log = build(seed(portions=18)), EventLog()
        for n in range(18):
            self.consume(w, log, '单份' + str(n))
        rows = observed_removals(w, log, 'witness')
        self.assertEqual(len(rows), 16)
        self.assertIn('单份2', rows[0])
        self.assertIn('单份17', rows[-1])
        self.assertEqual(observed_removals(w, log, 'witness', limit=0), [])


if __name__ == '__main__':
    unittest.main()
