"""A received required-tool failure is terminal evidence, not a transport retry."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import library  # noqa: F401
from engine.agent import ChatProvider, ProviderError, ProviderReadinessError, agent_turn
from engine.events import EventLog
from engine.prompt import tool_specs
from engine.seed import load
from stories.agent_loop import play
from stories.s2_borrow_note.scenario import DEFAULT_SEED, summary
from tests.test_protocol_feedback import Response, call


class PaidReadinessTests(unittest.TestCase):
    def provider(self):
        return ChatProvider('deepseek-flash', api_key='SECRET_KEY',
                            reasoning_effort='none', retries=3, timeout=7)

    def test_none_text_and_empty_calls_are_received_paid_once_and_terminal(self):
        for calls in (None, []):
            message = {'role': 'assistant', 'content': 'visible answer',
                       'reasoning_content': 'PRIVATE_SENTINEL'}
            if calls is not None:
                message['tool_calls'] = calls
            world, log, history = load(DEFAULT_SEED), EventLog(), {}
            before = world.digest()
            with patch('urllib.request.urlopen', return_value=Response(message)) as http:
                with self.assertRaises(ProviderReadinessError) as caught:
                    agent_turn(world, log, 'jia', self.provider(), history)
            error = caught.exception
            self.assertIsInstance(error, ProviderError)
            self.assertEqual(http.call_count, 1)
            self.assertEqual(error.usage['total_tokens'], 28)
            self.assertEqual(error.context['response_message'], message)
            self.assertEqual(json.loads(error.raw), {k: v for k, v in message.items() if k != 'reasoning_content'})
            self.assertEqual(error.metadata['kind'], 'required_tool_missing')
            self.assertEqual(error.metadata['attempts'], 1)
            self.assertFalse(error.metadata['retry_budget_exhausted'])
            self.assertTrue(error.metadata['response_received'])
            self.assertFalse(error.metadata['usage_unknown'])
            self.assertEqual(world.digest(), before)
            self.assertEqual(len(log), 0)
            self.assertEqual([x['role'] for x in history['jia']], ['user', 'assistant', 'user'])
            self.assertNotIn('tool_calls', history['jia'][1])
            self.assertEqual(history['jia'][1]['reasoning_content'], 'PRIVATE_SENTINEL')

    def test_failed_four_artifacts_checkpoint_charge_and_private_response_survive(self):
        message = {'role': 'assistant', 'content': 'visible answer',
                   'reasoning_content': 'PRIVATE_SENTINEL', 'tool_calls': []}
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'failed'
            baseline = load(DEFAULT_SEED)
            with patch('urllib.request.urlopen', return_value=Response(message)) as http:
                run = play('deepseek-flash', seed_path=DEFAULT_SEED, order=('jia',),
                           summary=summary, title='paid readiness', turns_each=2,
                           provider=self.provider(), artifact_dir=home,
                           time_aware=True, interaction_priority=True, deadline_priority=True)
            self.assertEqual(http.call_count, 1)
            self.assertEqual(run.status, 'provider_failed')
            self.assertEqual(run.world.digest(), baseline.digest())
            self.assertEqual(run.cursor, 0)
            self.assertEqual(len(run.log), 0)
            self.assertEqual(run.spend['turns_billed'], 1)
            self.assertEqual(run.spend['total_tokens'], 28)
            self.assertEqual(len(list(home.iterdir())), 4)
            saved_text = (home / 'run.json').read_text(encoding='utf-8')
            saved = json.loads(saved_text)
            item = saved['items'][-1]
            self.assertEqual(item['prompt']['response_message'], message)
            self.assertEqual(saved['checkpoint']['history']['jia'][1]['reasoning_content'], 'PRIVATE_SENTINEL')
            self.assertEqual(saved['checkpoint']['cursor'], 0)
            self.assertEqual(saved['checkpoint']['scheduler']['rotation'], 0)
            self.assertNotIn('重试预算耗尽', item['reason'])
            self.assertFalse(saved['failure']['provider_failure']['retry_budget_exhausted'])
            self.assertNotIn('SECRET_KEY', saved_text)
            self.assertEqual(json.loads((home / 'events.jsonl').read_text(encoding='utf-8')), [])
            for name in ('context.md', 'transcript.md'):
                text = (home / name).read_text(encoding='utf-8')
                self.assertNotIn('PRIVATE_SENTINEL', text)
                if name == 'context.md':
                    self.assertIn('visible answer', text)

    def test_timeout_retries_same_request_and_records_real_exhaustion(self):
        requests = []
        def timeout(request, timeout=None):
            requests.append(request.data)
            raise TimeoutError('SECRET_KEY')
        with patch('urllib.request.urlopen', timeout), patch('engine.agent.time.sleep'):
            with self.assertRaises(ProviderError) as caught:
                self.provider().decide([{'role': 'user', 'content': 'request'}], tool_specs())
        error = caught.exception
        self.assertEqual(len(requests), 3)
        self.assertTrue(all(x == requests[0] for x in requests))
        self.assertEqual(error.metadata['kind'], 'transport_exhausted')
        self.assertEqual(error.metadata['attempts'], 3)
        self.assertTrue(error.metadata['retry_budget_exhausted'])
        self.assertEqual(error.metadata['cause_type'], 'TimeoutError')
        self.assertEqual(error.usage, {})
        self.assertNotIn('SECRET_KEY', str(error))

    def test_http_nonretry_rejection_is_not_budget_exhaustion(self):
        with patch('urllib.request.urlopen', side_effect=HTTPError('url', 400, 'SECRET_KEY', {}, None)) as http:
            with self.assertRaises(ProviderError) as caught:
                self.provider().decide([{'role': 'user', 'content': 'request'}], tool_specs())
        error = caught.exception
        self.assertEqual(http.call_count, 1)
        self.assertEqual(error.metadata['kind'], 'http_rejected')
        self.assertEqual(error.metadata['attempts'], 1)
        self.assertFalse(error.metadata['retry_budget_exhausted'])
        self.assertEqual(error.metadata['http_status'], 400)
        self.assertNotIn('SECRET_KEY', str(error))

    def test_unknown_metadata_does_not_claim_budget_exhaustion_or_exposure(self):
        error = ProviderError('fixture')
        self.assertIsNone(error.metadata['retry_budget_exhausted'])
        self.assertIsNone(error.metadata['response_received'])
        self.assertIsNone(error.metadata['attempts'])

    def test_absent_usage_is_unknown_not_fabricated_zero_charge(self):
        class MissingUsage(Response):
            def read(self):
                return json.dumps({'choices': [{'message': {'role': 'assistant', 'content': 'answer'}}]}).encode()
        with patch('urllib.request.urlopen', return_value=MissingUsage(None)) as http:
            with self.assertRaises(ProviderReadinessError) as caught:
                self.provider().decide([{'role': 'user', 'content': 'request'}], tool_specs())
        self.assertEqual(http.call_count, 1)
        self.assertTrue(caught.exception.metadata['usage_unknown'])
        self.assertEqual(caught.exception.usage, {})

    def test_low_text_remains_paid_parse_failure_then_can_act(self):
        provider = self.provider()
        provider.reasoning_effort = 'low'
        replies = [Response({'role': 'assistant', 'content': 'not yet'}),
                   Response({'role': 'assistant', 'tool_calls': [call(name='wait', arguments='{}')]})]
        with patch('urllib.request.urlopen', side_effect=replies) as http:
            run = play('deepseek-flash', seed_path=DEFAULT_SEED, order=('jia',),
                       summary=summary, title='low continuation', turns_each=2, provider=provider)
        self.assertEqual(http.call_count, 2)
        self.assertEqual(run.status, 'turn_limit')
        self.assertEqual(run.cursor, 2)
        self.assertEqual(run.spend['turns_billed'], 2)
        self.assertFalse(run.items[0]['ok'])
        self.assertEqual(run.items[0]['reason'], '模型的工具调用无法解析')
        self.assertEqual(len(run.log), 1)

    def test_http_and_timeout_failed_trace_reasons_distinguish_known_boundaries(self):
        for error, kind, exhausted in [(TimeoutError('SECRET_KEY'), 'transport_exhausted', True),
                                       (HTTPError('url', 400, 'SECRET_KEY', {}, None), 'http_rejected', False)]:
            with patch('urllib.request.urlopen', side_effect=error), patch('engine.agent.time.sleep'):
                run = play('deepseek-flash', seed_path=DEFAULT_SEED, order=('jia',),
                           summary=summary, title='failure boundary', turns_each=1, provider=self.provider())
            self.assertEqual(run.status, 'provider_failed')
            self.assertEqual(run.failure['provider_failure']['kind'], kind)
            self.assertEqual('重试预算耗尽' in run.items[0]['reason'], exhausted)
            self.assertNotIn('SECRET_KEY', json.dumps(run.failure))
            self.assertEqual(run.cursor, 0)
            self.assertEqual(run.history, {})


if __name__ == '__main__':
    unittest.main()
