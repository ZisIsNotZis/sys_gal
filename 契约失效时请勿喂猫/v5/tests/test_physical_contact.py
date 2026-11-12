"""Seeing through an open doorway does not move hands across that boundary."""
import copy
import json
import unittest

import library  # noqa: F401
from engine.checkpoint import snapshot, restore
from engine.core import apply_atom
from engine.events import Event, EventLog, replay
from engine.resolve import in_sight
from engine.rules import submit
from engine.seed import build


def seed(inside=False):
    actor_place, target_place = ('inner', 'outer') if inside else ('outer', 'inner')
    return {'date': '2026-01-01', 'start_clock': 600,
            'places': [{'id': 'outer', 'name': '外廊'},
                       {'id': 'inner', 'name': '内室', 'parent': 'outer',
                        'state': {'door': 'open', 'locked': False}}],
            'people': [{'id': 'a', 'name': '甲', 'parent': actor_place, 'knows': ['b']},
                       {'id': 'b', 'name': '乙', 'parent': target_place}],
            'objects': [
                {'id': 'box', 'name': '木盒', 'parent': target_place,
                 'state': {'portable': True, 'closed': True, 'locked': False}},
                {'id': 'paper', 'name': '横格纸', 'parent': target_place,
                 'state': {'portable': True, 'records': True, 'accepts': ['ink'],
                           'marks': [{'text': '原有铅笔字', 'ink': 'graphite', 'style': 'printed'}]}},
                {'id': 'item', 'name': '小物', 'parent': 'a', 'state': {'portable': True}},
                {'id': 'pen', 'name': '笔', 'parent': 'a', 'state': {'implement': 'ink'}},
                {'id': 'eraser', 'name': '橡皮', 'parent': 'a', 'state': {'erases': True}},
                {'id': 'key', 'name': '盒钥匙', 'parent': 'a', 'state': {'opens': 'box'}},
                {'id': 'door_key', 'name': '门钥匙', 'parent': 'a', 'state': {'opens': 'inner'}}]}


OPERATIONS = [('open', {'target': '木盒'}), ('touch', {'target': '木盒'}),
              ('take', {'target': '横格纸'}), ('give', {'target': '小物', 'to': '乙'}),
              ('write', {'target': '横格纸', 'text': '新增'}),
              ('sign', {'target': '横格纸', 'text': '新增'}),
              ('erase', {'target': '横格纸'}), ('lock', {'target': '木盒'}),
              ('unlock', {'target': '木盒'})]


class PhysicalContactTests(unittest.TestCase):
    def reject_unchanged(self, world, log, verb, args):
        before, memories = world.digest(), copy.deepcopy(world.memory)
        result = submit(world, log, 'a', verb, args)
        self.assertFalse(result.ok, (verb, args))
        self.assertEqual(world.digest(), before)
        self.assertEqual(world.memory, memories)
        self.assertEqual(result.event.atoms, ())
        return result

    def test_both_sides_of_open_door_reject_remote_contact_then_allow_walking_near(self):
        for inside in (False, True):
            for verb, args in OPERATIONS:
                with self.subTest(inside=inside, verb=verb):
                    world, log = build(seed(inside)), EventLog()
                    if verb == 'unlock': world.set_state('box', 'locked', True)
                    self.assertTrue(in_sight(world, 'a', 'box'))
                    result = self.reject_unchanged(world, log, verb, args)
                    self.assertIn('同处', result.reason)
                    where = world.entities[world.place_of('box')].name
                    self.assertTrue(submit(world, log, 'a', 'move', {'target': where}).ok)
                    result = submit(world, log, 'a', verb, args)
                    self.assertTrue(result.ok, result.reason)

    def test_observation_remains_legal_across_open_door_and_replays(self):
        data = seed()
        world, log = build(data), EventLog()
        for verb in ('read', 'examine', 'count'):
            result = submit(world, log, 'a', verb, {'target': '横格纸'})
            self.assertTrue(result.ok, result.reason)
        self.assertEqual(world.container('paper'), 'inner')
        self.assertEqual(replay(lambda: build(data), log).digest(), world.digest())

    def test_private_and_closed_ancestor_targets_remain_hidden_even_in_same_place(self):
        for private in (False, True):
            for verb in ('touch', 'take', 'write', 'sign', 'erase'):
                world, log = build(seed()), EventLog()
                world.parent['a'] = 'inner'
                if private:
                    world.set_state('paper', 'private_to', 'b')
                else:
                    world.parent['paper'] = 'box'
                result = self.reject_unchanged(world, log, verb,
                                               {'target': '横格纸', **({'text': '新增'} if verb in ('write', 'sign') else {})})
                self.assertNotIn('原有铅笔字', result.reason + str(result.hints))
        world, log = build(seed()), EventLog()
        world.parent['a'] = 'inner'
        world.set_state('box', 'private_to', 'b')
        self.reject_unchanged(world, log, 'open', {'target': '木盒'})

    def test_private_payload_still_cannot_be_given_to_an_unauthorized_same_place_person(self):
        world, log = build(seed()), EventLog()
        world.parent['a'] = 'inner'
        world.set_state('item', 'private_to', 'a')
        self.reject_unchanged(world, log, 'give', {'target': '小物', 'to': '乙'})

    def test_door_operations_from_outside_and_inside_remain_legal(self):
        for inside in (False, True):
            world, log = build(seed(inside)), EventLog()
            world.set_state('inner', 'door', 'closed')
            self.assertTrue(submit(world, log, 'a', 'open', {'target': '内室'}).ok)
            self.assertTrue(submit(world, log, 'a', 'lock', {'target': '内室'}).ok)
            self.assertTrue(submit(world, log, 'a', 'unlock', {'target': '内室'}).ok)
            self.assertEqual(world.place_of('a'), 'inner' if inside else 'outer')

    def test_contact_lost_during_writing_interrupts_without_a_partial_mark(self):
        data = seed()
        data['people'][0]['parent'] = 'inner'
        data['schedule'] = [{'at': 601, 'effect': {'kind': 'relocate', 'item': 'paper', 'place': 'outer'}}]
        world, log = build(data), EventLog()
        marks = copy.deepcopy(world.get('paper', 'marks'))
        result = submit(world, log, 'a', 'write', {'target': '横格纸', 'text': '不应写成'},
                        effects={'relocate': lambda w, e: [{'op': 'move', 'e': e['item'], 'to': e['place']}]})
        self.assertTrue(result.interrupted)
        self.assertFalse(result.ok)
        self.assertEqual(world.clock, 601)
        self.assertEqual(world.get('paper', 'marks'), marks)
        self.assertEqual(world.container('paper'), 'outer')

    def test_legacy_remote_take_event_and_checkpoint_are_not_rewritten(self):
        data = seed()
        old, log = build(data), EventLog()
        # The pre-fix rule permitted this exact move; replay preserves recorded
        # atoms rather than re-adjudicating old intent under new preconditions.
        atoms = ({'op': 'move', 'e': 'paper', 'to': 'a'}, {'op': 'clock', 'to': 601})
        for atom in atoms: apply_atom(old, atom)
        log.append(Event(1, 600, 'intent', 'a', 'take', atoms,
                         {'target': 'paper', 'digest_after': old.digest()}))
        cp = snapshot(old, log)
        saved = json.dumps(cp, ensure_ascii=False)
        resumed, events = restore(json.loads(saved))
        self.assertEqual(replay(lambda: build(data), log).digest(), resumed.digest())
        self.reject_unchanged(resumed, events, 'open', {'target': '木盒'})
        self.assertEqual(json.dumps(cp, ensure_ascii=False), saved)
        self.assertEqual(resumed.container('paper'), 'a')


if __name__ == '__main__':
    unittest.main()
