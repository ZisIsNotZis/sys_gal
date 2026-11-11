"""Direct story commands dispatch through the real gated runner and persist failures."""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from engine.agent import Decision, ProviderError
from scripts import run_experiment

STORIES=('s1_last_bus','s2_borrow_note','s6_parcel_station','s7_campus_12d')


class FailsAfterOne:
    def __init__(self):self.calls=0
    def decide(self,messages,tools):
        self.calls+=1
        if self.calls==1:return Decision('wait',{})
        raise ProviderError('mock upstream retry budget exhausted')


class GatedStoryEntryTests(unittest.TestCase):
    def fixture_root(self, path):
        for name in STORIES:
            entry = path / 'stories' / name / 'agent_run.py'
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.write_text('# Story choice fixture; actual module is imported from this checkout.\n',encoding='utf-8')
        return path

    def invoke_failure(self,story,args):
        module=importlib.import_module('stories.'+story+'.agent_run')
        real_play=module.play_agents
        provider=FailsAfterOne()
        commands=[]
        def subprocess_result(command,**kwargs):
            commands.append(list(command))
            return SimpleNamespace(returncode=0,stdout='fixture-commit\n',stderr='')
        def local_play(*call_args,**kwargs):
            # Four readiness commands and the source commit lookup ran before any actor.
            self.assertEqual(len(commands),5)
            kwargs['provider']=provider
            return real_play(*call_args,**kwargs)
        with tempfile.TemporaryDirectory() as td:
            root=self.fixture_root(Path(td))
            with mock.patch.object(run_experiment,'ROOT',root), \
                 mock.patch.object(run_experiment.subprocess,'run',side_effect=subprocess_result), \
                 mock.patch.object(module,'play_agents',side_effect=local_play), \
                 mock.patch.object(module,'write_artifacts',side_effect=AssertionError('must not write artifacts twice')), \
                 mock.patch.dict(os.environ,{'V5_MODEL':'deepseek-flash'}), \
                 contextlib.redirect_stdout(io.StringIO()):
                status=module.main(args)
            self.assertEqual(status,2)
            self.assertEqual(provider.calls,2)
            runs=list((root/'stories'/story/'runs').iterdir())
            self.assertEqual(len(runs),1)
            out=runs[0]
            self.assertTrue(out.name.startswith('agent-'))
            self.assertEqual(sorted(p.name for p in out.iterdir()),['context.md','events.jsonl','run.json','transcript.md'])
            saved=json.loads((out/'run.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['status'],'provider_failed')
            self.assertEqual(saved['checkpoint']['cursor'],1)
            self.assertTrue(saved['checkpoint']['history'])
            self.assertTrue(saved['items'][-1]['request_messages'])
            self.assertTrue(saved['items'][-1]['request_tools'])
            self.assertTrue(saved['checkpoint']['state']['events'])
            self.assertEqual(saved['spend']['model'],'deepseek-flash')
            self.assertEqual(saved['spend']['pricing'],'not estimated')
            self.assertNotIn('input_cost_per_token',saved['spend'])
            self.assertNotIn('output_cost_per_token',saved['spend'])
            self.assertNotIn('spent_usd',saved['spend'])
            self.assertIn('上下文',(out/'context.md').read_text(encoding='utf-8'))
            self.assertEqual(commands[0][1:],['-m','unittest','discover','-s','tests','-p','test_*.py'])
            self.assertEqual(commands[1][1:],['scripts/v5_lint.py','--strict'])
            self.assertEqual(commands[2][1:],['scripts/anti_cheat.py','--verbose'])
            self.assertEqual(commands[3][1:],['scripts/pack_trajectory.py','check'])
            self.assertEqual(commands[-2][1:],['scripts/pack_trajectory.py','pack'])
            self.assertEqual(commands[-1][1:],['scripts/pack_trajectory.py','check'])
            return saved

    def test_every_legacy_model_turns_command_uses_gates_live_checkpoint_and_failure_exit(self):
        for story in STORIES:
            with self.subTest(story=story):
                saved=self.invoke_failure(story,['deepseek-flash','2','--tag','offline-cli'])
                self.assertEqual(saved['checkpoint']['turns_each'],2)
                self.assertEqual(saved['spend']['reasoning_effort'],'none')

    def test_modern_flags_reach_the_same_runner(self):
        saved=self.invoke_failure('s2_borrow_note',['--turns','3','--thinking','low',
                                                  '--until-clock','2000','--tag','modern'])
        self.assertEqual(saved['checkpoint']['turns_each'],3)
        self.assertEqual(saved['spend']['reasoning_effort'],'low')
        self.assertEqual(saved['observation']['until_clock'],2000)
        self.assertTrue(saved['checkpoint']['scheduler']['enabled'])

    def test_gate_failure_never_invokes_an_actor_or_creates_a_run(self):
        for story in STORIES:
            with self.subTest(story=story),tempfile.TemporaryDirectory() as td:
                module=importlib.import_module('stories.'+story+'.agent_run')
                self.fixture_root(Path(td))
                with mock.patch.object(run_experiment,'ROOT',Path(td)), \
                     mock.patch.object(run_experiment.subprocess,'run',side_effect=subprocess.CalledProcessError(1,['gate'])), \
                     mock.patch.object(module,'play_agents') as actor, \
                     mock.patch.dict(os.environ,{'V5_MODEL':'deepseek-flash'}):
                    with self.assertRaises(subprocess.CalledProcessError):
                        module.main(['deepseek-flash','2'])
                    actor.assert_not_called()
                self.assertEqual(list(Path(td).glob("stories/*/runs/agent-*")),[])

    def test_non_deepseek_model_is_rejected_before_gates_without_reusing_old_grant(self):
        for story in STORIES:
            with self.subTest(story=story):
                module=importlib.import_module('stories.'+story+'.agent_run')
                err=io.StringIO()
                with mock.patch.object(run_experiment,'main') as runner,contextlib.redirect_stderr(err):
                    self.assertEqual(module.main(['github_copilot/gpt-6-luna','2']),2)
                    runner.assert_not_called()
                self.assertIn('仅支持 deepseek-flash',err.getvalue())
                self.assertIn('授权和价格不会沿用',err.getvalue())

    def test_environment_model_is_not_silently_ignored(self):
        module=importlib.import_module('stories.s1_last_bus.agent_run')
        with mock.patch.dict(os.environ,{'V5_MODEL':'other-model'}), \
             mock.patch.object(run_experiment,'main') as runner,contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(module.main(['--turns','2']),2)
            runner.assert_not_called()

    def test_resume_flag_continues_saved_world_and_history_in_a_new_directory(self):
        saved=self.invoke_failure('s2_borrow_note',['deepseek-flash','2','--tag','prefix'])
        module=importlib.import_module('stories.s2_borrow_note.agent_run')
        real_play=module.play_agents
        with tempfile.TemporaryDirectory() as td:
            root=self.fixture_root(Path(td))
            prefix=root/'previous'/'run.json';prefix.parent.mkdir()
            prefix.write_text(json.dumps(saved,ensure_ascii=False),encoding='utf-8')
            original=prefix.read_bytes()
            def local_play(*args,**kwargs):
                kwargs['provider']=FailsAfterOne()
                return real_play(*args,**kwargs)
            with mock.patch.object(run_experiment,'ROOT',root), \
                 mock.patch.object(run_experiment.subprocess,'run',return_value=SimpleNamespace(stdout='fixture-commit')), \
                 mock.patch.object(module,'play_agents',side_effect=local_play), \
                 mock.patch.dict(os.environ,{'V5_MODEL':'deepseek-flash'}), \
                 contextlib.redirect_stdout(io.StringIO()):
                result=module.main(['--turns','3','--resume',str(prefix),'--tag','continued'])
            self.assertEqual(result,2)
            out=next((root/'stories'/'s2_borrow_note'/'runs').iterdir())
            resumed=json.loads((out/'run.json').read_text(encoding='utf-8'))
            self.assertEqual(resumed['checkpoint']['cursor'],2)
            events=saved['checkpoint']['state']['events']
            self.assertEqual(resumed['checkpoint']['state']['events'][:len(events)],events)
            self.assertEqual(resumed['checkpoint']['history']['jia'],saved['checkpoint']['history']['jia'])
            self.assertEqual(prefix.read_bytes(),original)
            self.assertNotEqual(resumed['run_id'],saved['run_id'])

    def test_historical_spend_helper_cannot_relabel_copilot_prices(self):
        from stories.s1_last_bus.agent_run import authorized_spend
        for model in ('deepseek-flash','github_copilot/gpt-6-luna'):
            with self.subTest(model=model),self.assertRaisesRegex(ValueError,'已经归档'):
                authorized_spend(model)


if __name__=='__main__':unittest.main()
