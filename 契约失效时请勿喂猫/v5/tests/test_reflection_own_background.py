"""Opening identity may ground an attitude, never certify current facts."""
import copy
import json
import unittest

import library  # noqa: F401
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build
from engine.surface import judgment_record


BACKGROUND = '陈默欠店里十五元，你当班有权代店收款，店款不是你的私人收入。'


def seed(date='2026-03-16'):
    return {'date': date, 'start_clock': 600,
            'places': [{'id': 'room', 'name': '屋内'}],
            'people': [{'id': 'a', 'name': '甲', 'parent': 'room',
                        'identity': '你在店里当班。' + BACKGROUND,
                        'knows': ['b']},
                       {'id': 'b', 'name': '乙', 'parent': 'room',
                        'identity': '你私下决定明天离职，尚未告诉任何人。',
                        'knows': ['a']}], 'objects': []}


class ReflectionOwnBackgroundTests(unittest.TestCase):
    def setUp(self):
        self.world, self.log = build(seed()), EventLog()

    def reflect(self, source, actor='a'):
        return submit(self.world, self.log, actor, 'reflect',
                      {'statement': '我记得开局的账，但现在要另核。', 'source': source})

    def reject(self, source, actor='a'):
        before = self.world.digest()
        result = self.reflect(source, actor)
        self.assertFalse(result.ok)
        self.assertEqual(self.world.digest(), before)
        self.assertEqual(result.event.atoms, ())
        return result

    def test_actual_own_identity_fragment_preserves_full_dated_background(self):
        self.assertTrue(self.reflect(BACKGROUND).ok)
        source = judgment_record(self.world.memory['a'][-1][1])['source']
        self.assertEqual(source, '【开局背景（2026-03-16）】' + self.world.entities['a'].identity)
        self.assertEqual(self.world.memory['b'], [])

    def test_other_identity_paraphrase_short_and_ambiguous_fragment_stay_rejected(self):
        self.reject(self.world.entities['b'].identity)
        self.reject('陈默欠咖啡馆十五元，当班者能收款。')
        self.reject('欠店里十五元')
        self.world.beliefs['a'].append(('b', BACKGROUND + '但我还想再问一声。'))
        self.assertIn('多条', self.reject(BACKGROUND).reason)
        self.assertTrue(self.reflect(self.world.entities['a'].identity).ok)

    def test_checkpoint_and_replay_preserve_opening_not_current_debt(self):
        self.world.flags['current_debt_cleared'] = True
        self.world.clock += 1440
        before = copy.deepcopy(snapshot(self.world, self.log))
        resumed, log = restore(json.loads(json.dumps(before)))
        self.assertTrue(submit(resumed, log, 'a', 'reflect',
                               {'statement': '开局背景不能证明现在仍欠款。', 'source': BACKGROUND}).ok)
        source = judgment_record(resumed.memory['a'][-1][1])['source']
        self.assertIn('2026-03-16', source)
        self.assertNotIn('2026-03-17', source)
        self.assertTrue(resumed.flags['current_debt_cleared'])
        # Ordinary seeded replay has identical source classification as well.
        w, events = build(seed()), EventLog()
        self.assertTrue(submit(w, events, 'a', 'reflect',
                               {'statement': '先另核当前账。', 'source': BACKGROUND}).ok)
        self.assertEqual(replay(lambda: build(seed()), events).digest(), w.digest())

    def test_undated_background_does_not_invent_date_or_enable_retell(self):
        self.world.date = ''
        self.assertTrue(self.reflect(BACKGROUND).ok)
        source = judgment_record(self.world.memory['a'][-1][1])['source']
        self.assertEqual(source, '【开局背景】' + self.world.entities['a'].identity)
        before = self.world.digest()
        result = submit(self.world, self.log, 'a', 'retell', {'to': 'b', 'text': BACKGROUND})
        self.assertFalse(result.ok)
        self.assertEqual(self.world.digest(), before)


if __name__ == '__main__':
    unittest.main()
