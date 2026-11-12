"""Institutional authority does not confer remote hands or remote pens."""
import copy
import unittest

from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build
from tests.test_physical_contact import seed


class InstitutionContactTests(unittest.TestCase):
    def reject(self, world, verb, args):
        before, memory = world.digest(), copy.deepcopy(world.memory)
        result = submit(world, EventLog(), 'a', verb, args)
        self.assertFalse(result.ok)
        self.assertEqual(world.digest(), before)
        self.assertEqual(world.memory, memory)
        self.assertEqual(result.event.atoms, ())
        return result

    def test_shift_rejects_remote_recipient_or_remote_record_independently(self):
        for remote in ('recipient', 'record'):
            world = build(seed())
            if remote == 'recipient': world.parent['paper'] = 'outer'
            else: world.parent['b'] = 'outer'
            self.reject(world, 'shift', {'target': '横格纸', 'to': '乙', 'key': '盒钥匙'})

    def test_impound_rejects_remote_item_or_remote_registration_book_independently(self):
        for remote in ('item', 'book'):
            world = build(seed())
            world.set_state('a', 'institution', 'outer')
            if remote == 'item': world.parent['paper'] = 'outer'
            else: world.parent['box'] = 'outer'
            self.reject(world, 'impound', {'target': '木盒'})

    def test_walking_near_all_participants_then_permits_real_handover_or_seizure(self):
        for verb in ('shift', 'impound'):
            data = seed()
            next(p for p in data['people'] if p['id'] == 'a')['state'] = {'institution': 'outer'}
            world, log = build(data), EventLog()
            self.assertTrue(submit(world, log, 'a', 'move', {'target': '内室'}).ok)
            args = {'target': '横格纸', 'to': '乙', 'key': '盒钥匙'} if verb == 'shift' else {'target': '木盒'}
            self.assertTrue(submit(world, log, 'a', verb, args).ok)
            self.assertEqual(world.container('key' if verb == 'shift' else 'box'), 'b' if verb == 'shift' else 'a')
            self.assertEqual(len(world.get('paper', 'marks')), 2)
            self.assertEqual(replay(lambda: build(data), log).digest(), world.digest())

    def test_closed_or_private_books_and_private_key_do_not_bypass_other_guards(self):
        for mode in ('closed', 'private', 'private_key'):
            world = build(seed())
            world.parent['a'] = 'inner'
            world.set_state('a', 'institution', 'inner')
            if mode == 'closed': world.set_state('paper', 'closed', True)
            elif mode == 'private': world.set_state('paper', 'private_to', 'b')
            else: world.set_state('key', 'private_to', 'a')
            self.reject(world, 'shift', {'target': '横格纸', 'to': '乙', 'key': '盒钥匙'})
            if mode != 'private_key': self.reject(world, 'impound', {'target': '木盒'})


if __name__ == '__main__':
    unittest.main()
