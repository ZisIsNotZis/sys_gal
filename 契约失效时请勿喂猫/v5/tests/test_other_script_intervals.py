"""Ordinary due effects cannot be bypassed by any scheduled offline runner."""
import importlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import yaml

from engine.events import EventLog, replay
from engine.seed import load


def run_crossing(test, story, actor, outer, inner, *, walk=False):
    module = importlib.import_module('stories.' + story + '.scenario')
    data = yaml.safe_load(module.DEFAULT_SEED.read_text(encoding='utf-8'))
    data['start_clock'] = 600
    next(p for p in data['people'] if p['id'] == actor)['parent'] = outer
    room = next(p for p in data['places'] if p['id'] == inner)
    room['state'] = {**room.get('state', {}), 'door': 'open', 'locked': False}
    data['schedule'] = [{'at': 601, 'effect': {'kind': 'close', 'place': inner}}]
    steps = [(actor, 'move', {'target': room['name']}), (actor, 'examine', {})]
    with tempfile.TemporaryDirectory() as td:
        path = Path(td)/'seed.yml'
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding='utf-8')
        if walk:
            run = module.walk(module.Run('probe', load(path), EventLog()), steps)
        else:
            with patch.dict(module.SCRIPTS, {'probe': steps}):
                run = module.play('probe', path)
        test.assertEqual(replay(lambda: load(path), run.log).digest(), run.world.digest())
    return run


def assert_crossing(test, run, actor, outer):
    events = [e for e in run.log if e.kind == 'world']
    test.assertEqual([(e.what, e.at) for e in events], [('close', 601)])
    test.assertTrue(run.receipts[0].interrupted)
    test.assertFalse(run.receipts[0].ok)
    test.assertEqual(run.world.place_of(actor), outer)
    worlds = [x for x in run.items if x['kind'] == 'world']
    test.assertEqual([(x['what'], x['at']) for x in worlds], [('close', 601)])
    first = next(x for x in run.items if x['kind'] == 'turn')
    test.assertEqual((first['started_at'], first['at'], first['finished_at']), (600, 601, 601))
    test.assertEqual(first['context']['glance']['time'], run.world.date + ' 10:00')
    test.assertEqual(run.items[0]['kind'], 'world')
    test.assertTrue(any(at == 601 and '门关上' in text for at, text in run.world.memory[actor]))


class OtherScriptIntervalTests(unittest.TestCase):
    def test_market_close_interrupts_move_at_the_due_time(self):
        run = run_crossing(self, 's3_night_market', 'a', 'market', 'office')
        assert_crossing(self, run, 'a', 'market')

    def test_shop_close_interrupts_move_at_the_due_time(self):
        run = run_crossing(self, 's4_night_shop', 'incoming', 'shop', 'back_room')
        assert_crossing(self, run, 'incoming', 'shop')

    def test_wedding_close_interrupts_move_at_the_due_time(self):
        run = run_crossing(self, 's5_wedding', 'bride', 'venue', 'hall')
        assert_crossing(self, run, 'bride', 'venue')

    def test_parcel_close_already_in_log_must_also_appear_in_story_items(self):
        run = run_crossing(self, 's6_parcel_station', 'new_clerk', 'parcel_counter', 'parcel_store', walk=True)
        assert_crossing(self, run, 'new_clerk', 'parcel_counter')

if __name__ == '__main__':
    unittest.main()
