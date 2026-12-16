"""Bounded literal dialogue continuity, never a summary or relationship verdict."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.agent import ChatProvider, Decision, MockProvider, agent_turn
from engine.core import apply_atom
from engine.events import Event, EventLog
from engine.rules import REGISTRY, submit
from engine.seed import build
from engine.surface import block, direct_dialogues, render_block


def world():
    return build({'story':'dialogue','start_clock':0,
                  'places':[{'id':'room','name':'屋内'}],
                  'people':[{'id':a,'name':a,'parent':'room','knows':['a','b','c','paper','phone']} for a in ('a','b','c')],
                  'objects':[{'id':'paper','name':'纸页','parent':'room','state':{'marks':[{'ink':'ink','text':'普通正文'}]}},
                             {'id':'phone','name':'电话','parent':'room','state':{'line_to':'b'}}]})


class Response:
    def __init__(self, args): self.args=args
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def read(self):
        return json.dumps({'choices':[{'message':{'role':'assistant','content':None,
            'tool_calls':[{'id':'one','type':'function','function':{'name':'reflect','arguments':json.dumps(self.args)}}]}}]}).encode()


class DirectDialogueMemoryTests(unittest.TestCase):
    def setUp(self): self.w,self.log=world(),EventLog()

    def speak(self, actor='a', to='b', text='当时我实际说过的一句话。'):
        r=submit(self.w,self.log,actor,'speak',{'to':to,'text':text})
        self.assertTrue(r.ok,r.reason)
        return r

    def test_own_undirected_words_survive_movement_without_assigning_listeners(self):
        for i in range(5):
            result = submit(self.w, self.log, 'a', 'speak', {'text': f'旧话第{i}句'})
            self.assertTrue(result.ok)
        self.assertNotIn('own_speech', block(self.w, 'a', log=self.log))
        self.speak(text='只告诉一个人')
        for i in range(8):
            self.w.memory['a'].append([100+i, '走过一处地方'])
        restored = EventLog.from_json(self.log.to_json())
        ctx = block(self.w, 'a', log=restored)
        self.assertEqual(len(ctx['own_speech']), 4)
        self.assertNotIn('旧话第0句', render_block(ctx))
        self.assertIn('旧话第1句', render_block(ctx))
        self.assertNotIn('只告诉一个人', str(ctx['own_speech']))
        self.assertNotIn('own_speech', block(self.w, 'b', log=restored))

    def test_private_sender_receiver_keep_original_but_unhearing_witness_does_not(self):
        r=self.speak()
        self.assertIs(r.event.note['dialogue'],True)
        for actor in ('a','b'):
            self.assertIn('当时我实际说过的一句话。',' '.join(direct_dialogues(self.w,self.log,actor)))
        self.assertIn('听不清',str(self.w.memory['c']))
        self.assertEqual(direct_dialogues(self.w,self.log,'c'),[])
        before=self.w.digest(),copy.deepcopy(self.log.to_json())
        for _ in range(2): block(self.w,'b',log=self.log)
        self.assertEqual(before,(self.w.digest(),self.log.to_json()))

    def test_legacy_trait_backfill_requires_existing_actual_attention(self):
        r=self.speak()
        r.event.note.pop('dialogue')
        self.assertTrue(direct_dialogues(self.w,self.log,'b'))
        r.event.note.pop('attention')
        self.assertEqual(direct_dialogues(self.w,self.log,'a'),[])
        r.event.note['attention']=['c']
        # c did receive an incidental activity receipt, but old attention must
        # never be inferred; this test only asserts absence without metadata.
        r.event.note['dialogue']=False
        self.assertEqual(direct_dialogues(self.w,self.log,'c'),[])

    def test_read_announce_undirected_speech_and_empty_call_do_not_enter(self):
        for verb,args in (('read',{'target':'纸页'}),('announce',{'text':'公开广播'}),
                          ('speak',{'text':'普通公开说话'})):
            submit(self.w,self.log,'a',verb,args)
        self.w.unset_state('phone','line_to')
        submit(self.w,self.log,'a','call',{'text':'没有通话端'})
        self.assertEqual(direct_dialogues(self.w,self.log,'a'),[])
        self.assertNotIn('dialogue',self.log.events[-1].note)
        self.assertFalse(REGISTRY['announce'].direct_dialogue)
        for verb in ('speak','retell','call','promise','hail'):
            self.assertTrue(REGISTRY[verb].direct_dialogue)

    def test_actual_call_and_missing_recipient_receipt_boundary(self):
        r=submit(self.w,self.log,'a','call',{'text':'电话里的实际一句话'})
        self.assertTrue(r.ok,r.reason)
        self.assertTrue(r.event.note['dialogue'])
        self.assertIn('电话里的实际一句话',str(direct_dialogues(self.w,self.log,'b')))
        self.assertEqual(direct_dialogues(self.w,self.log,'c'),[])
        fake=Event(99,0,'intent','a','speak',({'op':'remember','e':'a','at':0,'v':'没有真实收件人'},),{'attention':['b']})
        self.assertEqual(direct_dialogues(self.w,EventLog.from_json([fake.to_json()]),'a'),[])

    def test_last_48_participating_events_survive_other_activity_and_no_name_merging(self):
        for i in range(51): self.speak(actor='a' if i%2 else 'c',text=f'定向原话{i}')
        for _ in range(60): submit(self.w,self.log,'c','read',{'target':'纸页'})
        rows=direct_dialogues(self.w,self.log,'b')
        self.assertEqual(len(rows),48)
        self.assertIn('定向原话3',rows[0])
        self.assertIn('定向原话50',rows[-1])
        self.assertEqual(len(direct_dialogues(self.w,self.log,'a')),25)

    def test_actual_user_and_low_protocol_accept_projected_original_as_reflection_source(self):
        self.speak()
        for _ in range(12): submit(self.w,self.log,'c','read',{'target':'纸页'})
        source=direct_dialogues(self.w,self.log,'b')[0]
        provider=ChatProvider('deepseek-flash',api_key='dummy',reasoning_effort='low',retries=1)
        args={'statement':'这是我听见的说法，暂不作结论。','source':source}
        with mock.patch('urllib.request.urlopen',return_value=Response(args)) as http:
            turn=agent_turn(self.w,self.log,'b',provider,{})
        self.assertTrue(turn.receipt.ok,turn.receipt.reason)
        request=json.loads(http.call_args.args[0].data)
        self.assertEqual(turn.context['turn'],render_block(turn.context['block']))
        self.assertEqual(request['messages'][-1]['content'],turn.context['turn'])
        self.assertIn(source,turn.context['turn'])
        self.assertIn('当时发言，不等于事实或如今立场',turn.context['turn'])

    def test_duplicate_visible_names_remain_separate_events(self):
        data={'places':[{'id':'r','name':'屋'}], 'people':[
            {'id':a,'name':'同名' if a in ('a','c') else '收件人','parent':'r','knows':['a','b','c']} for a in ('a','b','c')]}
        self.w=build(data)
        self.speak('a','b','第一人的原话')
        self.speak('c','b','第二人的原话')
        rows=direct_dialogues(self.w,self.log,'b')
        self.assertEqual(len(rows),2)
        self.assertIn('第一人的原话',rows[0])
        self.assertIn('第二人的原话',rows[1])


if __name__=='__main__': unittest.main()
