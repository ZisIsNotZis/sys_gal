"""Arbitrary ancestor visibility is not physical access to a nested doorway."""
import copy
import unittest

from engine.events import EventLog
from engine.rules import submit
from engine.seed import build
from tests.test_physical_contact import seed


class DoorContactTests(unittest.TestCase):
    def data(self):
        data = seed()
        data['places'].append({'id': 'deep', 'name': '里间', 'parent': 'inner',
                               'state': {'door': 'closed', 'locked': False}})
        next(x for x in data['objects'] if x['id'] == 'door_key')['state']['opens'] = 'deep'
        data['people'][0]['knows'] += ['deep']
        return data

    def test_known_nested_door_cannot_be_operated_from_a_remote_ancestor(self):
        for verb in ('open', 'knock', 'lock', 'unlock'):
            world, log = build(self.data()), EventLog()
            if verb == 'unlock': world.set_state('deep', 'locked', True)
            before, memories = world.digest(), copy.deepcopy(world.memory)
            result = submit(world, log, 'a', verb, {'target': '里间'})
            self.assertFalse(result.ok, verb)
            self.assertTrue(result.reason)
            self.assertEqual(world.digest(), before)
            self.assertEqual(world.memory, memories)
            self.assertEqual(result.event.atoms, ())

    def test_each_operation_is_available_after_walking_to_the_real_door(self):
        for verb in ('open', 'knock', 'lock', 'unlock'):
            world, log = build(self.data()), EventLog()
            if verb == 'unlock': world.set_state('deep', 'locked', True)
            self.assertTrue(submit(world, log, 'a', 'move', {'target': '内室'}).ok)
            result = submit(world, log, 'a', verb, {'target': '里间'})
            self.assertTrue(result.ok, (verb, result.reason))
            self.assertEqual(world.place_of('a'), 'inner')

    def test_inside_the_nested_room_can_operate_its_own_door_but_not_the_outer_door(self):
        world, log = build(self.data()), EventLog()
        world.parent['a'] = 'deep'
        self.assertTrue(submit(world, log, 'a', 'open', {'target': '里间'}).ok)
        self.assertTrue(submit(world, log, 'a', 'lock', {'target': '里间'}).ok)
        self.assertTrue(submit(world, log, 'a', 'unlock', {'target': '里间'}).ok)
        self.assertTrue(submit(world, log, 'a', 'knock', {'target': '里间'}).ok)
        before = world.digest()
        result = submit(world, log, 'a', 'lock', {'target': '内室'})
        self.assertFalse(result.ok)
        self.assertEqual(world.digest(), before)


if __name__ == '__main__':
    unittest.main()
