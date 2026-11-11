"""Speech form is an explicit opt-in condition, independent of identity and facts."""
from __future__ import annotations
import contextlib
import copy
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import yaml
import library
from engine.prompt import EVERYDAY_SPEECH_GUIDANCE, system_prompt, tool_specs, turn_message
from engine.rules import REGISTRY
from engine.seed import build
from scripts import run_experiment

ROOT=Path(__file__).resolve().parents[1]


def world():
    return build({'date':'2026-06-08','start_clock':600,
        'places':[{'id':'room','name':'屋内'}],
        'people':[{'id':'a','name':'值班人','parent':'room','identity':'你在这里等人。'},
                  {'id':'b','name':'来客','parent':'room','identity':'你有自己的安排。'}]})


class SpeechStylePromptTests(unittest.TestCase):
    def test_baseline_bytes_match_prechange_golden_with_unset_or_explicit_mode(self):
        # Captured from unmodified 50efb11 using this fixed world and two-verb table.
        expected='f137c04f96cfa03b30e0ca685863974b592c47f0047348a37874f17d3925e655'
        w=world()
        with mock.patch.dict(REGISTRY,{name:REGISTRY[name] for name in ('speak','wait')},clear=True):
            with mock.patch.dict(os.environ,{'V5_SPEECH_STYLE':'baseline'}):
                baseline=system_prompt(w,'a')
            with mock.patch.dict(os.environ):
                os.environ.pop('V5_SPEECH_STYLE',None)
                self.assertEqual(system_prompt(w,'a'),baseline)
        self.assertEqual(hashlib.sha256(baseline.encode('utf-8')).hexdigest(),expected)

    def test_everyday_only_appends_global_guidance_and_keeps_identity_context_tools_and_world(self):
        w=world();before=w.digest();identities=copy.deepcopy(w.entities)
        context=turn_message(w,'a');tools=tool_specs()
        for actor in ('a','b'):
            with self.subTest(actor=actor):
                with mock.patch.dict(os.environ,{'V5_SPEECH_STYLE':'baseline'}):
                    baseline=system_prompt(w,actor)
                with mock.patch.dict(os.environ,{'V5_SPEECH_STYLE':'everyday'}):
                    changed=system_prompt(w,actor)
                    self.assertEqual(turn_message(w,'a'),context)
                    self.assertEqual(tool_specs(),tools)
                self.assertEqual(changed,baseline+'\n\n'+EVERYDAY_SPEECH_GUIDANCE)
                self.assertIn(w.entities[actor].identity,changed)
        self.assertEqual(w.entities,identities)
        self.assertEqual(w.digest(),before)

    def test_guidance_contains_no_registered_story_names_or_emotional_outcome_goals(self):
        for path in (ROOT/'stories').glob('*/seed.yml'):
            data=yaml.safe_load(path.read_text(encoding='utf-8'))
            for section in ('places','people','objects'):
                for row in data.get(section,[]):
                    name=row.get('name','')
                    if len(name)>=2:
                        self.assertNotIn(name,EVERYDAY_SPEECH_GUIDANCE)
        for goal in ('暧昧','表白','安慰','愤怒','温暖','恋爱','拥抱'):
            self.assertNotIn(goal,EVERYDAY_SPEECH_GUIDANCE)


class SpeechStyleCLITests(unittest.TestCase):
    def test_cli_explicit_mode_and_default_are_recorded_and_keep_gates_unique_paths_pack_check(self):
        module=importlib.import_module('stories.s1_last_bus.agent_run')
        captured=[];commands=[]
        def process(command,**kwargs):
            commands.append(list(command))
            return SimpleNamespace(returncode=0,stdout='fixture-commit\n')
        def actor(model,**kwargs):
            w=world();digest=w.digest()
            captured.append({'mode':os.environ['V5_SPEECH_STYLE'],
                'provenance':copy.deepcopy(kwargs['spend']['provenance']),
                'prompt':system_prompt(w,'a'),'out':kwargs['artifact_dir']})
            self.assertEqual(w.digest(),digest)
            self.assertTrue(kwargs['time_aware'])
            return SimpleNamespace(status='turn_limit',summary={'结局':'测试观察窗'},spend={})
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);entry=root/'stories'/'s1_last_bus'/'agent_run.py'
            entry.parent.mkdir(parents=True);entry.write_text('# CLI fixture\n',encoding='utf-8')
            output=io.StringIO()
            with mock.patch.object(run_experiment,'ROOT',root), \
                 mock.patch.object(run_experiment.subprocess,'run',side_effect=process), \
                 mock.patch.object(run_experiment.time,'strftime',return_value='20261112T000000'), \
                 mock.patch.object(module,'play_agents',side_effect=actor), \
                 mock.patch.dict(os.environ,{'V5_SPEECH_STYLE':'everyday'}), \
                 contextlib.redirect_stdout(output):
                self.assertEqual(run_experiment.main(['s1_last_bus','--turns','1','--speech-style','everyday']),0)
                # An inherited everyday mode must not change the default CLI condition.
                self.assertEqual(run_experiment.main(['s1_last_bus','--turns','1']),0)
            self.assertEqual([c['mode'] for c in captured],['everyday','baseline'])
            self.assertEqual([c['provenance']['speech_style'] for c in captured],['everyday','baseline'])
            self.assertEqual(captured[0]['prompt'],captured[1]['prompt']+'\n\n'+EVERYDAY_SPEECH_GUIDANCE)
            self.assertNotEqual(captured[0]['out'],captured[1]['out'])
            self.assertTrue(all(p['out'].parent==entry.parent/'runs' for p in captured))
            reports=[json.loads(line) for line in output.getvalue().splitlines()]
            self.assertEqual([r['speech_style'] for r in reports],['everyday','baseline'])
            for offset in (0,7):
                self.assertEqual(commands[offset][1:],['-m','unittest','discover','-s','tests','-p','test_*.py'])
                self.assertEqual(commands[offset+1][1:],['scripts/v5_lint.py','--strict'])
                self.assertEqual(commands[offset+2][1:],['scripts/anti_cheat.py','--verbose'])
                self.assertEqual(commands[offset+3][1:],['scripts/pack_trajectory.py','check'])
                self.assertEqual(commands[offset+5][1:],['scripts/pack_trajectory.py','pack'])
                self.assertEqual(commands[offset+6][1:],['scripts/pack_trajectory.py','check'])
            self.assertEqual(list(root.glob('stories/*/runs/*')),[],'no provider or trajectory was run for this configuration test')

    def test_invalid_style_is_rejected_before_gates_or_actor_dispatch(self):
        with mock.patch.object(run_experiment,'gates') as gates, \
             mock.patch.object(run_experiment.importlib,'import_module') as actor, \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                run_experiment.main(['s1_last_bus','--speech-style','romantic'])
            self.assertEqual(error.exception.code,2)
            gates.assert_not_called();actor.assert_not_called()


if __name__=='__main__':unittest.main()
