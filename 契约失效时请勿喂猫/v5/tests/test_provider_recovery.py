"""Provider protocol, complete session transactions and causal failure recovery."""
import urllib.error
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import library
from engine.agent import ChatProvider, Decision, MockProvider, ProviderError, agent_turn
from engine.events import EventLog
from engine.seed import load
from stories.agent_loop import play, write_artifacts
from stories.s2_borrow_note.scenario import DEFAULT_SEED, summary

class RecoveryTests(unittest.TestCase):
    def run_story(self, provider, **kw):
        return play('mock',seed_path=DEFAULT_SEED,order=('jia',),summary=summary,
                    title='协议探针',turns_each=kw.pop('turns_each',5),provider=provider,**kw)

    def test_history_is_whole_user_assistant_tool_transactions(self):
        world=load(DEFAULT_SEED); log=EventLog(); history={}
        provider=MockProvider([Decision('wait',{}) for _ in range(8)])
        for _ in range(8):
            turn=agent_turn(world,log,'jia',provider,history)
            roles=[m['role'] for m in turn.context['request_messages']]
            self.assertEqual(roles[1:-1],['user','assistant','tool']*((len(roles)-2)//3))
            self.assertEqual(roles[-1],'user')
        self.assertEqual(len(history['jia']),9)

    def test_local_credentials_and_failover(self):
        with mock.patch.dict('os.environ', {'V5_API_KEY':'test-secret'}):
            provider = ChatProvider.from_env('Qwen4-35B-A3B')
        self.assertNotIn('test-secret', repr(provider))
        errors = [TimeoutError()] * 12 + [urllib.error.HTTPError('url', 401, '', {}, None)]
        with mock.patch('urllib.request.urlopen', side_effect=errors) as http, mock.patch('engine.agent.time.sleep') as sleep:
            with self.assertRaises(ProviderError):
                provider.decide([], [])
        requests = [call.args[0] for call in http.call_args_list]
        self.assertEqual(len(requests), 13)
        self.assertEqual(len({r.host for r in requests}), 2)
        self.assertEqual(len({r.headers['Idempotency-key'] for r in requests}), 1)
        self.assertTrue(all(0 < c.args[0] <= 300 for c in sleep.call_args_list))

    def test_failure_preserves_request_and_resumes_same_event_prefix(self):
        class Fails:
            def __init__(self): self.n=0
            def decide(self,messages,tools):
                self.n+=1
                if self.n==3:raise ProviderError('probe')
                return Decision('wait',{})
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/'failed'
            failed=self.run_story(Fails(),artifact_dir=out)
            self.assertEqual(failed.status,'provider_failed')
            self.assertEqual(failed.cursor,2)
            boundary=failed.items[-1]
            self.assertTrue(boundary['request_messages'])
            self.assertTrue(boundary['request_tools'])
            saved=json.loads((out/'run.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['status'],'provider_failed')
            resumed=self.run_story(MockProvider([]),resume_from=out/'run.json',artifact_dir=Path(td)/'continued')
            baseline=self.run_story(MockProvider([]))
            self.assertEqual(resumed.world.digest(),baseline.world.digest())
            self.assertEqual(resumed.log.to_json(),baseline.log.to_json())
            self.assertEqual(resumed.history,baseline.history)
            self.assertEqual(resumed.log.to_json()[:len(failed.log)],failed.log.to_json())
            self.assertEqual(resumed.cursor,5)
            self.assertNotEqual(failed.run_id,resumed.run_id)

    def test_artifact_refresh_cannot_adopt_another_run_directory(self):
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/'owned'
            first=self.run_story(MockProvider([]),turns_each=1)
            second=self.run_story(MockProvider([]),turns_each=1)
            write_artifacts(first,out,'probe')
            with self.assertRaises(FileExistsError):write_artifacts(second,out,'probe',refresh=True)

    def test_item_context_is_the_before_action_block(self):
        run=self.run_story(MockProvider([Decision('unlock',{'target':'抽屉'})]),turns_each=1)
        item=run.items[0]
        self.assertEqual(item['context'],item['prompt']['block'])
        self.assertIn('锁着',item['context']['glance']['text'] if 'text' in item['context']['glance'] else json.dumps(item['context'],ensure_ascii=False))

class HTTPProtocolTests(unittest.TestCase):
    class Response:
        def __init__(self,payload): self.payload=payload
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def read(self): return json.dumps(self.payload).encode()

    def test_retry_accepts_one_local_decision_and_bills_once(self):
        with mock.patch.dict('os.environ', {'V5_API_KEY': 'fixture'}):
            provider = ChatProvider.from_env('Qwen4-35B-A3B')
        call = {'id': 'one', 'type': 'function', 'function': {'name': 'wait', 'arguments': '{}'}}
        reply = self.Response({'choices': [{'message': {'role': 'assistant', 'tool_calls': [call]}}],
                               'usage': {'prompt_tokens': 12, 'completion_tokens': 3}})
        busy = urllib.error.HTTPError('url', 503, '', {}, None)
        with mock.patch('urllib.request.urlopen', side_effect=[busy, reply]) as http, mock.patch('engine.agent.time.sleep'):
            run = play(provider.model, seed_path=DEFAULT_SEED, order=('jia',), summary=summary,
                       title='协议探针', turns_each=1, provider=provider)
        self.assertEqual((run.cursor, run.spend['turns_billed'], run.spend['total_tokens']), (1, 1, 15))
        first, second = http.call_args_list
        self.assertEqual(first.kwargs['timeout'], 7200)
        self.assertEqual(first.args[0].data, second.args[0].data)
        self.assertNotIn('thinking', json.loads(first.args[0].data))

    def test_non_thinking_payload_and_tool_id_round_trip(self):
        requests=[]
        def respond(request,timeout=None):
            requests.append(json.loads(request.data))
            return self.Response({"choices":[{"message":{"role":"assistant","content":None,
                "tool_calls":[{"id":"upstream-id","type":"function","function":{"name":"wait","arguments":"{}"}}]}}],
                "usage":{"prompt_tokens":12,"completion_tokens":3}})
        provider=ChatProvider('deepseek-flash',api_key='dummy',reasoning_effort='none')
        world=load(DEFAULT_SEED);history={}
        with mock.patch('urllib.request.urlopen',respond):
            turn=agent_turn(world,EventLog(),'jia',provider,history)
        self.assertEqual(requests[0]['reasoning_effort'],'none')
        self.assertFalse(requests[0]['parallel_tool_calls'])
        self.assertEqual(history['jia'][-1]['tool_call_id'],'upstream-id')
        self.assertEqual(turn.decision.usage['total_tokens'],15)

    def test_invalid_argument_shape_is_a_failed_turn_with_billed_usage(self):
        def respond(request,timeout=None):
            return self.Response({"choices":[{"message":{"tool_calls":[{"id":"bad","function":{"name":"wait","arguments":"[]"}}]}}],
                                  "usage":{"prompt_tokens":12,"completion_tokens":3}})
        provider=ChatProvider('deepseek-flash',api_key='dummy',retries=1)
        with mock.patch('urllib.request.urlopen',respond):
            run=play('deepseek-flash',seed_path=DEFAULT_SEED,order=('jia',),summary=summary,
                     title='协议探针',turns_each=1,provider=provider)
        self.assertFalse(run.items[0]['ok'])
        self.assertEqual(run.spend['total_tokens'],15)
        self.assertTrue(run.items[0]['request_messages'])

    def test_missing_credentials_still_write_failed_trace(self):
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/'failed'
            with mock.patch.dict('os.environ',{'V5_API_KEY':''}):
                run=play('Qwen4-35B-A3B',seed_path=DEFAULT_SEED,order=('jia',),summary=summary,
                         title='协议探针',turns_each=1,artifact_dir=out)
            self.assertEqual(run.status,'provider_failed')
            self.assertEqual(len(list(out.iterdir())),4)
            self.assertTrue(run.items[0]['request_tools'])

class RealLoopDeadlineTests(unittest.TestCase):
    def seed(self, destructive=True):
        return {
            "story": "deadline probe", "date": "2026-06-01", "start_clock": 600,
            "places": [
                {"id": "hall", "name": "门厅"},
                {"id": "room", "name": "内室", "parent": "hall", "state": {"door": "open"}},
                {"id": "other", "name": "侧室", "parent": "hall", "state": {"door": "closed"}},
            ],
            "people": [{"id": "actor", "name": "值班人", "parent": "hall",
                        "identity": "你正在值班。", "knows": ["hall", "room", "other"]}],
            "objects": [],
            "schedule": [{"at": 601, "effect": {
                "kind": "close" if destructive else "open",
                "place": "room" if destructive else "other"}}],
        }

    def loop(self, directory, destructive=True):
        import yaml
        seed_path=Path(directory)/'seed.yml'
        seed_path.write_text(yaml.safe_dump(self.seed(destructive),allow_unicode=True),encoding='utf-8')
        run=play('mock',seed_path=seed_path,order=('actor',),
                 summary=lambda r:{'结局':'探针结束','时刻':r.world.clock},title='期限探针',
                 turns_each=1,provider=MockProvider([Decision('move',{'target':'内室'})]),
                 artifact_dir=Path(directory)/'trace')
        return run,seed_path

    def test_real_loop_move_is_interrupted_by_closing_door_without_moving_actor(self):
        from engine.events import replay
        with tempfile.TemporaryDirectory() as td:
            run,seed_path=self.loop(td)
            self.assertFalse(run.receipts[0].ok)
            self.assertTrue(run.receipts[0].interrupted)
            self.assertEqual(run.world.clock,601)
            self.assertEqual(run.world.container('actor'),'hall')
            self.assertFalse(any(a.get('op')=='move' for a in run.log.events[-1].atoms))
            self.assertEqual([i['kind'] for i in run.items],['world','turn'])
            self.assertEqual([i['at'] for i in run.items],[601,601])
            turn=run.items[-1]
            self.assertEqual(turn['started_at'],600)
            self.assertEqual(turn['finished_at'],601)
            self.assertTrue(turn['interrupted'])
            self.assertEqual(turn['context'],turn['prompt']['block'])
            self.assertNotIn('门关上了',turn['prompt']['turn'])
            saved=(Path(td)/'trace'/'context.md').read_text(encoding='utf-8')
            self.assertIn('10:00',saved)
            self.assertEqual(replay(lambda:load(seed_path),run.log).digest(),run.world.digest())

    def test_non_destructive_event_does_not_double_count_action_time(self):
        from engine.events import replay
        with tempfile.TemporaryDirectory() as td:
            run,seed_path=self.loop(td,False)
            self.assertTrue(run.receipts[0].ok)
            self.assertFalse(run.receipts[0].interrupted)
            self.assertEqual(run.world.clock,602)
            self.assertEqual(run.world.container('actor'),'room')
            self.assertEqual([i['kind'] for i in run.items],['world','turn'])
            self.assertEqual([i['at'] for i in run.items],[601,602])
            self.assertEqual(run.items[-1]['started_at'],600)
            self.assertEqual(run.items[-1]['finished_at'],602)
            self.assertEqual(run.receipts[0].event.note['finished_at'],602)
            self.assertEqual(replay(lambda:load(seed_path),run.log).digest(),run.world.digest())

    def test_without_effect_injection_the_same_closing_door_does_not_interrupt(self):
        from engine.seed import build
        world=build(self.seed())
        turn=agent_turn(world,EventLog(),'actor',MockProvider([Decision('move',{'target':'内室'})]),{})
        self.assertTrue(turn.receipt.ok)
        self.assertEqual(world.container('actor'),'room')
        self.assertEqual(world.clock,602)

class MalformedCallSafetyTests(unittest.TestCase):
    def test_invalid_protocol_never_executes_or_mutates_world_and_preserves_request(self):
        import copy
        valid={"id":"safe-id","type":"function",
               "function":{"name":"unlock","arguments":json.dumps({"target":"抽屉"})}}
        cases={}
        cases['missing-id']=copy.deepcopy(valid);cases['missing-id'].pop('id')
        cases['empty-id']=copy.deepcopy(valid);cases['empty-id']['id']=' '
        cases['wrong-type']=copy.deepcopy(valid);cases['wrong-type']['type']='custom'
        cases['missing-required']=copy.deepcopy(valid);cases['missing-required']['function']['arguments']='{}'
        cases['non-string-param']=copy.deepcopy(valid);cases['non-string-param']['function']['arguments']='{"target":3}'
        cases['unknown-param']=copy.deepcopy(valid);cases['unknown-param']['function']['arguments']='{"target":"抽屉","invented":"x"}'
        cases['function-not-object']=copy.deepcopy(valid);cases['function-not-object']['function']='unlock'
        cases['name-not-string']=copy.deepcopy(valid);cases['name-not-string']['function']['name']=[]
        for label,call in cases.items():
            with self.subTest(label=label),tempfile.TemporaryDirectory() as td:
                def respond(request,timeout=None):
                    return HTTPProtocolTests.Response({"choices":[{"message":{"tool_calls":[call]}}],
                        "usage":{"prompt_tokens":10,"completion_tokens":2}})
                with mock.patch('urllib.request.urlopen',respond):
                    run=play('deepseek-flash',seed_path=DEFAULT_SEED,order=('jia',),summary=summary,
                        title='协议探针',turns_each=1,
                        provider=ChatProvider('deepseek-flash',api_key='dummy',retries=1),
                        artifact_dir=Path(td)/'trace')
                self.assertEqual(run.world.digest(),load(DEFAULT_SEED).digest())
                self.assertEqual(len(run.log),0)
                self.assertFalse(run.items[0]['ok'])
                self.assertEqual(run.items[0]['reason'],'模型的工具调用无法解析')
                self.assertEqual(run.spend['total_tokens'],12)
                self.assertTrue(run.items[0]['request_messages'])
                self.assertTrue(run.items[0]['request_tools'])
                saved=json.loads((Path(td)/'trace'/'run.json').read_text(encoding='utf-8'))
                self.assertEqual(saved['items'][0]['raw'],run.items[0]['raw'])

if __name__=='__main__':unittest.main()
