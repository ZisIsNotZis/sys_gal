"""A named ancestor is not an adjacent doorway or a shortcut through it."""
import copy
import unittest

import library  # noqa: F401
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.resolve import in_sight, inner_place, visible
from engine.rules import submit
from engine.seed import build


def seed(closed=False, reverse=False):
    return {'start_clock': 600,
            'places': [{'id': 'outer', 'name': 'Outside'},
                       {'id': 'hall', 'name': 'Hall', 'parent': 'outer',
                        'state': {'door': 'closed' if closed else 'open'}},
                       {'id': 'inner', 'name': 'Inner', 'parent': 'hall',
                        'state': {'door': 'open'}}],
            'people': [{'id': 'a', 'name': 'A',
                        'parent': 'inner' if reverse else 'outer',
                        'knows': ['outer', 'hall', 'inner']},
                       {'id': 'b', 'name': 'B', 'parent': 'outer' if reverse else 'inner'}],
            'objects': [{'id': 'paper', 'name': 'Paper',
                         'parent': 'outer' if reverse else 'inner',
                         'state': {'marks': [{'text': 'Inside recorded words',
                                              'ink': 'printed', 'style': 'printed'}]}}]}


class AdjacentBoundaryTests(unittest.TestCase):
    def reject(self, world, log, verb, target):
        before, memory = world.digest(), copy.deepcopy(world.memory)
        result = submit(world, log, 'a', verb, {'target': target})
        self.assertFalse(result.ok)
        self.assertEqual(world.digest(), before)
        self.assertEqual(world.memory, memory)
        self.assertEqual(result.event.atoms, ())
        return result

    def test_closed_intermediate_room_does_not_expose_deeper_people_or_words(self):
        world, log = build(seed(closed=True)), EventLog()
        self.assertFalse(in_sight(world, 'a', 'paper'))
        self.assertFalse(in_sight(world, 'a', 'b'))
        self.assertNotIn('paper', visible(world, 'a'))
        result = self.reject(world, log, 'read', 'Paper')
        self.assertNotIn('Inside recorded words', result.reason + str(result.hints))
        self.reject(world, log, 'move', 'Inner')
        self.assertEqual(world.clock, 600)

    def test_open_intermediate_room_still_requires_each_actual_move_both_directions(self):
        for reverse in (False, True):
            data = seed(reverse=reverse)
            world, log = build(data), EventLog()
            destination = 'Outside' if reverse else 'Inner'
            self.assertIsNone(inner_place(world, 'outer', 'inner'))
            self.assertFalse(in_sight(world, 'a', 'paper'))
            self.reject(world, log, 'move', destination)
            self.assertTrue(submit(world, log, 'a', 'move', {'target': 'Hall'}).ok)
            self.assertTrue(in_sight(world, 'a', 'paper'))
            self.assertTrue(submit(world, log, 'a', 'read', {'target': 'Paper'}).ok)
            self.assertTrue(submit(world, log, 'a', 'move', {'target': destination}).ok)
            self.assertEqual(world.clock, 605)  # two real walks and one read
            self.assertEqual(replay(lambda: build(data), log).digest(), world.digest())

    def test_nearest_closed_door_can_be_opened_then_walked_through(self):
        data = seed(closed=True)
        world, log = build(data), EventLog()
        self.reject(world, log, 'move', 'Hall')
        self.reject(world, log, 'open', 'Inner')
        self.assertTrue(submit(world, log, 'a', 'open', {'target': 'Hall'}).ok)
        self.assertTrue(submit(world, log, 'a', 'move', {'target': 'Hall'}).ok)
        self.assertTrue(submit(world, log, 'a', 'move', {'target': 'Inner'}).ok)
        self.assertEqual(replay(lambda: build(data), log).digest(), world.digest())
        saved = snapshot(world, log)
        restored, _ = restore(copy.deepcopy(saved))
        self.assertEqual(restored.digest(), world.digest())

    def test_direct_parent_and_child_remain_adjacent_and_private_room_stays_private(self):
        world = build(seed())
        self.assertEqual(inner_place(world, 'outer', 'hall'), 'hall')
        self.assertEqual(inner_place(world, 'hall', 'outer'), 'hall')
        world.set_state('hall', 'private_to', 'b')
        log = EventLog()
        self.reject(world, log, 'move', 'Hall')
        self.assertFalse(in_sight(world, 'a', 'paper'))


if __name__ == '__main__':
    unittest.main()
