"""Script runners must not postpone events crossed by a physical action."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import yaml

from engine.events import replay
from engine.seed import load
from stories.s1_last_bus import scenario


def seed(effect):
    return {'date': '2026-01-01', 'start_clock': 600,
            'places': [{'id': 'hall', 'name': '外廊'},
                       {'id': 'room', 'name': '内室', 'parent': 'hall', 'state': {'door': 'open'}}],
            'people': [{'id': 'actor', 'name': '甲', 'parent': 'hall'}],
            'objects': [], 'schedule': [{'at': 601, 'effect': effect}]}


class ScriptedActionIntervalTests(unittest.TestCase):
    def play(self, effect):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/'seed.yml'
            path.write_text(yaml.safe_dump(seed(effect), allow_unicode=True), encoding='utf-8')
            with patch.dict(scenario.SCRIPTS, {'probe': [('actor', 'move', {'target': '内室'})]}):
                run = scenario.play('probe', path)
            self.assertEqual(replay(lambda: load(path), run.log).digest(), run.world.digest())
            return run

    def test_arrival_during_move_stays_at_due_time_before_success_receipt(self):
        run = self.play({'kind': 'arrive', 'place': 'hall', 'station': '普通到站'})
        event = next(e for e in run.log if e.kind == 'world')
        self.assertEqual(event.at, 601)
        self.assertEqual(run.world.clock, 602)
        self.assertEqual(run.world.place_of('actor'), 'room')
        self.assertEqual([x['kind'] for x in run.items], ['world', 'turn'])
        turn = run.items[-1]
        self.assertEqual((turn['started_at'], turn['at'], turn['finished_at']), (600, 602, 602))
        self.assertEqual(turn['context']['glance']['time'], '2026-01-01 10:00')
        self.assertTrue(any(at == 601 and '普通到站' in text for at, text in run.world.memory['actor']))

    def test_closing_during_move_interrupts_without_entering_and_is_visible_in_items(self):
        run = self.play({'kind': 'close', 'place': 'room'})
        self.assertEqual(run.world.place_of('actor'), 'hall')
        self.assertTrue(run.receipts[0].interrupted)
        self.assertFalse(run.receipts[0].ok)
        self.assertEqual(run.world.clock, 601)
        self.assertEqual(run.items[0]['at'], 601)
        self.assertEqual(run.items[0]['what'], 'close')
        turn = run.items[-1]
        self.assertEqual((turn['started_at'], turn['at']), (600, 601))
        self.assertTrue(turn['interrupted'])
        self.assertTrue(any('门开着' in text for text in turn['context']['glance']['here']))

    def test_actual_bus_second_arrival_is_no_longer_delayed_to_1366(self):
        run = scenario.play('a')
        self.assertIn(1365, [e.at for e in run.log if e.kind == 'world' and e.what == 'arrive'])
        self.assertIn(1365, [x['at'] for x in run.items if x['kind'] == 'world' and x['what'] == 'arrive'])
        handoff = next(x for x in run.items if x.get('verb') == 'give' and x['ok'])
        self.assertEqual(handoff['context']['glance']['place'], '驾驶室')


if __name__ == '__main__':
    unittest.main()
