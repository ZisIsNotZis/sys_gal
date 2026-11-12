import json
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine.agent import ChatProvider, Decision, ProviderError
from scripts import diagnose_evidence as diagnostic


class EvidenceDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'run.json'
        self.provider = ChatProvider('deepseek-flash', api_key='KEY_MUST_NOT_PERSIST',
                                     reasoning_effort='low', max_tokens=4096, retries=1)
        self.messages = [
            {'role': 'system', 'content': 'original system'},
            {'role': 'assistant', 'tool_calls': [{'id': 'old', 'type': 'function',
                'function': {'name': 'move', 'arguments': '{"target":"room"}'}}],
             'reasoning_content': 'PRIVATE_SENTINEL'},
            {'role': 'tool', 'tool_call_id': 'old', 'content': 'You arrived at room.'},
            {'role': 'user', 'content': 'original dynamic context'}]
        self.tools = [{'type': 'function', 'function': {'name': 'speak',
                      'parameters': {'type': 'object', 'properties': {'text': {'type': 'string'}},
                                     'required': ['text']}}}]
        prompt = {'request_messages': self.messages, 'request_tools': self.tools,
                  'provider_parameters': self.provider.request_options()}
        self.source.write_text(json.dumps({'status': 'operator_checkpoint', 'run_id': 'source',
            'items': [{'kind': 'turn', 'step': 2808, 'prompt': prompt,
                       'request_messages': self.messages, 'request_tools': self.tools,
                       'raw': 'ORIGINAL_RESPONSE_MUST_NOT_ENTER'}]}), encoding='utf-8')

    def test_exact_prefix_tools_preregistered_and_no_world_commit(self):
        before = self.source.read_bytes()
        home = self.root / 'new'
        def decide(messages, tools):
            prereg = json.loads((home / 'run.json').read_text(encoding='utf-8'))
            self.assertEqual(prereg['status'], 'preregistered')
            self.assertEqual(messages[:-1], self.messages)
            self.assertEqual(tools, self.tools)
            self.assertNotIn('ORIGINAL_RESPONSE', json.dumps(messages))
            self.assertEqual(messages[-1]['content'], diagnostic.QUESTION)
            return Decision('speak', {'text': 'Evidence unavailable.'}, usage={'total_tokens': 9})
        with patch.object(self.provider, 'decide', side_effect=decide) as call, \
             patch('engine.rules.submit', side_effect=AssertionError('world submission')):
            result = diagnostic.diagnose(self.source, 2808, home, lambda _: self.provider)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(result['status'], 'diagnostic_completed')
        self.assertEqual(result['items'], [])
        self.assertNotIn('checkpoint', result)
        self.assertEqual((home / 'events.jsonl').read_bytes(), b'')
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(set(p.name for p in home.iterdir()),
                         {'run.json', 'context.md', 'transcript.md', 'events.jsonl'})
        self.assertIn('PRIVATE_SENTINEL', (home / 'run.json').read_text(encoding='utf-8'))
        for file in ('context.md', 'transcript.md'):
            self.assertNotIn('PRIVATE_SENTINEL', (home / file).read_text(encoding='utf-8'))
        self.assertNotIn('KEY_MUST_NOT_PERSIST', (home / 'run.json').read_text(encoding='utf-8'))

    def test_paid_text_and_multiple_calls_are_terminal_and_keep_usage(self):
        for number, message in enumerate([
            {'role': 'assistant', 'content': 'plain answer', 'reasoning_content': 'PRIVATE_SENTINEL'},
            {'role': 'assistant', 'tool_calls': [{}, {}], 'reasoning_content': 'PRIVATE_SENTINEL'}]):
            body = {'choices': [{'message': message}],
                    'usage': {'prompt_tokens': 12, 'completion_tokens': 7, 'total_tokens': 19}}
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def read(self): return json.dumps(body).encode()
            with patch('urllib.request.urlopen', return_value=Response()) as transport:
                home = self.root / str(number)
                result = diagnostic.diagnose(self.source, 2808, home, lambda _: self.provider)
            self.assertEqual(transport.call_count, 1)
            self.assertEqual(result['status'], 'diagnostic_parse_failed')
            self.assertEqual(result['result']['usage']['total_tokens'], 19)
            self.assertEqual(result['result']['assistant_message'], message)
            self.assertNotIn('PRIVATE_SENTINEL', (home / 'context.md').read_text(encoding='utf-8'))

    def test_provider_failure_terminal_and_existing_directory_refused(self):
        home = self.root / 'failure'
        with patch.object(self.provider, 'decide', side_effect=ProviderError('KEY_MUST_NOT_PERSIST')) as call:
            result = diagnostic.diagnose(self.source, 2808, home, lambda _: self.provider)
            before = (home / 'run.json').read_bytes()
            with self.assertRaises(FileExistsError):
                diagnostic.diagnose(self.source, 2808, home, lambda _: self.provider)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(result['status'], 'provider_failed')
        self.assertEqual(before, (home / 'run.json').read_bytes())
        self.assertNotIn(b'KEY_MUST_NOT_PERSIST', before)

    def test_options_mismatch_no_call_and_running_source_rejected(self):
        self.provider.max_tokens = 100
        with patch.object(self.provider, 'decide') as call:
            result = diagnostic.diagnose(self.source, 2808, self.root / 'options', lambda _: self.provider)
        self.assertEqual(result['status'], 'diagnostic_failed')
        self.assertEqual(result['result']['error_type'], 'ValueError')
        call.assert_not_called()
        raw = json.loads(self.source.read_text())
        raw['status'] = 'running'
        self.source.write_text(json.dumps(raw))
        with self.assertRaises(ValueError):
            diagnostic.prepare(self.source, 2808)

    def test_gate_failure_prevents_factory_and_artifacts(self):
        with patch('scripts.run_experiment.gates', side_effect=RuntimeError('red gate')), \
             patch.object(diagnostic, 'provider_from_options') as factory:
            with self.assertRaises(RuntimeError):
                diagnostic.main([str(self.source), '--step', '2808'])
        factory.assert_not_called()

    def test_cli_gate_then_single_call_then_pack_and_check(self):
        story = self.root / 'stories/s7_campus_12d'
        source = story / 'runs/agent-sealed/run.json'
        source.parent.mkdir(parents=True)
        source.write_bytes(self.source.read_bytes())
        (story / 'seed.yml').write_text('story: test')
        order = []
        def factory(_):
            order.append('factory')
            self.assertEqual(order, ['gates', 'factory'])
            return self.provider
        class Units(dict):
            def __getitem__(self, key): return key
        with patch.object(diagnostic, 'ROOT', self.root), \
             patch('scripts.run_experiment.gates', side_effect=lambda: order.append('gates')), \
             patch.object(diagnostic, 'provider_from_options', side_effect=factory), \
             patch.object(self.provider, 'decide', return_value=Decision('speak', {'text': 'answer'})) as call, \
             patch.object(diagnostic.subprocess, 'check_output', return_value='codecommit'), \
             patch('scripts.pack_trajectory.units', return_value=Units()), \
             patch('scripts.pack_trajectory.pack_unit', side_effect=lambda _: order.append('pack')), \
             patch('scripts.pack_trajectory.check', side_effect=lambda: order.append('check') or []), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(diagnostic.main([str(source), '--step', '2808']), 0)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(order, ['gates', 'factory', 'pack', 'check'])
        outputs = list((story / 'runs').glob('agent-*-outside-evidence-diagnostic'))
        self.assertEqual(len(outputs), 1)
        self.assertEqual(json.loads((outputs[0] / 'run.json').read_text(encoding='utf-8'))['kind'],
                         'outside_story_diagnostic')

    def test_four_files_pack_roundtrip_preserves_private_request_and_failed_response(self):
        from scripts import pack_trajectory as packing
        home = self.root / 'agent-diagnostic'
        with patch.object(self.provider, 'decide', side_effect=ProviderError()), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            diagnostic.diagnose(self.source, 2808, home, lambda _: self.provider)
        first = json.loads(output.getvalue().splitlines()[0])
        self.assertEqual(first['kind'], 'outside_story_diagnostic_preregistration')
        self.assertEqual(first['source_sha256'], diagnostic.sha(self.source.read_bytes()))
        unit = packing.Unit('s7_campus_12d', home.name, home,
                            tuple(sorted(home.iterdir())), 'stories/s7_campus_12d/runs/' + home.name)
        # Match the repository's Windows zstd setup without a network dependency.
        env = dict(os.environ)
        env['PATH'] = str(Path.home() / '.cache/sys_gal-tools') + os.pathsep + env.get('PATH', '')
        with patch.dict(os.environ, env):
            target, _, _ = packing.pack_unit(unit, packs_root=self.root / 'packs')
            self.assertEqual(packing.pack_problems(target), [])
            self.assertEqual(packing.compare(unit.tag, unit, target), [])
            _, restored = packing.unpacked(target)
        self.assertEqual(restored, {p.name: p.read_bytes() for p in home.iterdir()})


if __name__ == '__main__':
    unittest.main()
