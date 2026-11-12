"""Explicit prospective presence migration, tested against old causal prefixes."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import yaml
import library  # noqa: F401
from engine.agent import Decision, MockProvider
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build, load
from library.scene_presence import ROUTES_FLAG
from stories.agent_loop import AgentRun, play
from stories.common import transcript
from stories.presence_repair import apply_repairs
from tests.test_scene_presence import seed


def old_seed(configured):
    old = copy.deepcopy(configured)
    old['places'] = [p for p in old['places'] if 'offstage_for' not in p.get('state', {})]
    for p in old['places']:
        p.get('state', {}).pop('scene_boundary', None)
    for p in old['people']:
        p.get('state', {}).pop('offstage_place', None)
    return old


class PresenceRepairTests(unittest.TestCase):
    def setUp(self):
        self.new = seed()
        self.old = old_seed(self.new)
        self.run = AgentRun('test', build(self.old), EventLog())
        self.spec = {'reason': '显式接入，不追认旧道别',
                     'boundaries': [{'entity': 'gate', 'before': None}],
                     'actors': [{'entity': a, 'before': None} for a in ('a', 'b')]}
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def files(self, spec=None, configured=None):
        path, configured_path = self.home/'repair.json', self.home/'seed.yml'
        path.write_text(json.dumps(self.spec if spec is None else spec, ensure_ascii=False), encoding='utf8')
        configured_path.write_text(yaml.safe_dump(self.new if configured is None else configured, allow_unicode=True), encoding='utf8')
        return path, configured_path

    def apply(self, spec=None, configured=None):
        return apply_repairs(self.run, *self.files(spec, configured))

    def assert_rejected_unchanged(self, spec=None, configured=None):
        before = copy.deepcopy(self.run)
        with self.assertRaises(ValueError):
            self.apply(spec, configured)
        self.assertEqual(before.world.digest(), self.run.world.digest())
        self.assertEqual(before.log.to_json(), self.run.log.to_json())
        self.assertEqual(before.items, self.run.items)
        self.assertEqual(before.provenance, self.run.provenance)

    def test_old_prefix_replay_checkpoint_and_actual_later_exit_return(self):
        r, w = self.run, self.run.world
        self.assertTrue(submit(w, r.log, 'a', 'speak', {'text': '我先走了，但还没有移动。'}).ok)
        prefix = copy.deepcopy(r.log.to_json())
        old_memory = copy.deepcopy(w.memory)
        r.history = {'a': [{'role': 'user', 'content': '旧会话'}]}
        r.messages = [{'session': '旧原始请求'}]
        untouched = copy.deepcopy((w.parent, w.schedule, w.beliefs, r.history, r.messages, w.clock))
        event = self.apply()
        self.assertEqual(event.kind, 'maintenance')
        self.assertEqual(r.log.to_json()[:-1], prefix)
        self.assertEqual((w.parent, w.schedule, w.beliefs, r.history, r.messages, w.clock), untouched)
        self.assertNotIn(ROUTES_FLAG, w.flags)
        for a, rows in old_memory.items():
            self.assertEqual(w.memory[a][:-1], rows)
        self.assertEqual(len(r.provenance[-1]['metadata']['presence_repair_sha256']), 64)
        self.assertEqual(r.provenance[-1]['metadata']['presence_repair_spec'], self.spec)
        restored, log = restore(snapshot(w, r.log))
        self.assertTrue(submit(restored, log, 'a', 'leave_scene', {}).ok)
        self.assertTrue(submit(restored, log, 'a', 'reenter_scene', {}).ok)
        self.assertEqual(log.to_json()[:len(prefix)], prefix)
        self.assertEqual(replay(lambda: build(self.old), log).digest(), restored.digest())
        r.summary = {'结局': '观察'}
        rendered = transcript(r, '维护探针')
        self.assertIn('[场景能力接入]', rendered)
        self.assertNotIn('[呈现更正]', rendered)

    def test_only_bound_actor_notified_and_unknown_boundary_not_named(self):
        self.spec['actors'] = self.spec['actors'][:1]
        self.run.world.knowledge['a'] = []
        self.assertTrue(submit(self.run.world, self.run.log, 'a', 'move', {'target': '房间'}).ok)
        self.run.world.set_state('room', 'door', 'closed')
        old_b = copy.deepcopy(self.run.world.memory['b'])
        self.apply()
        text = self.run.world.memory['a'][-1][1]
        self.assertNotIn('你已知或眼前的出口：', text)
        self.assertNotIn('b_outside', text)
        self.assertEqual(self.run.world.memory['b'], old_b)
        self.assertFalse(submit(self.run.world, self.run.log, 'a', 'leave_scene', {}).ok)

    def test_strict_spec_rejects_money_keys_moves_parent_ticket_and_duplicates_atomically(self):
        bad_specs = []
        for key in ('atoms', 'parent', 'money', 'keys', 'flags'):
            bad_specs.append({**self.spec, key: []})
        for entity in ('paper', 'phone', 'missing'):
            bad_specs.append({**self.spec, 'actors': [{'entity': entity, 'before': None}]})
        bad_specs.append({**self.spec, 'actors': [{'entity': 'a', 'before': None}, {'entity': 'a', 'before': None}]})
        bad_specs.append({**self.spec, 'actors': [{'entity': 'a', 'before': None}, {'entity': 'missing', 'before': None}]})
        bad_specs.append({**self.spec, 'actors': [{'entity': 'a', 'before': None, 'to': 'room'}]})
        bad_specs.append({**self.spec, 'boundaries': [{'entity': 'gate', 'before': False}]})
        for spec in bad_specs:
            with self.subTest(spec=spec):
                self.assert_rejected_unchanged(spec)

    def test_configured_private_root_cannot_smuggle_content_parent_lock_or_wrong_owner(self):
        for key, value in (('marks', []), ('door', 'open'), ('locked', False),
                           ('scene_return_to', 'gate'), ('private_to', 'b'), ('offstage_for', 'b')):
            new = copy.deepcopy(self.new)
            next(p for p in new['places'] if p['id'] == 'a_outside')['state'][key] = value
            self.assert_rejected_unchanged(configured=new)
        for field, value in (('parent', 'gate'), ('prose', '藏着钱和钥匙'), ('name', '某人的家')):
            new = copy.deepcopy(self.new)
            next(p for p in new['places'] if p['id'] == 'a_outside')[field] = value
            self.assert_rejected_unchanged(configured=new)
        new = copy.deepcopy(self.new)
        new['objects'].append({'id': 'cash', 'name': '现金', 'parent': 'a_outside'})
        self.assert_rejected_unchanged(configured=new)

    def test_private_boundary_ancestor_rejected_in_migration_and_core(self):
        self.run.world.set_state('gate', 'private_to', 'a')
        self.assert_rejected_unchanged()
        new = copy.deepcopy(self.new)
        new['places'].append({'id': 'private_parent', 'name': '私区', 'state': {'private_to': 'a'}})
        new['places'][0]['parent'] = 'private_parent'
        self.assert_rejected_unchanged(configured=new)
        w = build(new)
        self.assertFalse(submit(w, EventLog(), 'a', 'leave_scene', {}).ok)

    def test_duplicate_root_binding_or_existing_fake_ticket_not_repaired(self):
        self.apply()
        self.assert_rejected_unchanged()
        self.run = AgentRun('test', build(self.old), EventLog())
        self.run.world.flags[ROUTES_FLAG] = {'a': {'origin': 'gate', 'outside': 'a_outside'}}
        self.assert_rejected_unchanged()

    def test_both_shipped_specs_migrate_old_seed_without_moving_anyone(self):
        for story in ('s6_parcel_station', 's7_campus_12d'):
            home = Path(__file__).resolve().parents[1]/'stories'/story
            configured = yaml.safe_load((home/'seed.yml').read_text(encoding='utf8'))
            old = old_seed(configured)
            run = AgentRun('test', build(old), EventLog())
            parents = dict(run.world.parent)
            apply_repairs(run, home/'presence_repair.json', home/'seed.yml')
            self.assertEqual(run.world.parent, parents)
            self.assertNotIn(ROUTES_FLAG, run.world.flags)
            self.assertEqual(replay(lambda: build(old), run.log).digest(), run.world.digest())

    def test_runner_requires_resume_and_records_explicit_repair_after_checkpoint(self):
        spec, configured = self.files()
        old = self.home/'old.yml'
        old.write_text(yaml.safe_dump(self.old, allow_unicode=True), encoding='utf8')
        args = dict(model='mock', seed_path=configured, order=('a','b'), title='接入',
                    summary=lambda r: {'结局':'观察'}, provider=MockProvider([]), turns_each=1,
                    artifact_dir=self.home/'bad', presence_repair=spec)
        with self.assertRaisesRegex(ValueError, 'checkpoint'):
            play(**args)
        first = play('mock', seed_path=old, order=('a','b'), title='旧局',
                     summary=lambda r: {'结局':'观察'}, provider=MockProvider([Decision('wait', {}), Decision('wait', {})]),
                     turns_each=1, artifact_dir=self.home/'first')
        args.update(resume_from=self.home/'first'/'run.json', artifact_dir=self.home/'resumed')
        resumed = play(**args)
        self.assertEqual(resumed.log.to_json()[:len(first.log)], first.log.to_json())
        self.assertEqual(resumed.log.events[-1].what, 'presence_repair')
        self.assertEqual(resumed.world.parent, first.world.parent)

    def test_cli_flag_requires_resume_and_passes_spec_hash_provenance(self):
        from scripts import run_experiment
        spec, configured = self.files()
        with mock.patch.object(run_experiment, 'gates') as gates, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                run_experiment.main(['s6_parcel_station', '--presence-repair', str(spec)])
            gates.assert_not_called()
        result = SimpleNamespace(status='round_limit', summary={'结局':'观察'}, spend={})
        module = SimpleNamespace(DEFAULT_SEED=configured, play_agents=mock.Mock(return_value=result))
        prefix = self.home/'old.json'
        prefix.write_text(json.dumps({'checkpoint': {'cursor': 0, 'order': ['a', 'b'],
                                                     'scheduler': {'turns_by_actor': {'a': 0, 'b': 0}}}}), encoding='utf8')
        with mock.patch.object(run_experiment, 'gates'), mock.patch.object(run_experiment.importlib, 'import_module', return_value=module), mock.patch.object(run_experiment.subprocess, 'run', return_value=SimpleNamespace(stdout='commit')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run_experiment.main(['s6_parcel_station', '--resume', str(prefix), '--presence-repair', str(spec)]), 0)
        kwargs = module.play_agents.call_args.kwargs
        self.assertEqual(kwargs['presence_repair'], spec)
        self.assertEqual(kwargs['spend']['provenance']['presence_repair_spec'], self.spec)
        self.assertEqual(len(kwargs['spend']['provenance']['presence_repair_sha256']), 64)


if __name__ == '__main__':
    unittest.main()
