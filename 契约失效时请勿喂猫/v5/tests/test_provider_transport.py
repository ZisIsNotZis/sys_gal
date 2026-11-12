"""Transport retries preserve one request; paid protocol decisions are not retried."""
import copy
import http.client
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine.agent import ChatProvider, DecisionParseError, MockProvider, agent_turn
from engine.events import EventLog
from engine.seed import load
from stories.agent_loop import play
from stories.s2_borrow_note.scenario import DEFAULT_SEED, summary


def payload(calls=1, text=False):
    message = {'role': 'assistant', 'content': '暂不行动' if text else None}
    if not text:
        message['tool_calls'] = [
            {'id': f'call-{i}', 'type': 'function',
             'function': {'name': 'wait', 'arguments': '{}'}} for i in range(calls)]
    return {'choices': [{'message': message}],
            'usage': {'prompt_tokens': 12, 'completion_tokens': 3, 'total_tokens': 15}}


class Response:
    def __init__(self, data): self.data = data
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(self.data).encode('utf-8')


class ProviderTransportTests(unittest.TestCase):
    def provider(self, **kw):
        return ChatProvider('deepseek-flash', api_key='credential-must-not-appear',
                            retries=3, **kw)

    def test_transient_transport_classes_retry_identical_body_without_mutating_history(self):
        for error in (http.client.RemoteDisconnected, http.client.BadStatusLine,
                      http.client.IncompleteRead, ConnectionResetError, BrokenPipeError):
            with self.subTest(error=error.__name__):
                world, log, history = load(DEFAULT_SEED), EventLog(), {}
                requests = []
                def respond(request, timeout=None):
                    requests.append(request.data)
                    if len(requests) == 1:
                        raise error(b'partial') if error is http.client.IncompleteRead else error('disconnect')
                    return Response(payload())
                with patch('urllib.request.urlopen', respond), patch('time.sleep'):
                    turn = agent_turn(world, log, 'jia', self.provider(), history)
                self.assertTrue(turn.receipt.ok)
                self.assertEqual(len(requests), 2)
                self.assertEqual(requests[0], requests[1])
                self.assertEqual([x['role'] for x in history['jia']], ['user', 'assistant', 'tool'])
                self.assertEqual(turn.decision.usage['total_tokens'], 15)
                self.assertEqual(len(log), 1)

    def test_exhaustion_is_terminal_saved_failure_with_original_request_and_no_secret(self):
        with tempfile.TemporaryDirectory() as td:
            requests = []
            def fail(request, timeout=None):
                requests.append(request.data)
                raise http.client.RemoteDisconnected('credential-must-not-appear')
            with patch('urllib.request.urlopen', fail), patch('time.sleep'):
                run = play('deepseek-flash', seed_path=DEFAULT_SEED, order=('jia',),
                           summary=summary, title='transport', turns_each=2,
                           provider=self.provider(), artifact_dir=Path(td)/'failed')
            saved_text = (Path(td)/'failed'/'run.json').read_text(encoding='utf-8')
            saved = json.loads(saved_text)
            self.assertEqual(saved['status'], 'provider_failed')
            self.assertEqual(len(requests), 3)
            self.assertTrue(all(x == requests[0] for x in requests))
            self.assertEqual(run.cursor, 0)
            self.assertEqual(len(run.log), 0)
            self.assertEqual(run.history, {})
            self.assertTrue(saved['items'][-1]['request_messages'])
            self.assertTrue(saved['items'][-1]['request_tools'])
            self.assertIn('RemoteDisconnected', saved_text)
            self.assertNotIn('credential-must-not-appear', saved_text)
            self.assertNotIn('Authorization', saved_text)

    def test_incomplete_response_read_retries_same_existing_session_without_partial_commit(self):
        world, log, history = load(DEFAULT_SEED), EventLog(), {}
        agent_turn(world, log, 'jia', MockProvider([]), history)
        old_history, old_digest = copy.deepcopy(history), world.digest()
        requests = []
        class Partial(Response):
            def read(self): raise http.client.IncompleteRead(b'partial secret body')
        def respond(request, timeout=None):
            self.assertEqual(history, old_history)
            self.assertEqual(world.digest(), old_digest)
            self.assertEqual(len(log), 1)
            requests.append(request.data)
            return Partial({}) if len(requests) == 1 else Response(payload())
        with patch('urllib.request.urlopen', respond), patch('time.sleep'):
            agent_turn(world, log, 'jia', self.provider(reasoning_effort='low'), history)
        self.assertEqual(requests[0], requests[1])
        self.assertEqual(history['jia'][:3], old_history['jia'])
        self.assertEqual(len(history['jia']), 6)
        self.assertEqual(len(log), 2)

    def test_paid_text_or_multiple_tools_are_not_retried(self):
        for data in (payload(text=True), payload(calls=2)):
            with self.subTest(data=data):
                provider = self.provider(reasoning_effort='low')
                with patch('urllib.request.urlopen', return_value=Response(data)) as send, patch('time.sleep'):
                    with self.assertRaises(DecisionParseError) as caught:
                        provider.decide([{'role': 'user', 'content': 'act'}], [])
                self.assertEqual(send.call_count, 1)
                self.assertEqual(caught.exception.usage['total_tokens'], 15)

    def test_nontransport_programming_failure_is_not_swallowed(self):
        messages = [{'role': 'user', 'content': 'act'}]
        before = copy.deepcopy(messages)
        with patch('urllib.request.urlopen', side_effect=RuntimeError('local bug')) as send:
            with self.assertRaisesRegex(RuntimeError, 'local bug'):
                self.provider().decide(messages, [])
        self.assertEqual(send.call_count, 1)
        self.assertEqual(messages, before)


if __name__ == '__main__':
    unittest.main()
