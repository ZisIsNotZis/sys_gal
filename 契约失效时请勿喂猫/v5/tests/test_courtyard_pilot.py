"""Local diagnostic conditions and gates, not another generality world."""
import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import yaml
import library
from engine.agent import Decision, MockProvider
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build, load
from engine.surface import block, render_block
from scripts import run_courtyard_pilot as pilot
from scripts.anti_cheat import story_dirs
from stories.agent_loop import play


class CourtyardPilotTests(unittest.TestCase):
    def setUp(self):
        self.w, self.log = load(pilot.DEFAULT_SEED), EventLog()

    def act(self, actor, verb, **args):
        receipt = submit(self.w, self.log, actor, verb, args, effects=library.EFFECTS)
        self.assertTrue(receipt.ok, receipt.reason)
        return receipt

    def test_only_three_actors_two_public_positions_no_forms_future_actions_or_new_world_count(self):
        w = pilot.pilot_seed_gate()
        self.assertEqual({e for e in w.entities if w.kind_of(e) == 'person'}, set(pilot.ORDER))
        self.assertEqual({e for e in w.entities if w.kind_of(e) == 'place' and not w.get(e, 'private_to')},
                         {'courtyard_gate', 'courtyard_porch'})
        self.assertEqual(w.schedule, [])
        self.assertEqual({e for e in w.entities if w.kind_of(e) == 'object'},
                         {'wrapped_biscuits', 'personal_tea'})
        self.assertTrue(all(set(w.state[e]) == {'portable', 'consumable'}
                            for e in ('wrapped_biscuits', 'personal_tea')))
        self.assertEqual(len(story_dirs()), 7)
        self.assertFalse(any(p.name == 'experiments' for p in story_dirs()))
        self.assertNotIn('tang_xiaolan', w.knowledge['chen_mother'])
        self.assertNotIn('chen_mother', w.knowledge['tang_xiaolan'])
        self.assertNotIn('没做成', render_block(block(w, 'chen_mother')))
        self.assertNotIn('白天的帮忙', render_block(block(w, 'tang_xiaolan')))

    def test_giving_and_keeping_are_both_physical_paths_without_emotional_effects(self):
        old_beliefs = copy.deepcopy(self.w.beliefs)
        self.act('chen_mother', 'wait')
        self.assertEqual(self.w.container('wrapped_biscuits'), 'chen_mother')
        kept = snapshot(self.w, self.log)
        self.assertEqual(replay(lambda: load(pilot.DEFAULT_SEED), self.log).digest(), self.w.digest())
        self.w, self.log = load(pilot.DEFAULT_SEED), EventLog()
        self.act('chen_mother', 'give', target='封装饼干', to='陈默')
        self.assertEqual(self.w.container('wrapped_biscuits'), 'chen_mo')
        self.assertEqual(self.w.beliefs, old_beliefs)
        self.assertFalse(any(key in ('affection', 'hunger', 'forgiven') for state in self.w.state.values() for key in state))
        self.act('chen_mo', 'consume', target='封装饼干')
        self.assertNotIn('wrapped_biscuits', self.w.entities)
        denied = submit(self.w, self.log, 'chen_mo', 'consume', {'target': '封装饼干'})
        self.assertFalse(denied.ok)
        self.assertEqual(replay(lambda: load(pilot.DEFAULT_SEED), self.log).digest(), self.w.digest())
        restored, log = restore(snapshot(self.w, self.log))
        self.assertEqual(snapshot(restored, log), snapshot(self.w, self.log))
        self.assertNotEqual(kept['digest'], snapshot(self.w, self.log)['digest'])

    def test_private_speech_no_bystander_text_and_scene_exit_has_no_leaked_sound(self):
        private = '我有一部分没做成，先前不敢讲。'
        self.act('chen_mo', 'speak', to='陈默妈', text=private)
        self.assertIn(private, str(self.w.memory['chen_mother']))
        self.assertNotIn(private, str(self.w.memory['tang_xiaolan']))
        self.act('tang_xiaolan', 'leave_scene')
        before = copy.deepcopy(self.w.memory['tang_xiaolan'])
        self.act('chen_mo', 'announce', text='另一句只在门廊说的话。')
        self.assertEqual(self.w.memory['tang_xiaolan'], before)
        self.act('tang_xiaolan', 'consume', target='一份茶')
        self.assertEqual(replay(lambda: load(pilot.DEFAULT_SEED), self.log).digest(), self.w.digest())

    def test_extra_seed_gate_rejects_schema_imperatives_and_actor_destiny(self):
        data = yaml.safe_load(pilot.DEFAULT_SEED.read_text(encoding='utf8'))
        for mutation in ('schema', 'imperative', 'destiny'):
            bad = copy.deepcopy(data)
            if mutation == 'schema':
                bad['forced_response'] = '人物接下来和解'
            elif mutation == 'imperative':
                bad['people'][0]['identity'] += ' 必须让陈默主动坦白。'
            else:
                bad['schedule'] = [{'at': 1085, 'effect': {'kind': 'speak', 'actor': 'chen_mo'}}]
            with tempfile.TemporaryDirectory() as td:
                path = Path(td)/'bad.yml'
                path.write_text(yaml.safe_dump(bad, allow_unicode=True), encoding='utf8')
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    pilot.pilot_seed_gate(path)

    def test_all_gate_failures_and_check_only_have_zero_provider_calls(self):
        for failed_gate in ('four', 'pilot', None):
            with patch.object(pilot, 'gates', side_effect=ValueError('four red') if failed_gate == 'four' else None) as four, \
                    patch.object(pilot, 'pilot_seed_gate', side_effect=ValueError('pilot red') if failed_gate == 'pilot' else None), \
                    patch.object(pilot, 'play') as shared_play, \
                    patch('engine.agent.ChatProvider.from_env') as provider, patch('builtins.print'):
                if failed_gate:
                    with self.assertRaises(ValueError):
                        pilot.main([])  # actual launch path must stop before provider construction
                else:
                    self.assertEqual(pilot.main(['--check-only']), 0)
                four.assert_called_once()
                shared_play.assert_not_called()
                provider.assert_not_called()

    def test_thin_entry_forwards_actual_seed_budget_provenance_and_gate_order(self):
        sequence, calls = [], []
        real_seed_gate = pilot.pilot_seed_gate
        def seed_gate():
            sequence.append('pilot')
            return real_seed_gate()
        def shared_play(*args, **kwargs):
            sequence.append('play')
            self.assertEqual(sequence[:2], ['four', 'pilot'])
            self.assertEqual(os.environ['V5_MAX_TOKENS'], '4096')
            self.assertEqual(os.environ['V5_REASONING_EFFORT'], 'low')
            self.assertEqual(os.environ['V5_SPEECH_STYLE'], 'everyday')
            calls.append((args, kwargs))
            return SimpleNamespace(status='quiescent', summary={'结局': '观察'}, spend={'total_tokens': 17})
        def subprocess_run(args, **kw):
            sequence.append(args[-1])
            return SimpleNamespace(stdout='test-code-commit')
        before = os.environ.get('V5_MAX_TOKENS')
        with patch.object(pilot, 'gates', side_effect=lambda: sequence.append('four')), \
                patch.object(pilot, 'pilot_seed_gate', side_effect=seed_gate), \
                patch.object(pilot, 'play', side_effect=shared_play), \
                patch.object(pilot.subprocess, 'run', side_effect=subprocess_run), patch('builtins.print'):
            self.assertEqual(pilot.main([]), 0)
        self.assertEqual(os.environ.get('V5_MAX_TOKENS'), before)
        self.assertEqual(sequence[-2:], ['pack', 'check'])
        args, kwargs = calls[0]
        self.assertEqual(args, ('deepseek-flash',))
        self.assertEqual(kwargs['order'], pilot.ORDER)
        self.assertEqual(kwargs['until_clock'], 1110)
        self.assertEqual(kwargs['turns_each'], 12)
        self.assertTrue(kwargs['interaction_priority'] and kwargs['deadline_priority'])
        provenance = kwargs['spend']['provenance']
        self.assertEqual(provenance['configured_seed_text'], pilot.DEFAULT_SEED.read_text(encoding='utf8'))
        self.assertEqual(provenance['condition'], 'independent_initial_state')
        self.assertNotIn('resume_from', kwargs)
        self.assertIn('courtyard-pilot', kwargs['artifact_dir'].name)

    def test_quiet_shared_loop_retains_full_evidence_and_does_not_fill_clock(self):
        with tempfile.TemporaryDirectory() as td:
            run = play('mock', seed_path=pilot.DEFAULT_SEED, order=pilot.ORDER, title=pilot.TITLE,
                       summary=pilot.summary, turns_each=12, provider=MockProvider([
                           Decision('wait', {'until': '有新动静', 'wake_on': 'direct'}) for _ in pilot.ORDER]),
                       artifact_dir=Path(td)/'trace', time_aware=True, until_clock=1110,
                       interaction_priority=True, deadline_priority=True)
            self.assertEqual(run.status, 'quiescent')
            self.assertLess(run.world.clock, 1110)
            self.assertEqual(run.cursor, 3)
            self.assertEqual(set(p.name for p in (Path(td)/'trace').iterdir()),
                             {'run.json', 'context.md', 'events.jsonl', 'transcript.md'})
            self.assertEqual(replay(lambda: load(pilot.DEFAULT_SEED), run.log).digest(), run.world.digest())
            saved = json.loads((Path(td)/'trace'/'run.json').read_text(encoding='utf8'))
            restored, log = restore(saved['checkpoint']['state'])
            self.assertEqual(snapshot(restored, log), saved['checkpoint']['state'])
            self.assertEqual(saved['checkpoint']['history'], run.history)
