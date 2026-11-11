import copy
import json
from pathlib import Path
import tempfile
import unittest

import yaml
import library
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import restore, snapshot
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build
from engine.surface import render_block
from stories.affordance_repair import apply_repairs
from stories.agent_loop import AgentRun, play, write_artifacts
from stories.s7_campus_12d.scenario import DEFAULT_SEED, summary


def seeds():
    configured = {
        'places': [{'id': 'room', 'name': 'Room'},
                   {'id': 'inner', 'name': 'Inner', 'parent': 'room', 'state': {'door': 'closed'}}],
        'people': [{'id': 'a', 'name': 'Alice', 'parent': 'room'},
                   {'id': 'b', 'name': 'Bob', 'parent': 'inner'}],
        'objects': [
            {'id': 'desk', 'name': 'Desk', 'parent': 'room',
             'state': {'portable': False, 'surface': True}},
            {'id': 'paper', 'name': 'Paper', 'parent': 'a',
             'state': {'portable': True, 'accepts': ['ink'], 'marks': []}},
            {'id': 'pen', 'name': 'Pen', 'parent': 'a',
             'state': {'portable': True, 'implement': 'ink'}},
            {'id': 'box', 'name': 'Box', 'parent': 'room', 'state': {'closed': True}},
        ]}
    original = copy.deepcopy(configured)
    original['objects'] = [row for row in original['objects'] if row['id'] != 'desk']
    next(row for row in original['objects'] if row['id'] == 'paper')['state'].pop('accepts')
    return original, configured


class AffordanceRepairTests(unittest.TestCase):
    def setUp(self):
        self.old, self.new = seeds()
        self.run = AgentRun('test', build(self.old), EventLog())
        self.changes = [{'op': 'add', 'entity': 'desk'},
                        {'op': 'accepts', 'entity': 'paper', 'before': None, 'after': ['ink']}]

    def apply(self, changes=None, configured=None):
        with tempfile.TemporaryDirectory() as td:
            spec, seed = Path(td)/'repair.json', Path(td)/'seed.yml'
            spec.write_text(json.dumps({'reason': 'Prospective correction',
                                        'changes': self.changes if changes is None else changes}), encoding='utf8')
            seed.write_text(yaml.safe_dump(configured or self.new), encoding='utf8')
            return apply_repairs(self.run, spec, seed)

    def test_replay_prefix_checkpoint_and_independent_action(self):
        r, w = self.run, self.run.world
        submit(w, r.log, 'a', 'write', {'target': 'Paper', 'text': 'not yet'})
        oldlog, oldmemory = r.log.to_json(), copy.deepcopy(w.memory)
        r.history = {'a': [{'role': 'user', 'content': 'old'}]}
        r.messages = [{'opaque': 'unchanged'}]
        history, sessions = copy.deepcopy(r.history), copy.deepcopy(r.messages)
        parent, schedule, beliefs = copy.deepcopy(w.parent), copy.deepcopy(w.schedule), copy.deepcopy(w.beliefs)
        marks = copy.deepcopy(w.get('paper', 'marks'))
        self.apply()
        self.assertEqual(r.log.to_json()[:-1], oldlog)
        for actor, rows in oldmemory.items():
            self.assertEqual(w.memory[actor][:len(rows)], rows)
        self.assertEqual((r.history, r.messages), (history, sessions))
        self.assertEqual(w.parent, {**parent, 'desk': 'room'})
        self.assertEqual((w.schedule, w.beliefs, w.get('paper', 'marks')), (schedule, beliefs, marks))
        self.assertEqual(w.memory['b'], oldmemory['b'])  # closed door, no correction
        self.assertIn('自此生效，旧失败不追认', w.memory['a'][-1][1])
        self.assertEqual(replay(lambda: build(self.old), r.log).digest(), w.digest())
        restored, log = restore(snapshot(w, r.log))
        self.assertEqual(snapshot(restored, log), snapshot(w, r.log))
        turn = agent_turn(w, r.log, 'a', MockProvider([Decision('write', {'target': 'Paper', 'text': 'my choice'})]), r.history)
        self.assertTrue(turn.receipt.ok, turn.receipt.reason)
        self.assertIn('物件可供性更正', turn.context['request_messages'][-1]['content'])
        placed = submit(w, r.log, 'a', 'place', {'target': 'Paper', 'to': 'Desk'})
        self.assertTrue(placed.ok, placed.reason)
        self.assertEqual(w.parent['paper'], 'desk')
        self.assertEqual(replay(lambda: build(self.old), r.log).digest(), w.digest())

    def test_second_invalid_change_is_atomic(self):
        before = copy.deepcopy(snapshot(self.run.world, self.run.log))
        with self.assertRaises(ValueError):
            self.apply([self.changes[0], {**self.changes[1], 'before': []}])
        self.assertEqual(snapshot(self.run.world, self.run.log), before)
        self.assertEqual((self.run.items, self.run.provenance), ([], []))

    def test_duplicate_and_private_public_surface_are_rejected(self):
        before = snapshot(self.run.world, self.run.log)
        with self.assertRaises(ValueError):
            self.apply([self.changes[0], self.changes[0]])
        self.assertEqual(snapshot(self.run.world, self.run.log), before)
        self.run.world.set_state('room', 'private_to', 'a')
        before = snapshot(self.run.world, self.run.log)
        with self.assertRaises(ValueError):
            self.apply([self.changes[0]])
        self.assertEqual(snapshot(self.run.world, self.run.log), before)

    def test_canonical_graphite_migration_supports_actual_pencil_write(self):
        configured = copy.deepcopy(self.new)
        next(row for row in configured['objects'] if row['id'] == 'paper')['state']['accepts'] = ['graphite']
        self.run.world.set_state('pen', 'implement', 'graphite')
        before = submit(self.run.world, self.run.log, 'a', 'write',
                        {'target': 'Paper', 'text': 'not supported yet'})
        self.assertFalse(before.ok)
        self.apply([{'op': 'accepts', 'entity': 'paper', 'before': None,
                     'after': ['graphite']}], configured)
        after = submit(self.run.world, self.run.log, 'a', 'write',
                       {'target': 'Paper', 'text': 'actual graphite writing'})
        self.assertTrue(after.ok, after.reason)
        self.assertEqual(self.run.world.get('paper', 'marks')[-1]['ink'], 'graphite')
        self.assertEqual(self.run.world.get('paper', 'marks')[-1]['text'], 'actual graphite writing')
        original = copy.deepcopy(self.old)
        next(row for row in original['objects'] if row['id'] == 'pen')['state']['implement'] = 'graphite'
        self.assertEqual(replay(lambda: build(original), self.run.log).digest(), self.run.world.digest())

    def test_noncanonical_pencil_material_is_rejected_even_when_configured(self):
        configured = copy.deepcopy(self.new)
        next(row for row in configured['objects'] if row['id'] == 'paper')['state']['accepts'] = ['pencil']
        before = snapshot(self.run.world, self.run.log)
        with self.assertRaises(ValueError):
            self.apply([{'op': 'accepts', 'entity': 'paper', 'before': None,
                         'after': ['pencil']}], configured)
        self.assertEqual(snapshot(self.run.world, self.run.log), before)

    def test_spec_reason_and_exact_top_level_are_required(self):
        with tempfile.TemporaryDirectory() as td:
            spec, seed = Path(td)/'repair.json', Path(td)/'seed.yml'
            seed.write_text(yaml.safe_dump(self.new), encoding='utf8')
            for bad in (None, [], {'reason': '', 'changes': self.changes},
                        {'reason': 'valid', 'changes': []},
                        {'reason': 'valid', 'changes': self.changes, 'force': True}):
                spec.write_text(json.dumps(bad), encoding='utf8')
                with self.subTest(spec=bad), self.assertRaises(ValueError):
                    apply_repairs(self.run, spec, seed)
        self.assertEqual(len(self.run.log), 0)

    def test_rejects_unregistered_person_portable_keys_content_and_extra_fields(self):
        bad = [
            {'op': 'add', 'entity': 'unregistered'}, {'op': 'add', 'entity': 'a'},
            {'op': 'add', 'entity': 'pen'},
            {**self.changes[0], 'state': {'portable': False}},
            {**self.changes[1], 'after': ['ink', 'magic']},
            {**self.changes[1], 'after': ['pencil']},
            {**self.changes[1], 'marks': ['invented']},
            {'op': 'move', 'entity': 'paper'},
        ]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.apply([change])
        for extra in ({'portable': True}, {'portable': False, 'key_for': 'room'},
                      {'portable': False, 'marks': ['secret']}, {'portable': False, 'private_to': 'a'},
                      {'portable': False, 'accepts': ['ink']}, {'portable': 0}):
            seed = copy.deepcopy(self.new)
            seed['objects'][0]['state'] = extra
            with self.subTest(state=extra), self.assertRaises(ValueError):
                self.apply([self.changes[0]], seed)
        self.assertEqual(len(self.run.log), 0)

    def test_add_requires_direct_existing_place_not_person_or_new_place(self):
        for parent in ('a', 'box', 'not_here'):
            seed = copy.deepcopy(self.new)
            if parent == 'not_here':
                seed['places'].append({'id': parent, 'name': 'New place'})
            seed['objects'][0]['parent'] = parent
            with self.subTest(parent=parent), self.assertRaises(ValueError):
                self.apply([self.changes[0]], seed)

    def test_hidden_and_private_objects_do_not_notify_other_people_or_reveal_marks(self):
        w = self.run.world
        w.parent['b'] = 'room'
        w.set_state('paper', 'private_to', 'a')
        w.set_state('paper', 'marks', [{'text': 'NEVER_REVEAL_SECRET'}])
        self.apply([self.changes[1]])
        self.assertEqual(w.memory['b'], [])
        self.assertNotIn('NEVER_REVEAL_SECRET', str(w.memory))
        self.assertEqual(w.get('paper', 'marks'), [{'text': 'NEVER_REVEAL_SECRET'}])
        self.run = AgentRun('test', build(self.old), EventLog())
        self.run.world.parent['paper'] = 'box'
        self.apply([self.changes[1]])
        self.assertTrue(all(not rows for rows in self.run.world.memory.values()))

    def test_campus_spec_replays_from_original_seed_and_preserves_iron_cabinet(self):
        configured = yaml.safe_load(DEFAULT_SEED.read_text(encoding='utf8'))
        original = copy.deepcopy(configured)
        original['objects'] = [o for o in original['objects'] if o['id'] not in
                               ('archive_wooden_table', 'courtyard_porch_stool')]
        for row in original['objects']:
            if row['id'] in ('draft_article', 'draft_envelope'):
                row['state'].pop('accepts')
        self.run = AgentRun('test', build(original), EventLog())
        before = copy.deepcopy(self.run.world.state)
        apply_repairs(self.run, DEFAULT_SEED.with_name('affordance_repair.json'), DEFAULT_SEED)
        for eid, state in before.items():
            if eid not in ('draft_article', 'draft_envelope'):
                self.assertEqual(self.run.world.state[eid], state)
        self.assertEqual(replay(lambda: build(original), self.run.log).digest(), self.run.world.digest())
        self.run.summary = summary(self.run)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            write_artifacts(self.run, out, 'migration')
            self.assertIn('[物件可供性更正]', (out/'transcript.md').read_text(encoding='utf8'))

    def test_play_requires_resume_before_any_provider_call(self):
        class NoProvider:
            def decide(self, *args):
                raise AssertionError('provider should never be reached')
        with self.assertRaises(ValueError):
            play('mock', seed_path=DEFAULT_SEED, order=('chen_mo',), summary=summary,
                 title='probe', provider=NoProvider(),
                 affordance_repair=DEFAULT_SEED.with_name('affordance_repair.json'))

    def test_resume_entry_preserves_old_sessions_and_exposes_only_new_notice(self):
        configured = yaml.safe_load(DEFAULT_SEED.read_text(encoding='utf8'))
        original = copy.deepcopy(configured)
        original['objects'] = [o for o in original['objects'] if o['id'] not in
                               ('archive_wooden_table', 'courtyard_porch_stool')]
        for row in original['objects']:
            if row['id'] in ('draft_article', 'draft_envelope'):
                row['state'].pop('accepts')
        run = AgentRun('agent-mock', build(original), EventLog(), model='mock', order=('chen_mo',))
        turn = agent_turn(run.world, run.log, 'chen_mo', MockProvider([]), run.history)
        run.messages.append({'actor': 'chen_mo', 'request_messages': turn.context['request_messages'],
                             'request_tools': turn.context['request_tools']})
        run.summary = summary(run)
        history, messages = copy.deepcopy(run.history), copy.deepcopy(run.messages)
        with tempfile.TemporaryDirectory() as td:
            old, new = Path(td)/'old', Path(td)/'new'
            write_artifacts(run, old, 'before')
            resumed = play('mock', seed_path=DEFAULT_SEED, order=('chen_mo',), summary=summary,
                           title='after', turns_each=0, provider=MockProvider([]),
                           resume_from=old/'run.json', artifact_dir=new,
                           affordance_repair=DEFAULT_SEED.with_name('affordance_repair.json'))
            self.assertEqual((resumed.history, resumed.messages), (history, messages))
            self.assertEqual(resumed.log.to_json()[:-1], run.log.to_json())
            self.assertEqual(replay(lambda: build(original), resumed.log).digest(), resumed.world.digest())
            saved = json.loads((new/'run.json').read_text(encoding='utf8'))
            self.assertTrue(any('affordance_repair_spec' in p['metadata'] for p in saved['provenance']))
            following = agent_turn(resumed.world, resumed.log, 'chen_mo', MockProvider([]), resumed.history)
            self.assertIn('物件可供性更正', following.context['request_messages'][-1]['content'])
            self.assertEqual(render_block(following.context['block']),
                             following.context['request_messages'][-1]['content'])
