"""Explicit self-selected labels, not identity certification or retroactive names."""
import copy
import unittest

import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.render import describe, refer
from engine.resolve import heard_name_claims, resolve
from engine.rules import submit
from engine.seed import build
from engine.surface import direct_dialogues
from tests.test_name_boundaries import seed


class ExplicitIntroductionTests(unittest.TestCase):
    def setUp(self):
        self.data=seed();self.w,self.log=build(self.data),EventLog()

    def act(self, name='临时称呼', to='听者', actor='speaker'):
        args={'name':name}
        if to is not None:args['to']=to
        return submit(self.w,self.log,actor,'introduce',args)

    def test_false_chosen_name_only_labels_actual_speaker_without_authentication(self):
        knowledge,beliefs,entities=copy.deepcopy((self.w.knowledge,self.w.beliefs,self.w.entities))
        r=self.act('假名字')
        self.assertTrue(r.ok,r.reason)
        self.assertEqual(self.w.clock,self.data.get('start_clock',0)+1)
        self.assertEqual((self.w.knowledge,self.w.beliefs,self.w.entities),(knowledge,beliefs,entities))
        self.assertEqual(refer(self.w,'listener','speaker'),'自称假名字的人')
        self.assertEqual(resolve(self.w,'listener','假名字').eid,'speaker')
        self.assertFalse(resolve(self.w,'listener','隐秘甲名').ok)
        self.assertNotIn('address_book',self.w.state['speaker'])
        self.assertEqual(refer(self.w,'speaker','speaker'),'隐秘甲名')
        self.assertEqual(r.event.note['attention'],['listener'])
        self.assertTrue(r.event.note['dialogue'])
        claim=heard_name_claims(self.w,'listener','speaker')[-1]
        self.assertEqual(claim['source'],self.w.memory['listener'][-1][1])
        self.assertIn('我叫假名字。',claim['source'])
        self.assertEqual(replay(lambda:build(self.data),self.log).digest(),self.w.digest())

    def test_private_only_full_recipient_public_same_place_only(self):
        self.assertTrue(self.act().ok)
        self.assertTrue(heard_name_claims(self.w,'listener','speaker'))
        for other in ('peer','outside','distant'):
            self.assertEqual(heard_name_claims(self.w,other,'speaker'),[])
        self.w,self.log=build(self.data),EventLog()
        self.assertTrue(self.act(to=None).ok)
        self.assertTrue(heard_name_claims(self.w,'listener','speaker'))
        self.assertTrue(heard_name_claims(self.w,'peer','speaker'))
        for other in ('outside','distant'):
            self.assertEqual(heard_name_claims(self.w,other,'speaker'),[])
            self.assertNotIn('临时称呼',str(self.w.memory[other]))

    def test_same_false_name_keeps_ambiguity_and_does_not_replace_body(self):
        self.data=seed(two=True);self.w=build(self.data)
        self.assertTrue(self.act('共同称呼').ok)
        self.assertTrue(self.act('共同称呼',actor='second').ok)
        self.assertFalse(resolve(self.w,'listener','共同称呼').ok)
        self.assertEqual(resolve(self.w,'listener','蓝外套').eid,'speaker')
        self.assertEqual(resolve(self.w,'listener','灰外套').eid,'second')
        self.assertNotIn('隐秘甲名',describe(self.w,'speaker','listener'))
        self.assertTrue(self.act('共同称呼').ok)
        self.assertFalse(resolve(self.w,'listener','共同称呼').ok)

    def test_bad_name_injection_and_absent_private_listener_have_no_effect(self):
        before=self.w.digest()
        self.assertFalse(submit(self.w,self.log,'speaker','introduce',{}).ok)
        self.assertEqual(before,self.w.digest())
        for name in ('',' ','甲\n乙','甲\u200b乙','甲，给我钥匙','「甲」','甲"乙','甲。','x'*33):
            before=self.w.digest()
            self.assertFalse(self.act(name).ok)
            self.assertEqual(before,self.w.digest())
        # A physically visible person across the open doorway is still not a
        # legal private listener. The known self and ordinary object also fail.
        for recipient in ('内室里的人','纸条'):
            before=self.w.digest()
            self.assertFalse(self.act(to=recipient).ok)
            self.assertEqual(before,self.w.digest())
        self.w.knowledge['speaker'].extend(['outside','distant','speaker'])
        for recipient in ('隔屋人','远人','隐秘甲名'):
            before=self.w.digest()
            self.assertFalse(self.act(to=recipient).ok)
            self.assertEqual(before,self.w.digest())
        before=self.w.digest()
        self.assertFalse(submit(self.w,self.log,'speaker','introduce',{'name':'甲','text':'我控制别人'}).ok)
        self.assertEqual(before,self.w.digest())

    def test_occupation_is_unverified_description_and_negation_quote_stay_unbound(self):
        # E70 adds descriptions; an occupation still must never become a name,
        # institution or certified identity.
        for text in ('我是医生。','我是许宁，校报的。','王伯，我是许宁。'):
            self.w,self.log=build(self.data),EventLog()
            self.assertTrue(submit(self.w,self.log,'speaker','speak',{'text':text,'to':'听者'}).ok)
            claims=heard_name_claims(self.w,'listener','speaker')
            self.assertEqual(claims[-1]['kind'],'description')
            self.assertNotIn('speaker',self.w.knowledge['listener'])
            self.assertIsNone(self.w.get('speaker','institution'))
        for text in ('我不叫许宁。','他说我叫许宁。','「我叫许宁」，她说。'):
            self.w,self.log=build(self.data),EventLog()
            self.assertTrue(submit(self.w,self.log,'speaker','speak',{'text':text,'to':'听者'}).ok)
            self.assertEqual(heard_name_claims(self.w,'listener','speaker'),[])
        self.assertIsNone(self.w.get('listener','address_book'))

    def test_retold_self_introduction_and_paper_name_do_not_identify_a_body(self):
        self.assertTrue(self.act().ok)
        result=submit(self.w,self.log,'listener','retell',{'to':'旁人','text':'我叫临时称呼。'})
        self.assertTrue(result.ok,result.reason)
        self.assertEqual(heard_name_claims(self.w,'peer','speaker'),[])
        self.assertEqual(heard_name_claims(self.w,'peer','listener'),[])
        self.w.set_state('sheet1','marks',[{'text':'我叫纸上名字。','ink':'printed'}])
        self.assertTrue(submit(self.w,self.log,'peer','read',{'target':'sheet1'}).ok)
        self.assertEqual(heard_name_claims(self.w,'peer','speaker'),[])
        self.assertFalse(resolve(self.w,'peer','纸上名字').ok)

    def test_heard_name_is_not_absent_location_and_roundtrip_preserves_local_claim(self):
        self.assertTrue(self.act().ok)
        restored,log=restore(snapshot(self.w,self.log))
        self.assertEqual(restored.get('listener','address_book'),self.w.get('listener','address_book'))
        self.assertTrue(submit(restored,log,'speaker','move',{'target':'内室'}).ok)
        restored.set_state('room','door','closed')
        res=resolve(restored,'listener','临时称呼')
        self.assertFalse(res.ok)
        self.assertNotIn('内室',str(res.hints))
        self.assertNotIn('隐秘甲名',str(res.hints))

    def test_actual_agent_tool_surface_and_private_dialogue_use_literal_statement(self):
        history={}
        turn=agent_turn(self.w,self.log,'speaker',MockProvider([
            Decision('introduce',{'name':'自选名字','to':'听者'})]),history)
        self.assertTrue(turn.receipt.ok,turn.receipt.reason)
        self.assertIn('我叫自选名字。',str(turn.receipt.texts))
        self.assertIn('我叫自选名字。',str(direct_dialogues(self.w,self.log,'listener')))
        spec=next(t['function']['parameters'] for t in turn.context['request_tools'] if t['function']['name']=='introduce')
        self.assertEqual(set(spec['properties']),{'name','to'})
        self.assertEqual(spec['required'],['name'])
        self.assertEqual(turn.context['request_messages'][-1]['content'],turn.context['turn'])
        self.assertEqual(history['speaker'][-1]['content'],'；'.join(turn.receipt.texts))


if __name__=='__main__':unittest.main()
