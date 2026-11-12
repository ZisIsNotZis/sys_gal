"""An explicit new resource condition preserves the lived prefix and finite stock."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import yaml
import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build
from stories.affordance_repair import apply_repairs
from stories.agent_loop import AgentRun, write_artifacts


def seeds():
    old = {'date': '2026-03-16', 'start_clock': 600,
           'places': [{'id': 'room', 'name': '屋内'}, {'id': 'away', 'name': '远处'}],
           'people': [{'id': 'a', 'name': '甲', 'parent': 'room'},
                      {'id': 'b', 'name': '乙', 'parent': 'away'}], 'objects': []}
    configured = copy.deepcopy(old)
    configured['objects'] = [
        {'id': 'meal', 'name': '红袋冲调粥', 'parent': 'room',
         'state': {'portable': True, 'preparation': 'hot_water'}},
        {'id': 'unit', 'name': '热水机', 'parent': 'room',
         'state': {'portable': False, 'prepares': 'hot_water'}}]
    return old, configured


class PreparationSupplyMigrationTests(unittest.TestCase):
    def setUp(self):
        self.old, self.configured = seeds()
        self.run = AgentRun('resource-probe', build(self.old), EventLog())
        text = yaml.safe_dump(self.old, allow_unicode=True)
        self.run.provenance = [{'metadata': {'configured_seed_text': text,
                                            'configured_seed_sha256': hashlib.sha256(text.encode()).hexdigest()}}]

    def apply(self, configured=None, changes=None):
        with tempfile.TemporaryDirectory() as td:
            repair, seed = Path(td)/'resources.json', Path(td)/'seed.yml'
            repair.write_text(json.dumps({'reason': '新生活资源条件，不追认旧承诺',
                                          'changes': changes if changes is not None else [
                                              {'op': 'add_preparation_supply', 'entity': 'meal'},
                                              {'op': 'add_preparation_supply', 'entity': 'unit'}]}), encoding='utf-8')
            seed.write_text(yaml.safe_dump(configured or self.configured, allow_unicode=True), encoding='utf-8')
            return apply_repairs(self.run, repair, seed)

    def denied_unchanged(self, **kwargs):
        before = copy.deepcopy(self.run.__dict__)
        with self.assertRaises(ValueError):
            self.apply(**kwargs)
        self.assertEqual(snapshot(self.run.world, self.run.log), snapshot(before['world'], before['log']))
        for key in ('items', 'provenance', 'history', 'messages', 'scheduler'):
            self.assertEqual(getattr(self.run, key), before[key])

    def test_actual_failed_promise_and_sessions_preserved_then_food_requires_all_real_actions(self):
        agent_turn(self.run.world, self.run.log, 'a', MockProvider([
            Decision('speak', {'text': '已经做好给你了。'})]), self.run.history)
        agent_turn(self.run.world, self.run.log, 'a', MockProvider([
            Decision('give', {'target': '红袋冲调粥', 'to': '乙'})]), self.run.history)
        old_world = copy.deepcopy((self.run.world.memory, self.run.world.knowledge, self.run.world.beliefs))
        history, events = copy.deepcopy(self.run.history), self.run.log.to_json()
        event = self.apply()
        self.assertEqual(self.run.log.to_json()[:-1], events)
        self.assertEqual(self.run.history, history)
        self.assertEqual((self.run.world.memory, self.run.world.knowledge, self.run.world.beliefs), old_world)
        self.assertEqual([a['op'] for a in event.atoms], ['create', 'create'])
        self.assertEqual(self.run.world.container('meal'), 'room')
        self.assertIsNone(self.run.world.get('meal', 'consumable'))
        self.assertFalse(submit(self.run.world, self.run.log, 'a', 'prepare',
                                {'target': '红袋冲调粥', 'with': '热水机'}).ok)
        self.assertTrue(submit(self.run.world, self.run.log, 'a', 'take', {'target': '红袋冲调粥'}).ok)
        self.assertTrue(submit(self.run.world, self.run.log, 'a', 'prepare',
                               {'target': '红袋冲调粥', 'with': '热水机'}).ok)
        self.assertTrue(submit(self.run.world, self.run.log, 'a', 'consume', {'target': '红袋冲调粥'}).ok)
        self.assertNotIn('meal', self.run.world.entities)
        self.denied_unchanged()
        self.assertEqual(replay(lambda: build(self.old), self.run.log).digest(), self.run.world.digest())

    def test_resources_cannot_rewrite_existing_entities_or_supply_money_documents_or_private_stock(self):
        for key, value in [('consumable', True), ('count', 99), ('marks', []), ('private_to', 'a')]:
            data = copy.deepcopy(self.configured)
            data['objects'][0]['state'][key] = value
            self.denied_unchanged(configured=data)
        data = copy.deepcopy(self.configured)
        data['objects'][0]['parent'] = 'a'
        self.denied_unchanged(configured=data)
        data = copy.deepcopy(self.configured)
        data['places'][0]['state'] = {'private_to': 'a'}
        self.denied_unchanged(configured=data)
        self.apply()
        self.denied_unchanged()

    def test_second_invalid_supply_rolls_back_the_first_without_partial_stock(self):
        data = copy.deepcopy(self.configured)
        data['objects'][1]['state']['prepares'] = 'unregistered_method'
        self.denied_unchanged(configured=data)
        self.assertEqual(self.run.log.to_json(), [])
        self.assertNotIn('meal', self.run.world.entities)

    def test_origin_must_replay_full_checkpoint_and_match_seed_hash(self):
        self.run.world.clock += 1
        self.denied_unchanged()
        self.run.world.clock -= 1
        self.run.provenance[0]['metadata']['configured_seed_sha256'] = '0'*64
        self.denied_unchanged()

    def test_startup_four_files_checkpoint_and_pack_preserve_the_explicit_new_condition(self):
        from scripts import pack_trajectory as packing
        self.apply()
        self.run.summary = {'结局': '资源条件已扩展，尚无人准备或交付食物'}
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'stories'/'sample'/'runs'/'agent-resource-startup'
            write_artifacts(self.run, out, '生活资源条件扩展')
            self.assertEqual({p.name for p in out.iterdir()}, {'run.json', 'events.jsonl', 'context.md', 'transcript.md'})
            view = (out/'transcript.md').read_text(encoding='utf-8')
            self.assertIn('[生活资源条件扩展]', view)
            self.assertIn('旧食物承诺不追认', view)
            saved = json.loads((out/'run.json').read_text(encoding='utf-8'))
            restored, log = restore(saved['checkpoint']['state'])
            self.assertEqual(json.loads(json.dumps(snapshot(restored, log))),
                             json.loads(json.dumps(snapshot(self.run.world, self.run.log))))
            unit = packing.Unit('s7_campus_12d', out.name, out, tuple(sorted(out.iterdir())),
                                'stories/s7_campus_12d/runs/' + out.name)
            pack, _, _ = packing.pack_unit(unit, packs_root=Path(td)/'packs')
            self.assertEqual(packing.pack_problems(pack), [])
            self.assertEqual(packing.compare(unit.tag, unit, pack), [])


if __name__ == '__main__':
    unittest.main()
