"""New seed conditions only: real counter, no invented pickup-order workload."""
from pathlib import Path
import copy
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import load
from engine.surface import glance
from stories.s6_parcel_station.scenario import DEFAULT_SEED


class ParcelHonestAffordancesTests(unittest.TestCase):
    def setUp(self):
        self.w, self.log = load(DEFAULT_SEED), EventLog()

    def act(self, actor, verb, **args):
        r = submit(self.w, self.log, actor, verb, args)
        self.assertTrue(r.ok, r.reason)
        return r

    def test_promised_counter_resolves_without_using_pen_as_container(self):
        self.act('station_owner', 'give', target='赔付现金', to='林早')
        r = self.act('senior_clerk', 'place', target='赔付现金', to='柜台')
        self.assertEqual(self.w.container('compensation_cash'), 'station_counter_surface')
        self.assertEqual(self.w.container('counter_pen'), 'parcel_counter')
        self.assertIn('上', str(r.texts))
        self.act('new_clerk', 'take', target='赔付现金')
        self.assertEqual(self.w.container('compensation_cash'), 'new_clerk')
        self.assertEqual(replay(lambda: load(DEFAULT_SEED), self.log).digest(), self.w.digest())

    def test_surface_aliases_are_fixed_and_do_not_add_readable_orders(self):
        for alias in ('柜台', '窄柜台', '柜台表面', '柜台台面'):
            self.act('senior_clerk', 'examine', target=alias)
            before = self.w.digest()
            self.assertFalse(submit(self.w, self.log, 'senior_clerk', 'take', {'target': alias}).ok)
            self.assertEqual(self.w.digest(), before)
        prose = self.w.entities['parcel_counter'].prose
        self.assertNotIn('一摞取件单', prose)
        self.assertIn('查件登记', prose)
        self.assertIn('入站回执', prose)
        self.act('senior_clerk', 'examine', target='查件登记')
        blank = submit(self.w, self.log, 'senior_clerk', 'read', {'target': '查件登记'})
        self.assertFalse(blank.ok)
        self.assertIn('没有字', blank.reason)
        self.act('senior_clerk', 'read', target='入站回执')
        before = self.w.digest()
        self.assertFalse(submit(self.w, self.log, 'senior_clerk', 'read', {'target': '取件单'}).ok)
        self.assertEqual(self.w.digest(), before)

    def test_surface_does_not_grant_distant_placement_or_document_knowledge(self):
        original = copy.deepcopy(self.w.get('arrival_slip', 'marks'))
        self.act('station_owner', 'move', target='雨棚')
        self.act('station_owner', 'leave_scene')
        before = self.w.digest()
        self.assertFalse(submit(self.w, self.log, 'station_owner', 'place', {
            'target': '赔付现金', 'to': '柜台'}).ok)
        self.assertEqual(before, self.w.digest())
        self.assertNotIn(original[0]['text'], str(glance(self.w, 'senior_clerk')))
        self.assertEqual(self.w.get('arrival_slip', 'marks'), original)


if __name__ == '__main__':
    unittest.main()
