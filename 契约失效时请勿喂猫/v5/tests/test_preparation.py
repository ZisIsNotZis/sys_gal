"""Care can become a conserved, witnessed action rather than a food claim."""
import copy
import unittest

import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import restore, snapshot
from engine.events import EventLog, replay
from engine.rules import submit
from engine.surface import block, render_block
from engine.seed import build, load
from library.preparation import raw_portion_state, utility_state
from stories.s2_borrow_note.scenario import DEFAULT_SEED as BORROW
from stories.s7_campus_12d.scenario import DEFAULT_SEED as CAMPUS


def seed():
    return {'date': '2026-03-16', 'start_clock': 600,
            'places': [{'id': 'hall', 'name': '外廊'},
                       {'id': 'room', 'name': '屋内', 'parent': 'hall', 'state': {'door': 'open'}}],
            'people': [{'id': 'a', 'name': '甲', 'parent': 'room', 'knows': ['b']},
                       {'id': 'b', 'name': '乙', 'parent': 'room'},
                       {'id': 'outside', 'name': '丙', 'parent': 'hall'}],
            'objects': [{'id': 'meal', 'name': '红袋冲调粥', 'parent': 'a',
                         'state': {'portable': True, 'preparation': 'hot_water'}},
                        {'id': 'unit', 'name': '热水机', 'parent': 'room',
                         'state': {'portable': False, 'prepares': 'hot_water'}}]}


class PreparationTests(unittest.TestCase):
    def test_claim_does_not_prepare_but_real_action_can_be_given_and_consumed_once(self):
        w, log = build(seed()), EventLog()
        submit(w, log, 'a', 'announce', {'text': '粥做好了，已经给你了。'})
        self.assertEqual(w.container('meal'), 'a')
        self.assertFalse(submit(w, log, 'a', 'consume', {'target': '红袋冲调粥'}).ok)
        ids, beliefs = set(w.entities), copy.deepcopy(w.beliefs)
        history = {}
        turn = agent_turn(w, log, 'a', MockProvider([
            Decision('prepare', {'target': '红袋冲调粥', 'with': '热水机'})]), history)
        self.assertTrue(turn.receipt.ok, turn.receipt.reason)
        self.assertIn('须用热水冲调设备准备后才能食用', turn.context['request_messages'][-1]['content'])
        self.assertEqual(set(w.entities), ids)
        self.assertEqual(w.container('meal'), 'a')
        self.assertEqual(w.beliefs, beliefs)
        self.assertEqual(w.get('meal', 'consumable'), True)
        self.assertIsNone(w.get('meal', 'preparation'))
        self.assertTrue(submit(w, log, 'a', 'give', {'target': '红袋冲调粥', 'to': '乙'}).ok)
        restored, restored_log = restore(snapshot(w, log))
        self.assertIn('可直接食用，无需再准备', render_block(block(restored, 'b')))
        self.assertTrue(submit(restored, restored_log, 'b', 'consume', {'target': '红袋冲调粥'}).ok)
        self.assertNotIn('meal', restored.entities)
        self.assertFalse(submit(restored, restored_log, 'a', 'prepare',
                                {'target': '红袋冲调粥', 'with': '热水机'}).ok)
        self.assertEqual(replay(lambda: build(seed()), restored_log).digest(), restored.digest())

    def test_physical_ownership_distance_privacy_and_resource_schema_are_required(self):
        mutations = [lambda w: w.parent.update(meal='b'),
                     lambda w: w.parent.update(a='hall'),
                     lambda w: w.set_state('unit', 'private_to', 'b'),
                     lambda w: w.set_state('meal', 'private_to', 'b'),
                     lambda w: w.set_state('meal', 'count', 3),
                     lambda w: w.set_state('meal', 'marks', []),
                     lambda w: w.set_state('meal', 'consumable', True),
                     lambda w: w.set_state('meal', 'preparation', 'unknown'),
                     lambda w: w.set_state('unit', 'prepares', False),
                     lambda w: w.parent.update(unit='a')]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                w, log = build(seed()), EventLog()
                mutate(w)
                before = snapshot(w, log)['world']
                result = submit(w, log, 'a', 'prepare', {'target': '红袋冲调粥', 'with': '热水机'})
                self.assertFalse(result.ok)
                self.assertEqual(snapshot(w, log)['world'], before)
                self.assertEqual(result.event.atoms, ())
        for extra in ({'count': '2'}, {'to': '乙'}, {'result': '已吃完'}):
            w, log = build(seed()), EventLog()
            self.assertFalse(submit(w, log, 'a', 'prepare',
                                   {'target': '红袋冲调粥', 'with': '热水机', **extra}).ok)

    def test_private_preparation_does_not_disclose_the_portion_to_bystanders(self):
        data = seed()
        data['objects'][0]['state']['private_to'] = 'a'
        w, log = build(data), EventLog()
        result = submit(w, log, 'a', 'prepare', {'target': '红袋冲调粥', 'with': '热水机'})
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(w.memory['b'], [])
        self.assertEqual(w.memory['outside'], [])
        self.assertEqual(w.get('meal', 'private_to'), 'a')
        self.assertTrue(submit(w, log, 'a', 'consume', {'target': '红袋冲调粥'}).ok)

    def test_success_is_witnessed_locally_and_takes_five_minutes(self):
        w, log = build(seed()), EventLog()
        result = submit(w, log, 'a', 'prepare', {'target': '红袋冲调粥', 'with': '热水机'}, effects={})
        self.assertTrue(result.ok)
        self.assertEqual(w.clock, 605)
        self.assertIn('准备好了红袋冲调粥', str(w.memory['b']))
        self.assertEqual(w.memory['outside'], [])
        self.assertEqual(result.event.note['finished_at'], 605)
        self.assertFalse(submit(w, log, 'a', 'prepare', {'target': '红袋冲调粥', 'with': '热水机'}).ok)

    def test_mid_preparation_utility_failure_preserves_the_unprepared_portion(self):
        data = seed()
        data['schedule'] = [{'at': 602, 'effect': {'kind': 'utility_failure'}}]
        w, log = build(data), EventLog()
        result = submit(w, log, 'a', 'prepare', {'target': '红袋冲调粥', 'with': '热水机'},
                        effects={'utility_failure': lambda world, effect: [
                            {'op': 'unset', 'e': 'unit', 'k': 'prepares'}]})
        self.assertFalse(result.ok)
        self.assertTrue(result.interrupted)
        self.assertEqual(w.clock, 602)
        self.assertTrue(raw_portion_state(w.state['meal']))
        self.assertIsNone(w.get('meal', 'consumable'))
        self.assertNotIn('准备好了', str(w.memory['b']))
        self.assertEqual(replay(lambda: build(data), log).digest(), w.digest())

    def test_two_actual_stories_have_usable_finite_supplies_without_forced_sharing(self):
        for source, actor, receiver, place, food, equipment in (
            (BORROW, 'jia', 'yi', 'room', 'room_porridge', 'room_hot_water_unit'),
            (CAMPUS, 'chen_mother', 'wang_shouyi', 'old_courtyard',
             'courtyard_red_porridge', 'courtyard_hot_water_unit')):
            with self.subTest(story=source.parent.name):
                w, log = load(source), EventLog()
                if w.place_of(actor) != place:
                    self.assertTrue(submit(w, log, actor, 'move', {'target': w.entities[place].name}).ok)
                # The recipient's starting position is seeded; no forced arrival.
                self.assertEqual(w.place_of(receiver), place)
                self.assertTrue(utility_state(w.state[equipment]))
                self.assertTrue(submit(w, log, actor, 'take', {'target': w.entities[food].name}).ok)
                prepared = submit(w, log, actor, 'prepare',
                                  {'target': w.entities[food].name, 'with': w.entities[equipment].name})
                self.assertTrue(prepared.ok, prepared.reason)
                self.assertEqual(w.container(food), actor)
                self.assertTrue(submit(w, log, actor, 'give',
                                       {'target': w.entities[food].name, 'to': w.entities[receiver].name}).ok)
                self.assertTrue(submit(w, log, receiver, 'consume', {'target': w.entities[food].name}).ok)
                self.assertEqual(replay(lambda: load(source), log).digest(), w.digest())


if __name__ == '__main__':
    unittest.main()
