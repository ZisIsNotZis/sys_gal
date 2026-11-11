"""Restricted retelling uses a person's received version, never a global rumor counter."""
from __future__ import annotations
import copy
import unittest
import library
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build
from engine.surface import JUDGMENT_PREFIX


ORIGINAL='包在门边，标签贴歪了，钥匙没找着，我会再核对。'
FIRST='包在门边，标签贴歪了，钥匙没找着……'
SECOND='包在门边，标签贴歪了……'
THIRD='包在门边……'


def seed():
    ids=['z','a','b','c','d','outside','hall','room','paper']
    return {'story':'retell provenance probe','date':'2026-06-08','start_clock':600,
        'places':[{'id':'hall','name':'大厅'},
                  {'id':'room','name':'门厅内室','parent':'hall','state':{'door':'open'}}],
        'people':[{'id':p,'name':name,'parent':'room' if p=='outside' else 'hall','knows':ids}
                  for p,name in [('z','讲述人'),('a','甲'),('b','乙'),('c','丙'),('d','丁'),('outside','隔屋人')]],
        'objects':[{'id':'paper','name':'记录纸','parent':'a',
                    'state':{'marks':[{'text':ORIGINAL,'ink':'printed'}]}}]}


def quoted(text):
    return text[text.find('「')+1:text.rfind('」')]


class RetellProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.data=seed();self.world=build(self.data);self.log=EventLog()

    def speak_to(self,actor,to,text=ORIGINAL):
        result=submit(self.world,self.log,actor,'speak',{'to':to,'text':text})
        self.assertTrue(result.ok,result.reason)
        return result

    def retell(self,actor,to=None,text=ORIGINAL,about='包'):
        args={'text':text}
        if about is not None:args['about']=about
        if to is not None:args['to']=to
        return submit(self.world,self.log,actor,'retell',args)

    def assert_replay(self):
        self.assertEqual(replay(lambda:build(self.data),self.log).digest(),self.world.digest())

    def test_independent_original_recipient_is_not_affected_by_previous_retailer(self):
        self.speak_to('z','甲');self.speak_to('z','丁')
        first=self.retell('a','乙');other=self.retell('d','丙')
        self.assertTrue(first.ok);self.assertTrue(other.ok)
        self.assertEqual(quoted(first.texts[0]),FIRST)
        self.assertEqual(quoted(other.texts[0]),FIRST)
        self.assertFalse(any(k.startswith('retold:') for k in self.world.flags))
        self.assert_replay()

    def test_actual_received_versions_degrade_one_clause_per_transfer(self):
        self.speak_to('z','甲')
        original_memory=copy.deepcopy(self.world.memory['a'])
        first=self.retell('a','乙')
        second=self.retell('b','丙',text=FIRST)
        third=self.retell('c','丁',text=SECOND)
        self.assertTrue(all(r.ok for r in (first,second,third)))
        self.assertEqual([quoted(r.texts[0]) for r in (first,second,third)],[FIRST,SECOND,THIRD])
        for result,actor,receiver,version in [(first,'a','b',FIRST),(second,'b','c',SECOND),(third,'c','d',THIRD)]:
            self.assertIn('「'+version+'」',next(a['v'] for a in result.event.atoms
                                               if a.get('op')=='remember' and a['e']==receiver))
            self.assertEqual(quoted(result.texts[0]),version)
        self.assertEqual(self.world.memory['a'][:len(original_memory)],original_memory)
        self.assert_replay()

    def test_repeating_from_same_original_does_not_use_own_previous_retell_as_extra_hop(self):
        self.speak_to('z','甲')
        first=self.retell('a','乙');again=self.retell('a','乙')
        self.assertEqual(quoted(first.texts[0]),FIRST)
        self.assertEqual(quoted(again.texts[0]),FIRST)
        self.assert_replay()

    def test_legacy_global_topic_counter_is_ignored_and_preserved(self):
        self.world.flags['retold:包']=99
        self.speak_to('z','甲')
        result=self.retell('a','乙')
        self.assertTrue(result.ok)
        self.assertEqual(quoted(result.texts[0]),FIRST)
        self.assertEqual(self.world.flags['retold:包'],99)
        self.assertFalse(any(a.get('op')=='flag' for a in result.event.atoms))

    def test_fabricated_text_with_matching_topic_is_rejected_without_mutation(self):
        self.speak_to('z','甲')
        before=self.world.digest();memories=copy.deepcopy(self.world.memory)
        result=self.retell('a','乙',text='包已经被他偷走了。',about='包')
        self.assertFalse(result.ok)
        self.assertIn('完整原文',result.reason)
        self.assertTrue(result.hints)
        self.assertEqual(self.world.digest(),before)
        self.assertEqual(self.world.memory,memories)
        self.assertEqual(result.event.atoms,())
        self.assert_replay()

    def test_about_must_belong_to_the_exact_same_source_not_another_memory(self):
        self.speak_to('z','甲',text='包在门边。')
        self.speak_to('z','甲',text='钥匙没找着。')
        before=self.world.digest()
        result=self.retell('a','乙',text='包在门边。',about='钥匙')
        self.assertFalse(result.ok)
        self.assertEqual(self.world.digest(),before)
        self.assert_replay()

    def test_unreceived_private_words_cannot_be_retold(self):
        self.speak_to('z','乙')
        self.assertFalse(any(ORIGINAL in text for _,text in self.world.memory['a']))
        before=self.world.digest()
        result=self.retell('a','丙')
        self.assertFalse(result.ok)
        self.assertEqual(self.world.digest(),before)
        self.assert_replay()

    def test_substring_or_spliced_quotes_are_not_complete_sources(self):
        self.speak_to('z','甲')
        for text in ('包在门边','标签贴歪了，钥匙没找着','包在门边，我会再核对。'):
            with self.subTest(text=text):
                before=self.world.digest();result=self.retell('a','乙',text=text)
                self.assertFalse(result.ok)
                self.assertEqual(self.world.digest(),before)
        self.assert_replay()

    def test_exact_read_payload_is_permitted_but_unread_paper_is_not(self):
        before=self.world.digest();self.assertFalse(self.retell('a','乙').ok)
        self.assertEqual(self.world.digest(),before)
        read=submit(self.world,self.log,'a','read',{'target':'记录纸'})
        self.assertTrue(read.ok)
        result=self.retell('a','乙')
        self.assertTrue(result.ok)
        self.assertEqual(quoted(result.texts[0]),FIRST)
        self.assert_replay()

    def test_complete_sensory_receipt_can_forward_its_single_quote_payload(self):
        self.speak_to('z','甲')
        receipt=self.world.memory['a'][-1][1]
        result=self.retell('a','乙',text=receipt)
        self.assertTrue(result.ok)
        self.assertEqual(quoted(result.texts[0]),FIRST)
        self.assert_replay()

    def test_complete_raw_unquoted_perception_is_compatible(self):
        self.world.memory['a'].append([599,'收件人改口了'])
        result=self.retell('a','乙',text='收件人改口了',about='收件人')
        self.assertTrue(result.ok)
        self.assertEqual(quoted(result.texts[0]),'收件人改口了……')

    def test_judgment_and_recollection_views_do_not_create_fresh_sources(self):
        for row in (JUDGMENT_PREFIX+'{"statement":"包在门边。","source":"无"}',
                    '【回想记录】当时有人说：「包在门边。」'):
            with self.subTest(row=row):
                self.world.memory['a']=[[599,row]]
                before=self.world.digest()
                self.assertFalse(self.retell('a','乙',text='包在门边。').ok)
                self.assertFalse(self.retell('a','乙',text=row).ok)
                self.assertEqual(self.world.digest(),before)

    def test_ordinary_speak_remains_free_to_assert_false_or_new_words(self):
        result=submit(self.world,self.log,'a','speak',{'to':'乙','text':'包已经交付了。'})
        self.assertTrue(result.ok)
        self.assertEqual(self.world.container('paper'),'a')
        self.assert_replay()

    def test_private_and_public_acoustic_boundaries_still_apply_with_valid_source(self):
        self.speak_to('z','甲')
        before=self.world.digest();remote=self.retell('a','隔屋人')
        self.assertFalse(remote.ok)
        self.assertIn('不在同一处',remote.reason)
        self.assertEqual(self.world.digest(),before)
        public=self.retell('a')
        self.assertTrue(public.ok)
        outside=' '.join(t for _,t in self.world.memory['outside'])
        self.assertNotIn(FIRST,outside)
        self.assertIn('听不清内容',outside)
        self.assert_replay()

    def test_single_remaining_clause_does_not_accumulate_ellipsis(self):
        self.speak_to('z','甲',text=THIRD)
        first=self.retell('a','乙',text=THIRD)
        again=self.retell('b','丙',text=THIRD)
        self.assertTrue(first.ok);self.assertTrue(again.ok)
        self.assertEqual(quoted(first.texts[0]),THIRD)
        self.assertEqual(quoted(again.texts[0]),THIRD)
        self.assert_replay()


if __name__=='__main__':unittest.main()
