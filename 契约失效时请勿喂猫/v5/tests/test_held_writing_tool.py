"""An explicit tool argument cannot borrow a visible pen without taking it."""
import copy
import unittest

import library  # noqa: F401
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build
from tests.test_physical_contact import seed as contact_seed


def seed():
    data = contact_seed()
    next(x for x in data['objects'] if x['id'] == 'pen')['state']['portable'] = True
    return data


class HeldWritingToolTests(unittest.TestCase):
    def test_explicit_pen_must_be_directly_held_not_on_floor_in_an_open_bag_or_in_another_hand(self):
        for parent in ('inner', 'b', 'box'):
            data = seed()
            data['people'][0]['parent'] = 'inner'
            next(x for x in data['objects'] if x['id'] == 'pen')['parent'] = parent
            next(x for x in data['objects'] if x['id'] == 'box')['state']['closed'] = False
            world, log = build(data), EventLog()
            before, memories = world.digest(), copy.deepcopy(world.memory)
            result = submit(world, log, 'a', 'write', {'target': '横格纸', 'text': '新增', 'with': '笔'})
            self.assertFalse(result.ok)
            self.assertIn('不在你手里', result.reason)
            self.assertEqual(world.digest(), before)
            self.assertEqual(world.memory, memories)
            self.assertEqual(result.event.atoms, ())
            self.assertTrue(submit(world, log, 'a', 'take', {'target': '笔'}).ok)
            self.assertTrue(submit(world, log, 'a', 'write', {'target': '横格纸', 'text': '新增', 'with': '笔'}).ok)
            self.assertEqual(replay(lambda: build(data), log).digest(), world.digest())

    def test_held_item_still_needs_writing_qualification_and_accepted_material(self):
        for tool, implement in (('橡皮', None), ('笔', 'graphite')):
            world, log = build(seed()), EventLog()
            world.parent['a'] = 'inner'
            if implement: world.set_state('pen', 'implement', implement)
            before = world.digest()
            result = submit(world, log, 'a', 'write', {'target': '横格纸', 'text': '新增', 'with': tool})
            self.assertFalse(result.ok)
            self.assertEqual(world.digest(), before)

    def test_sign_has_no_explicit_with_and_already_requires_a_held_qualified_pen(self):
        world, log = build(seed()), EventLog()
        world.parent['a'], world.parent['pen'] = 'inner', 'b'
        before = world.digest()
        result = submit(world, log, 'a', 'sign', {'target': '横格纸', 'text': '甲'})
        self.assertFalse(result.ok)
        self.assertEqual(world.digest(), before)
        self.assertTrue(submit(world, log, 'a', 'take', {'target': '笔'}).ok)
        self.assertTrue(submit(world, log, 'a', 'sign', {'target': '横格纸', 'text': '甲'}).ok)

    def test_losing_the_explicit_held_pen_during_action_cannot_leave_a_partial_mark(self):
        data = seed()
        data['people'][0]['parent'] = 'inner'
        data['schedule'] = [{'at': 601, 'effect': {'kind': 'drop', 'item': 'pen', 'place': 'inner'}}]
        world, log = build(data), EventLog()
        before = copy.deepcopy(world.get('paper', 'marks'))
        result = submit(world, log, 'a', 'write', {'target': '横格纸', 'text': '不应落笔', 'with': '笔'},
                        effects={'drop': lambda w, e: [{'op': 'move', 'e': e['item'], 'to': e['place']}]})
        self.assertFalse(result.ok)
        self.assertTrue(result.interrupted)
        self.assertEqual(world.get('paper', 'marks'), before)


if __name__ == '__main__':
    unittest.main()
