"""Only registered empty scenery and an already public printed excerpt may appear."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import yaml

import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import snapshot, snapshot_world, restore
from engine.events import Event, EventLog, replay
from engine.core import apply_atom
from engine.rules import submit
from engine.seed import build
from engine.surface import block
from stories.agent_loop import AgentRun, write_artifacts
from stories.affordance_repair import apply_repairs


def seeds():
    old = {'date': '2026-03-16', 'start_clock': 600,
           'places': [{'id': 'room', 'name': '屋内', 'prose': '门边有空柜和公告栏。'}],
           'people': [{'id': 'a', 'name': '甲', 'parent': 'room'},
                      {'id': 'b', 'name': '乙', 'parent': 'room'}],
           'objects': [{'id': 'notice', 'name': '原通知', 'parent': 'room',
                        'state': {'portable': False, 'marks': [
                            {'text': '每日08:00开门，17:00闭门。时间不等于任务完成。',
                             'ink': 'printed', 'style': 'printed'}]}}]}
    configured = copy.deepcopy(old)
    configured['objects'] += [
        {'id': 'cupboard', 'name': '空柜', 'parent': 'room',
         'state': {'portable': False, 'closed': True}},
        {'id': 'display', 'name': '公告栏', 'parent': 'room',
         'state': {'portable': False, 'marks': [
             {'text': '每日08:00开门，17:00闭门。', 'ink': 'printed', 'style': 'printed'}]}}]
    return old, configured


CHANGES = [{'op': 'add_empty_container', 'entity': 'cupboard'},
           {'op': 'add_public_excerpt', 'entity': 'display', 'source': 'notice'}]


def record_origin(run, data):
    text = yaml.safe_dump(data, allow_unicode=True)
    run.provenance = [{'metadata': {'configured_seed_text': text,
                                  'configured_seed_sha256': hashlib.sha256(text.encode()).hexdigest()}}]


class PublicFixtureMigrationTests(unittest.TestCase):
    def fixed_scenery(self):
        self.old, self.configured = seeds()
        for data in (self.old, self.configured):
            data['places'][0]['prose'] += '一旁有收件盘和磨豆机。'
            data['objects'].append({'id': 'paper', 'name': '单页', 'parent': 'a',
                                    'state': {'portable': True}})
        self.configured['objects'] += [
            {'id': 'tray', 'name': '收件盘', 'parent': 'room',
             'state': {'portable': False, 'surface': True}},
            {'id': 'grinder', 'name': '磨豆机', 'parent': 'room', 'state': {'portable': False}}]
        self.run = AgentRun('scenery', build(self.old), EventLog())
        record_origin(self.run, self.old)
        return [{'op': 'add_public_fixture', 'entity': 'tray'},
                {'op': 'add_public_fixture', 'entity': 'grinder'}]

    def test_promised_surface_and_bare_fixture_become_resolvable_without_new_uses_or_beliefs(self):
        changes = self.fixed_scenery()
        w, log = self.run.world, self.run.log
        refused = submit(w, log, 'a', 'place', {'target': '单页', 'to': '收件盘'})
        self.assertFalse(refused.ok)
        before = copy.deepcopy((w.memory, w.knowledge, w.beliefs))
        event = self.apply(changes=changes)
        self.assertEqual((w.memory, w.knowledge, w.beliefs), before)
        self.assertEqual([a['op'] for a in event.atoms], ['create', 'create'])
        self.assertEqual(log.events[0], refused.event)
        self.assertTrue(submit(w, log, 'a', 'place', {'target': '单页', 'to': '收件盘'}).ok)
        self.assertEqual(w.container('paper'), 'tray')
        self.assertTrue(submit(w, log, 'a', 'examine', {'target': '磨豆机'}).ok)
        self.assertTrue(submit(w, log, 'a', 'take', {'target': '单页'}).ok)
        self.assertFalse(submit(w, log, 'a', 'place', {'target': '单页', 'to': '磨豆机'}).ok)
        self.assertEqual(w.container('paper'), 'a')
        self.assertEqual(replay(lambda: build(self.old), log).digest(), w.digest())

    def test_public_fixture_cannot_smuggle_capabilities_contents_or_unpromised_names(self):
        for variant in ('tool', 'marks', 'portable', 'integer', 'name', 'private'):
            changes = self.fixed_scenery()
            tray = self.configured['objects'][-2]
            if variant == 'tool': tray['state']['implement'] = 'ink'
            elif variant == 'marks': tray['state']['marks'] = []
            elif variant == 'portable': tray['state']['portable'] = True
            elif variant == 'integer': tray['state']['surface'] = 1
            elif variant == 'name': tray['name'] = '另一个未曾提名的东西'
            else: tray['state']['private_to'] = 'a'
            with self.subTest(variant=variant):
                self.unchanged_rejection(lambda: self.apply(changes=changes))

    def test_fixed_scenery_startup_writes_four_complete_files_and_remains_replayable(self):
        self.apply(changes=self.fixed_scenery())
        self.run.summary = {'结局': '原布景刚登记，尚无新增人物行动'}
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)/'agent-scenery-startup'
            write_artifacts(self.run, home, '原布景登记')
            self.assertEqual({p.name for p in home.iterdir()},
                             {'run.json', 'context.md', 'transcript.md', 'events.jsonl'})
            self.assertIn('登记原场景已提名的固定物件', (home/'transcript.md').read_text(encoding='utf-8'))
            saved = json.loads((home/'run.json').read_text(encoding='utf-8'))
            restored, log = restore(saved['checkpoint']['state'])
            self.assertEqual(snapshot_world(restored), snapshot_world(self.run.world))
            self.assertEqual(replay(lambda: build(self.old), log).digest(), restored.digest())

    def setUp(self):
        self.old, self.configured = seeds()
        self.run = AgentRun('test', build(self.old), EventLog())
        record_origin(self.run, self.old)

    def apply(self, changes=None, configured=None):
        with tempfile.TemporaryDirectory() as td:
            path, seed = Path(td)/'repair.json', Path(td)/'seed.yml'
            path.write_text(json.dumps({'reason': '登记原散文许诺的普通固定物件，旧失败保留',
                                        'changes': CHANGES if changes is None else changes}), encoding='utf-8')
            seed.write_text(yaml.safe_dump(configured or self.configured, allow_unicode=True), encoding='utf-8')
            return apply_repairs(self.run, path, seed)

    def unchanged_rejection(self, callback):
        before = copy.deepcopy((snapshot(self.run.world, self.run.log), self.run.items,
                                self.run.provenance, self.run.messages, self.run.history, self.run.scheduler))
        with self.assertRaises(ValueError): callback()
        self.assertEqual((snapshot(self.run.world, self.run.log), self.run.items,
                          self.run.provenance, self.run.messages, self.run.history, self.run.scheduler), before)

    def test_old_failure_and_sessions_survive_without_meta_memory_or_automatic_wake(self):
        submit(self.run.world, self.run.log, 'a', 'open', {'target': '空柜'})
        prefix = self.run.log.to_json()
        self.run.history = {'a': [{'role': 'user', 'content': 'old request'}]}
        self.run.messages = [{'actor': 'a', 'opaque': 'old session'}]
        self.run.scheduler = {'blocked': {'a': {'until': 900}}}
        before = copy.deepcopy((self.run.world.memory, self.run.world.knowledge,
                                self.run.world.beliefs, self.run.history, self.run.messages, self.run.scheduler))
        event = self.apply()
        self.assertEqual(self.run.log.to_json()[:-1], prefix)
        self.assertEqual(event.kind, 'maintenance')
        self.assertEqual([a['op'] for a in event.atoms], ['create', 'create'])
        self.assertEqual((self.run.world.memory, self.run.world.knowledge, self.run.world.beliefs,
                          self.run.history, self.run.messages, self.run.scheduler), before)
        self.assertEqual(self.run.world.clock, 600)
        self.assertEqual(self.run.items[-1]['perceived'], [])
        self.assertIn('origin_verification', event.note)
        text = str(block(self.run.world, 'a'))
        self.assertIn('公告栏', text)
        self.assertNotIn('每日08:00', text)
        self.assertNotIn('物件可供性更正', text)
        turn = agent_turn(self.run.world, self.run.log, 'a',
                          MockProvider([Decision('open', {'target': '空柜'})]), self.run.history)
        self.assertTrue(turn.receipt.ok)
        self.assertIn('未见物品', str(turn.receipt.texts))
        result = submit(self.run.world, self.run.log, 'a', 'read', {'target': '公告栏'})
        self.assertTrue(result.ok)
        self.assertIn('每日08:00', str(result.texts))
        self.assertEqual(replay(lambda: build(self.old), self.run.log).digest(), self.run.world.digest())
        restored, _ = restore(snapshot(self.run.world, self.run.log))
        self.assertEqual(snapshot_world(restored), snapshot_world(self.run.world))

    def test_new_fixture_operations_write_and_pack_complete_startup_evidence(self):
        from scripts import pack_trajectory as packing
        self.apply()
        self.run.summary = {'结局': '仅接入已述公共布景，尚无人物新动作'}
        memories = copy.deepcopy(self.run.world.memory)
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / 'agent-fixture-startup'
            write_artifacts(self.run, home, '既述公共布景接入')
            self.assertEqual({p.name for p in home.iterdir()},
                             {'run.json', 'context.md', 'transcript.md', 'events.jsonl'})
            saved = json.loads((home / 'run.json').read_text(encoding='utf-8'))
            restored, _ = restore(saved['checkpoint']['state'])
            self.assertEqual(snapshot_world(restored), snapshot_world(self.run.world))
            self.assertEqual(self.run.world.memory, memories)
            self.assertEqual(saved['items'][-1]['perceived'], [])
            unit = packing.Unit('s7_campus_12d', home.name, home,
                                tuple(sorted(home.iterdir())),
                                'stories/s7_campus_12d/runs/' + home.name)
            target, _, _ = packing.pack_unit(unit, packs_root=Path(td) / 'packs')
            self.assertEqual(packing.pack_problems(target), [])
            self.assertEqual(packing.compare(unit.tag, unit, target), [])
            _, unpacked = packing.unpacked(target)
            self.assertEqual(unpacked, {p.name: p.read_bytes() for p in home.iterdir()})

    def test_missing_or_changed_origin_or_incomplete_current_world_rejects_atomically(self):
        for mode in ('missing', 'hash', 'yaml', 'world', 'seq', 'event_digest'):
            self.setUp()
            if mode == 'missing': self.run.provenance = []
            elif mode == 'hash': self.run.provenance[0]['metadata']['configured_seed_sha256'] = '0'*64
            elif mode == 'yaml':
                meta = self.run.provenance[0]['metadata']
                meta['configured_seed_text'] = 'places: ['
                meta['configured_seed_sha256'] = hashlib.sha256(meta['configured_seed_text'].encode()).hexdigest()
            elif mode == 'world': self.run.world.clock += 1
            elif mode == 'seq': self.run.world.seq += 1
            else:
                submit(self.run.world, self.run.log, 'a', 'examine', {})
                self.run.log.events[0].note['digest_after'] = '0'*64
            with self.subTest(mode=mode): self.unchanged_rejection(self.apply)

    def test_duplicate_missing_template_portable_content_identity_or_unpromised_object_rejects(self):
        variants = []
        for state in ({'portable': True, 'closed': True}, {'portable': False, 'closed': False},
                      {'portable': False, 'closed': True, 'marks': []},
                      {'portable': False, 'closed': True, 'accepts': ['ink']},
                      {'portable': False, 'closed': True, 'locked': False},
                      {'portable': False, 'closed': True, 'opens': 'room'},
                      {'portable': 0, 'closed': True}, {'portable': False, 'closed': 1}):
            cfg = copy.deepcopy(self.configured); cfg['objects'][-2]['state'] = state; variants.append(cfg)
        cfg = copy.deepcopy(self.configured)
        cfg['objects'].append({'id': 'inside', 'name': '新内容', 'parent': 'cupboard'})
        variants.append(cfg)
        cfg = copy.deepcopy(self.configured); cfg['objects'][-2]['name'] = '未许诺柜子'; variants.append(cfg)
        cfg = copy.deepcopy(self.configured); cfg['objects'][-2]['identity'] = '新的身份'; variants.append(cfg)
        cfg = copy.deepcopy(self.configured); cfg['objects'].pop(-2); variants.append(cfg)
        for cfg in variants:
            with self.subTest(configured=cfg): self.unchanged_rejection(lambda: self.apply(configured=cfg))
        self.unchanged_rejection(lambda: self.apply(CHANGES + [CHANGES[0]]))
        self.apply()
        self.unchanged_rejection(self.apply)

    def test_excerpt_cannot_rewrite_or_use_private_hidden_or_replaced_source(self):
        for mode in ('paraphrase', 'configured_source', 'configured_private_source',
                     'private_source', 'hidden_source', 'private_parent'):
            self.setUp()
            cfg = copy.deepcopy(self.configured)
            if mode == 'paraphrase': cfg['objects'][-1]['state']['marks'][0]['text'] = '每天可以办好任务。'
            elif mode == 'configured_source': cfg['objects'][0]['state']['marks'][0]['text'] = '新编文字'
            elif mode == 'configured_private_source': cfg['objects'][0]['state']['private_to'] = 'a'
            else:
                # Make these coherent origin states, so rejection tests source
                # privacy rather than merely a corrupted checkpoint digest.
                old = copy.deepcopy(self.old)
                if mode == 'private_source': old['objects'][0]['state']['private_to'] = 'a'
                elif mode == 'private_parent': old['places'][0]['state'] = {'private_to': 'a'}
                else:
                    old['objects'].append({'id': 'hidden', 'name': '包', 'parent': 'room', 'state': {'closed': True}})
                    old['objects'][0]['parent'] = 'hidden'
                self.run.world = build(old); record_origin(self.run, old)
            with self.subTest(mode=mode): self.unchanged_rejection(lambda: self.apply(configured=cfg))

    def test_previously_existing_or_created_then_destroyed_fixture_is_not_recreated(self):
        for initial in (False, True):
            self.setUp()
            if initial:
                old = copy.deepcopy(self.old)
                old['objects'].append(copy.deepcopy(self.configured['objects'][-2]))
                self.run.world = build(old)
                record_origin(self.run, old)
            else:
                self.apply([CHANGES[0]])
            atom = {'op': 'destroy', 'e': 'cupboard'}
            apply_atom(self.run.world, atom)
            self.run.log.append(Event(self.run.log.next_id(), self.run.world.clock,
                                      'maintenance', None, 'old_destroy', (atom,),
                                      {'digest_after': self.run.world.digest()}))
            self.unchanged_rejection(lambda: self.apply([CHANGES[0]]))


if __name__ == '__main__':
    unittest.main()
