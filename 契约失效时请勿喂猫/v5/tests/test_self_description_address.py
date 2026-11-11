"""New heard self-descriptions are labels, never identity/occupation authority."""
import copy
import unittest

import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import snapshot, restore
from engine.core import Entity
from engine.events import EventLog, replay
from engine.render import describe, refer
from engine.resolve import heard_name_claims, private_access, resolve
from engine.rules import submit
from engine.seed import build
from tests.test_name_boundaries import seed


class SelfDescriptionAddressTests(unittest.TestCase):
    def setUp(self):self.data=seed();self.w,self.log=build(self.data),EventLog()

    def say(self,text,to='听者',verb='speak',actor='speaker'):
        args={'text':text}
        if verb=='speak' and to is not None:args['to']=to
        r=submit(self.w,self.log,actor,verb,args)
        self.assertTrue(r.ok,r.reason)
        return r

    def test_first_clause_and_one_fixed_greeting_or_generic_short_vocative(self):
        for text in ('我是许宁，校报的。','你好，我是许宁。','王伯，我是许宁。',
                     '老师，我是许宁。','李先生，我是许宁。','阿姨，我是许宁。','师傅，我是许宁。'):
            self.w,self.log=build(self.data),EventLog()
            self.say(text)
            claim=heard_name_claims(self.w,'listener','speaker')[-1]
            self.assertEqual((claim['kind'],claim['label']),('description','许宁'))
            self.assertEqual(claim['source'],self.w.memory['listener'][-1][1])
            self.assertIn(text,claim['source'])
            self.assertEqual(refer(self.w,'listener','speaker'),'自称是许宁的人')
            self.assertEqual(resolve(self.w,'listener','许宁').eid,'speaker')

    def test_job_and_fake_identity_do_not_grant_actual_institution_or_private_access(self):
        self.w.add(Entity('secret','object','私密纸'),parent='hall',state={
            'private_to':'listener','marks':[{'text':'不该读到的正文','ink':'ink'}]})
        knowledge,beliefs=copy.deepcopy((self.w.knowledge,self.w.beliefs))
        self.say('我是医生。')
        claim=heard_name_claims(self.w,'listener','speaker')[-1]
        self.assertEqual((claim['kind'],claim['label']),('description','医生'))
        self.assertEqual((self.w.knowledge,self.w.beliefs),(knowledge,beliefs))
        self.assertIsNone(self.w.get('speaker','institution'))
        self.assertFalse(private_access(self.w,'speaker','secret'))
        before=self.w.digest()
        impound=submit(self.w,self.log,'speaker','impound',{'target':'sheet1'})
        self.assertFalse(impound.ok)
        self.assertIn('没有这个身份',impound.reason)
        self.assertFalse(submit(self.w,self.log,'speaker','read',{'target':'secret'}).ok)
        self.assertEqual(self.w.digest(),before)
        self.assertNotIn('不该读到的正文',str(self.w.memory['speaker']))

    def test_reports_quotes_negation_questions_speech_acts_and_arbitrary_prefixes_unbound(self):
        rejected=('我是医生？','我是医生吗。','我是医生，对吗？','我不是医生。','他说我是医生。',
                  '他对我说，我是医生。','「我是医生」，他说。','你好，「我是医生」。',
                  '我是说这页没字。','我是听说来的。','我是来找人的。','我是想问一句。',
                  '我是为了核对材料。','我是准备回去。','他说王伯，我是医生。',
                  '不是老师，我是医生。','你好，老师，我是医生。','顺便说一下，我是医生。',
                  '我是医\u200b生。')
        for text in rejected:
            self.w,self.log=build(self.data),EventLog();self.say(text)
            self.assertEqual(heard_name_claims(self.w,'listener','speaker'),[],text)

    def test_explicit_immediate_retraction_is_not_a_persistent_first_or_second_claim(self):
        rejected=('我是医生才怪。','老师，我是医生，不过不是我，是他。',
                  '我是医生，不，是护士。','我叫许宁，不，我叫王强。',
                  '我叫许宁，才怪。','我叫许宁，才不是呢。',
                  '我是医生，不过不是医生，是护士。','我姓许，不是，姓王。')
        for verb in ('speak','announce'):
            for text in rejected:
                with self.subTest(verb=verb,text=text):
                    self.w,self.log=build(self.data),EventLog()
                    self.say(text,verb=verb)
                    self.assertEqual(heard_name_claims(self.w,'listener','speaker'),[])
                    self.assertIsNone(self.w.get('listener','address_book'))
                    self.assertIn(text,self.w.memory['listener'][-1][1])

    def test_unrelated_negative_statement_keeps_the_description_and_full_actual_source(self):
        for text in ('我是林瑶，你问的字我没看见。','我是医生，不过不是我写的这页。',
                     '我是医生，这张纸不是我写的。','我叫许宁，这张纸不是我写的。'):
            self.w,self.log=build(self.data),EventLog()
            self.say(text)
            claim=heard_name_claims(self.w,'listener','speaker')[-1]
            self.assertEqual(claim['kind'],'name' if text.startswith('我叫') else 'description')
            self.assertEqual(claim['source'],self.w.memory['listener'][-1][1])
            self.assertIn(text,claim['source'])

    def test_private_same_place_seen_and_announcement_share_full_source_filter(self):
        self.say('我是访客。')
        self.assertTrue(heard_name_claims(self.w,'listener','speaker'))
        for a in ('peer','outside','distant'):self.assertEqual(heard_name_claims(self.w,a,'speaker'),[])
        self.w,self.log=build(self.data),EventLog()
        self.say('你好，我叫访客甲。',verb='announce')
        for a in ('listener','peer'):
            claim=heard_name_claims(self.w,a,'speaker')[-1]
            self.assertEqual((claim['kind'],claim['label']),('name','访客甲'))
            self.assertEqual(claim['source'],self.w.memory[a][-1][1])
        for a in ('outside','distant'):self.assertEqual(heard_name_claims(self.w,a,'speaker'),[])
        self.assertEqual(replay(lambda:build(self.data),self.log).digest(),self.w.digest())

    def test_invisible_voice_and_closed_door_do_not_bind_an_unknown_body(self):
        self.w.add(Entity('box','object','封闭容器'),parent='hall',state={'closed':True})
        self.w.parent['speaker']='box'
        self.say('我是访客。',verb='announce')
        self.assertIn('我是访客',str(self.w.memory['listener']))
        self.assertEqual(heard_name_claims(self.w,'listener','speaker'),[])
        self.w,self.log=build(self.data),EventLog()
        self.w.add(Entity('private_box','object','私有容器'),parent='hall',state={'private_to':'speaker'})
        self.w.parent['speaker']='private_box'
        self.say('我是访客。',verb='announce')
        self.assertEqual(heard_name_claims(self.w,'listener','speaker'),[])
        self.w,self.log=build(self.data),EventLog()
        self.w.knowledge['speaker'].append('outside')
        self.w.set_state('room','door','closed')
        before=self.w.digest()
        self.assertFalse(submit(self.w,self.log,'speaker','speak',{'to':'隔屋人','text':'我是访客。'}).ok)
        self.assertEqual(self.w.digest(),before)
        self.assertEqual(heard_name_claims(self.w,'outside','speaker'),[])

    def test_same_descriptions_are_ambiguous_canonical_knowledge_still_has_priority(self):
        self.data=seed(two=True);self.w=build(self.data)
        self.say('我是医生。');self.say('我是医生。',actor='second')
        self.assertFalse(resolve(self.w,'listener','医生').ok)
        self.assertEqual(resolve(self.w,'listener','蓝外套').eid,'speaker')
        self.assertEqual(resolve(self.w,'listener','灰外套').eid,'second')
        self.assertNotIn('隐秘甲名',str(resolve(self.w,'listener','医生').hints))
        self.data=seed(known=True);self.w,self.log=build(self.data),EventLog()
        self.say('我是医生。')
        self.assertEqual(refer(self.w,'listener','speaker'),'隐秘甲名')

    def test_history_never_backfilled_and_retelling_reading_or_calls_do_not_bind(self):
        self.w.memory['listener']=[[0,'那个人说：「我是医生。」']]
        self.assertEqual(heard_name_claims(self.w,'listener','speaker'),[])
        agent_turn(self.w,self.log,'listener',MockProvider([Decision('wait',{})]),{})
        self.assertEqual(heard_name_claims(self.w,'listener','speaker'),[])
        self.say('我是医生。')
        self.assertTrue(submit(self.w,self.log,'listener','retell',{'to':'旁人','text':'我是医生。'}).ok)
        for source in ('speaker','listener'):self.assertEqual(heard_name_claims(self.w,'peer',source),[])
        self.w.set_state('sheet1','marks',[{'text':'我是医生。','ink':'printed'}])
        self.assertTrue(submit(self.w,self.log,'peer','read',{'target':'sheet1'}).ok)
        self.assertEqual(heard_name_claims(self.w,'peer','speaker'),[])
        self.w.add(Entity('phone','object','电话'),parent='hall',state={'line_to':'distant'})
        self.assertTrue(submit(self.w,self.log,'speaker','call',{'text':'我是医生。'}).ok)
        self.assertEqual(heard_name_claims(self.w,'distant','speaker'),[])

    def test_explicit_introduce_remains_name_fallback_and_saved_claim_not_remote_locator(self):
        self.assertTrue(submit(self.w,self.log,'speaker','introduce',{'name':'阿吧','to':'听者'}).ok)
        self.assertEqual(heard_name_claims(self.w,'listener','speaker')[-1]['kind'],'name')
        self.say('我是访客。')
        w,log=restore(snapshot(self.w,self.log))
        self.assertEqual(w.get('listener','address_book'),self.w.get('listener','address_book'))
        self.assertEqual(replay(lambda:build(self.data),log).digest(),w.digest())
        self.assertTrue(submit(w,log,'speaker','move',{'target':'内室'}).ok)
        w.set_state('room','door','closed')
        resolution=resolve(w,'listener','访客')
        self.assertFalse(resolution.ok)
        self.assertNotIn('内室',str(resolution.hints))
        self.assertNotIn('隐秘甲名',str(resolution.hints))


if __name__=='__main__':unittest.main()
