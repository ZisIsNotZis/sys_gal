"""Self-chosen deadlines grant bounded decisions, never automatic compliance."""
import builtins
import copy
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import yaml
import library
from engine.agent import Decision, DecisionParseError, MockProvider, ProviderError
from engine.events import EventLog, replay
from engine.rules import advance_to, submit
from engine.seed import load
from library.waiting import scheduler_enabled
from stories.agent_loop import AgentRun, play, write_artifacts


def seed():
    actors = [f'a{i}' for i in range(10)]
    return {'date': '2026-06-01', 'start_clock': 0,
            'places': [{'id': 'hall', 'name': 'Hall'}],
            'people': [{'id': a, 'name': a, 'parent': 'hall',
                        'identity': f'actor={a};', 'knows': actors + ['hall', f'paper{i}']}
                       for i, a in enumerate(actors)],
            'objects': [row for i, a in enumerate(actors) for row in (
                {'id': f'paper{i}', 'name': f'paper{i}', 'parent': a,
                 'state': {'portable': True, 'accepts': ['ink'], 'marks': []}},
                {'id': f'pen{i}', 'name': f'pen{i}', 'parent': a,
                 'state': {'portable': True, 'implement': 'ink'}})]}


class Background:
    def __init__(self, repeated_wait=False):
        self.counts = {}
        self.repeated_wait = repeated_wait
    def decide(self, messages, tools):
        actor = re.search(r'actor=(a[0-9]);', messages[0]['content']).group(1)
        n = self.counts.get(actor, 0)
        self.counts[actor] = n + 1
        if actor == 'a0':
            if n == 0 or self.repeated_wait:
                return Decision('wait', {'until': '+2' if self.repeated_wait else '+5', 'wake_on': 'direct'})
            return Decision('wait', {'until': '有新动静', 'wake_on': 'direct'})
        return Decision('write', {'target': 'paper' + actor[1:], 'text': f'{actor}:{n}'})


class DeadlinePriorityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.path = self.home/'seed.yml'
        self.path.write_text(yaml.safe_dump(seed()), encoding='utf8')
        self.order = tuple(f'a{i}' for i in range(10))

    def play(self, provider=None, **kw):
        run = play('mock', seed_path=self.path, order=self.order, title='deadline probe',
                   summary=lambda r: {'结局': '观察'}, turns_each=100,
                   provider=provider or Background(), time_aware=True,
                   interaction_priority=kw.pop('interaction_priority', True),
                   deadline_priority=kw.pop('deadline_priority', True), **kw)
        self.assertEqual(replay(lambda: load(self.path), run.log).digest(), run.world.digest())
        return run

    def checkpoint(self, actors=('a0',), until=5, streak=3, rotation=9, deadline=False):
        w, log = load(self.path), EventLog()
        blocked = {}
        token = scheduler_enabled.set(True)
        try:
            for actor in actors:
                receipt = submit(w, log, actor, 'wait', {'until': f'+{until-w.clock}', 'wake_on': 'direct'})
                self.assertTrue(receipt.ok, receipt.reason)
                blocked[actor] = {'mode': 'timed', 'until': until, 'wake_on': 'direct',
                                  'seen_event_count': len(log), 'seen_memory_count': len(w.memory[actor])}
        finally:
            scheduler_enabled.reset(token)
        advance_to(w, log, until)
        run = AgentRun('agent-mock', w, log, model='mock', order=self.order,
                       summary={'结局': '观察'}, perception_cursors={a: 0 for a in self.order},
                       scheduler={'enabled': True, 'rotation': rotation, 'blocked': blocked,
                                  'next_available': {a: 0 for a in self.order},
                                  'turns_by_actor': {a: 0 for a in self.order}, 'min_decision_interval': 1,
                                  'interaction': {'enabled': True, 'focus': 'a9',
                                                  'priority_streak': streak, 'episode_seen': []}})
        if deadline:
            run.scheduler['deadline'] = {'enabled': True, 'pending': [
                {'actor': a, 'until': until, 'seq': i, 'wait_event_id': i+1} for i, a in enumerate(actors)],
                'next_seq': len(actors), 'boost_used': {a: False for a in self.order}}
        out = self.home/('cp-' + str(len(list(self.home.glob('cp-*')))))
        write_artifacts(run, out, 'checkpoint')
        return out/'run.json'

    def test_ten_actor_baseline_focus_and_deadline_report_actual_latency(self):
        results = {}
        for mode, focus, deadline in [('rr', False, False), ('focus', True, False), ('deadline', True, True)]:
            run = self.play(Background(), interaction_priority=focus, deadline_priority=deadline, until_clock=100)
            wake = next(x for x in run.scheduler_log if x['kind'] == 'wake' and x['actor'] == 'a0')
            second = [x for x in run.items if x.get('kind') == 'turn' and x['actor'] == 'a0'][1]
            intervening = sum(x.get('kind') == 'turn' and wake['at'] <= x.get('started_at', -1) < second['started_at']
                              for x in run.items)
            results[mode] = (wake['at'], second['started_at'], second['started_at']-wake['at'], intervening)
        self.assertLessEqual(results['deadline'][3], 1)
        self.assertLess(results['deadline'][2], results['focus'][2])
        self.assertLess(results['deadline'][2], results['rr'][2])
        self.probe_results = results

    def test_one_forced_rr_then_single_due_actor_gets_opportunity(self):
        cp = self.checkpoint()
        run = self.play(MockProvider([]), resume_from=cp, until_clock=9)
        self.assertEqual([x['actor'] for x in run.items if x.get('kind') == 'turn'][:2], ['a9', 'a0'])
        selections = [x['selection'] for x in run.scheduler_log if x['kind'] == 'interaction_decision']
        self.assertEqual(selections[:2], ['round_robin', 'deadline'])

    def test_common_due_fifo_and_shared_priority_cap_under_focus_storm(self):
        cp = self.checkpoint(actors=('a0', 'a1', 'a2'), until=10)
        run = self.play(Background(), resume_from=cp, until_clock=35)
        selected = [x for x in run.scheduler_log if x['kind'] == 'interaction_decision']
        self.assertEqual([x['actor'] for x in selected if x['selection'] == 'deadline'][:3], ['a0', 'a1', 'a2'])
        self.assertTrue(all(x['priority_streak'] <= 3 for x in selected))
        self.assertIn('round_robin', [x['selection'] for x in selected])

    def test_short_wait_cannot_take_two_deadline_boosts_between_own_fair_turns(self):
        run = self.play(Background(repeated_wait=True), until_clock=180)
        used, boosts = False, 0
        for row in run.scheduler_log:
            if row['kind'] != 'interaction_decision' or row['actor'] != 'a0':
                continue
            if row['selection'] == 'round_robin':
                used = False
            elif row['selection'] == 'deadline':
                self.assertFalse(used)
                used, boosts = True, boosts+1
        self.assertGreater(boosts, 1)
        fair = {r['actor'] for r in run.scheduler_log if r['kind'] == 'interaction_decision'
                and r['selection'] == 'round_robin'}
        self.assertEqual(fair, set(self.order))

    def test_provider_failure_preserves_queue_credit_rotation_and_resume(self):
        cp = self.checkpoint(streak=0, deadline=True)
        initial = json.loads(cp.read_text(encoding='utf8'))['checkpoint']['scheduler']
        class Failure:
            def decide(self, *args):
                raise ProviderError('controlled')
        out = self.home/'failed'
        failed = self.play(Failure(), resume_from=cp, artifact_dir=out)
        self.assertEqual(failed.status, 'provider_failed')
        self.assertEqual(failed.scheduler['deadline'], initial['deadline'])
        self.assertEqual(failed.scheduler['rotation'], initial['rotation'])
        self.assertEqual(failed.scheduler['interaction'], initial['interaction'])
        resumed = self.play(MockProvider([]), resume_from=out/'run.json', until_clock=8)
        decisions = [x for x in resumed.scheduler_log if x['kind'] == 'interaction_decision']
        self.assertEqual((decisions[0]['actor'], decisions[0]['selection']), ('a0', 'deadline'))

    def test_parse_rejection_consumes_exposed_appointment_and_credit(self):
        cp = self.checkpoint(streak=0, deadline=True)
        class ParseThenFail:
            calls = 0
            def decide(self, *args):
                self.calls += 1
                if self.calls == 1:
                    raise DecisionParseError('unexecuted text')
                raise ProviderError('stop')
        run = self.play(ParseThenFail(), resume_from=cp)
        self.assertEqual(run.scheduler['deadline']['pending'], [])
        self.assertTrue(run.scheduler['deadline']['boost_used']['a0'])
        self.assertEqual(run.cursor, 1)

    def test_early_direct_interruption_exposure_consumes_future_reservation(self):
        class Provider:
            counts = {}
            def decide(self, messages, tools):
                actor = re.search(r'actor=(a[0-9]);', messages[0]['content']).group(1)
                n = self.counts.get(actor, 0)
                self.counts[actor] = n+1
                if actor == 'a0' and n == 0:
                    return Decision('wait', {'until': '+50', 'wake_on': 'direct'})
                if actor == 'a1':
                    return Decision('speak', {'to': 'a0', 'text': 'actual interruption'})
                return Decision('wait', {'until': '有新动静', 'wake_on': 'direct'})
        run = self.play(Provider(), until_clock=10)
        exposed = [r for r in run.scheduler_log if r['kind'] == 'deadline_exposed' and r['actor'] == 'a0']
        self.assertTrue(exposed)
        self.assertLess(exposed[0]['at'], 50)
        self.assertFalse(any(r['actor'] == 'a0' for r in run.scheduler['deadline']['pending']))
        self.assertFalse(any(r['kind'] == 'interaction_decision' and r['selection'] == 'deadline'
                             for r in run.scheduler_log))

    def test_flags_and_saved_state_cannot_silently_downgrade(self):
        with self.assertRaises(ValueError):
            self.play(interaction_priority=False)
        cp = self.checkpoint(deadline=True)
        with self.assertRaises(ValueError):
            self.play(resume_from=cp, deadline_priority=False)
        saved = json.loads(cp.read_text(encoding='utf8'))
        saved['checkpoint']['scheduler']['deadline']['pending'][0]['wait_event_id'] = 999
        cp.write_text(json.dumps(saved), encoding='utf8')
        with self.assertRaises(ValueError):
            self.play(resume_from=cp)

    def test_legacy_upgrade_only_backfills_current_timed_wait(self):
        cp = self.checkpoint(streak=0)
        class Failure:
            def decide(self, *args):
                raise ProviderError('stop before exposure')
        run = self.play(Failure(), resume_from=cp)
        self.assertEqual([r['actor'] for r in run.scheduler['deadline']['pending']], ['a0'])
        self.assertTrue(any(r['kind'] == 'runtime_upgrade' and r.get('to') == 'deadline_priority'
                            for r in run.scheduler_log))

    def test_future_blocked_and_unavailable_appointments_do_not_steal(self):
        cp = self.checkpoint(until=50, deadline=True)
        saved = json.loads(cp.read_text(encoding='utf8'))
        # Restore the actual pre-deadline world by replaying only the real wait.
        from engine.checkpoint import snapshot
        from engine.events import EventLog
        from engine.seed import load
        log = EventLog.from_json(saved['checkpoint']['state']['events'][:1])
        w = replay(lambda: load(self.path), log)
        saved['checkpoint']['state'] = snapshot(w, log)
        cp.write_text(json.dumps(saved), encoding='utf8')
        run = self.play(Background(), resume_from=cp, until_clock=12)
        self.assertFalse(any(x.get('kind') == 'turn' and x['actor'] == 'a0' for x in run.items))
        self.assertIn('a0', run.scheduler['blocked'])
        self.assertTrue(any(r['actor'] == 'a0' for r in run.scheduler['deadline']['pending']))
        cp = self.checkpoint(deadline=True)
        saved = json.loads(cp.read_text(encoding='utf8'))
        saved['checkpoint']['scheduler']['next_available']['a0'] = 100
        cp.write_text(json.dumps(saved), encoding='utf8')
        run = self.play(Background(), resume_from=cp, until_clock=14)
        self.assertFalse(any(x.get('kind') == 'turn' and x['actor'] == 'a0' for x in run.items))

    def test_used_credit_does_not_block_later_eligible_due_actor(self):
        cp = self.checkpoint(actors=('a0', 'a1'), until=10, streak=0, deadline=True)
        saved = json.loads(cp.read_text(encoding='utf8'))
        saved['checkpoint']['scheduler']['deadline']['boost_used']['a0'] = True
        cp.write_text(json.dumps(saved), encoding='utf8')
        run = self.play(Background(), resume_from=cp, until_clock=12)
        first = next(r for r in run.scheduler_log if r['kind'] == 'interaction_decision')
        self.assertEqual((first['actor'], first['selection']), ('a1', 'deadline'))
        self.assertTrue(any(r['actor'] == 'a0' for r in run.scheduler['deadline']['pending']))

    def test_explicit_cli_dependency_and_provenance_forwarding(self):
        from scripts import run_experiment as cli
        with patch('sys.stderr'), self.assertRaises(SystemExit) as failure:
            cli.main(['s7_campus_12d', '--deadline-priority'])
        self.assertEqual(failure.exception.code, 2)
        calls = []
        module = SimpleNamespace(DEFAULT_SEED=self.path,
                                 play_agents=lambda *a, **kw: calls.append(kw) or
                                 SimpleNamespace(status='quiescent', summary={}, spend={}))
        with patch.object(cli, 'gates'), patch.object(cli.importlib, 'import_module', return_value=module), \
                patch.object(cli.subprocess, 'run', return_value=SimpleNamespace(stdout='mock-commit')), \
                patch.object(builtins, 'print'):
            cli.main(['s7_campus_12d', '--interaction-priority', '--deadline-priority'])
        self.assertTrue(calls[0]['deadline_priority'])
        self.assertTrue(calls[0]['time_aware'])
        self.assertTrue(calls[0]['spend']['provenance']['deadline_priority'])
