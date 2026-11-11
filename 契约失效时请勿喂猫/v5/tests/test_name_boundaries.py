"""A received self-name is a local label claim, never canonical identity."""
from __future__ import annotations
import copy
import unittest
import library
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.render import describe, refer
from engine.resolve import heard_name_claims, resolve
from engine.rules import Ctx, REGISTRY, submit
from engine.seed import build


def seed(*, two=False, same_looks=False, known=False):
    ids=['hall','room','far','listener','peer','outside','distant','speaker','second']
    people=[{'id':'listener','name':'听者','parent':'hall','knows':['hall','room','peer']+(['speaker'] if known else [])},
            {'id':'peer','name':'旁人','parent':'hall','knows':['listener','hall','room']},
            {'id':'outside','name':'隔屋人','parent':'room','knows':['hall','room']},
            {'id':'distant','name':'远人','parent':'far','knows':['hall','far']},
            {'id':'speaker','name':'隐秘甲名','parent':'hall','prose':'穿蓝外套的人',
             'knows':['listener','peer','hall','room']}]
    if two:
        people.append({'id':'second','name':'隐秘乙名','parent':'hall',
                       'prose':'穿蓝外套的人' if same_looks else '穿灰外套的人',
                       'knows':['listener','peer','hall','room']})
    return {'story':'name boundary probe','date':'2026-06-08','start_clock':600,
        'places':[{'id':'hall','name':'大厅'},
                  {'id':'room','name':'内室','parent':'hall','state':{'door':'open'}},
                  {'id':'far','name':'远间'}],
        'people':people,
        'objects':[{'id':'sheet1','name':'纸条','parent':'hall'},
                   {'id':'sheet2','name':'纸条','parent':'hall'}]}


class NameBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.data=seed();self.w=build(self.data);self.log=EventLog()

    def introduce(self, text='我叫许宁。', to='听者', actor='speaker'):
        args={'text':text}
        if to is not None:args['to']=to
        return submit(self.w,self.log,actor,'speak',args)

    def assert_replay(self):
        self.assertEqual(replay(lambda:build(self.data),self.log).digest(),self.w.digest())

    def test_hail_real_agent_turn_does_not_reveal_canonical_name_or_write_know(self):
        before=copy.deepcopy(self.w.knowledge)
        turn=agent_turn(self.w,self.log,'listener',MockProvider([
            Decision('hail',{'who':'穿蓝外套的人','text':'等一下。'})]),{})
        self.assertTrue(turn.receipt.ok)
        self.assertEqual(self.w.knowledge,before)
        self.assertFalse(any(a['op']=='know' for a in turn.receipt.event.atoms))
        self.assertEqual(refer(self.w,'listener','speaker'),'那个人')
        self.assertNotIn('隐秘甲名',describe(self.w,'speaker','listener'))
        self.assertFalse(resolve(self.w,'listener','隐秘甲名').ok)
        self.assert_replay()

    def test_heard_self_claim_can_address_actual_body_without_certifying_true_name(self):
        prior_beliefs=copy.deepcopy(self.w.beliefs)
        intro=self.introduce()
        self.assertTrue(intro.ok,intro.reason)
        self.assertEqual(self.w.beliefs,prior_beliefs)
        claims=heard_name_claims(self.w,'listener','speaker')
        self.assertEqual(claims[-1]['label'],'许宁')
        self.assertEqual(claims[-1]['source'],self.w.memory['listener'][-1][1])
        self.assertEqual(claims[-1]['speaker'],'speaker')
        self.assertNotIn('speaker',self.w.knowledge['listener'])
        self.assertEqual(resolve(self.w,'listener','许宁').eid,'speaker')
        self.assertEqual(resolve(self.w,'listener','自称许宁的人').eid,'speaker')
        self.assertFalse(resolve(self.w,'listener','隐秘甲名').ok)
        self.assertEqual(refer(self.w,'listener','speaker'),'自称许宁的人')
        reply=agent_turn(self.w,self.log,'listener',MockProvider([
            Decision('speak',{'to':'自称许宁的人','text':'你好。'})]),{})
        self.assertTrue(reply.receipt.ok,reply.receipt.reason)
        self.assertNotIn('隐秘甲名',' '.join(reply.receipt.texts))
        self.assert_replay()

    def test_private_self_claim_reaches_only_actual_full_word_recipient(self):
        self.assertTrue(self.introduce().ok)
        self.assertTrue(heard_name_claims(self.w,'listener','speaker'))
        for other in ('peer','outside','distant'):
            self.assertEqual(heard_name_claims(self.w,other,'speaker'),[])
            self.assertNotIn('许宁',describe(self.w,'speaker',other))
        self.assert_replay()

    def test_public_intro_visible_through_open_door_does_not_teach_inaudible_label(self):
        self.assertTrue(self.introduce(to=None).ok)
        self.assertTrue(heard_name_claims(self.w,'listener','speaker'))
        self.assertTrue(heard_name_claims(self.w,'peer','speaker'))
        self.assertEqual(heard_name_claims(self.w,'outside','speaker'),[])
        self.assertEqual(heard_name_claims(self.w,'distant','speaker'),[])
        self.assertNotIn('许宁',' '.join(t for _,t in self.w.memory['outside']))
        self.assert_replay()

    def test_claims_are_private_state_not_a_public_description_of_the_listener(self):
        self.assertTrue(self.introduce().ok)
        self.assertNotIn('许宁',describe(self.w,'listener','peer'))
        self.assertNotIn('address_book',describe(self.w,'listener','peer'))

    def test_multiple_unknown_generic_people_are_not_chosen_by_id_and_true_names_do_not_leak(self):
        w=build(seed(two=True))
        result=resolve(w,'listener','那个人')
        self.assertFalse(result.ok)
        self.assertIn('不止一个',result.reason)
        feedback=' '.join(result.hints)+result.note
        self.assertIn('蓝外套',feedback)
        self.assertIn('灰外套',feedback)
        self.assertNotIn('隐秘甲名',feedback)
        self.assertNotIn('隐秘乙名',feedback)
        self.assertIsNone(result.eid)

    def test_same_claimed_name_is_ambiguous_and_visible_description_disambiguates(self):
        self.data=seed(two=True);self.w=build(self.data)
        self.assertTrue(self.introduce().ok)
        self.assertTrue(self.introduce(actor='second').ok)
        ambiguous=resolve(self.w,'listener','许宁')
        self.assertFalse(ambiguous.ok)
        self.assertIn('不止一个',ambiguous.reason)
        choices=' '.join(ambiguous.hints)
        self.assertIn('自称许宁的人',choices)
        self.assertNotIn('隐秘甲名',choices)
        self.assertNotIn('隐秘乙名',choices)
        self.assertEqual(resolve(self.w,'listener','蓝外套').eid,'speaker')
        self.assertEqual(resolve(self.w,'listener','灰外套').eid,'second')
        self.assert_replay()

    def test_ambiguous_appearance_also_rejects_hail_without_side_effects(self):
        w=build(seed(two=True,same_looks=True));log=EventLog();before=w.digest()
        result=submit(w,log,'listener','hail',{'who':'穿蓝外套的人','text':'等等。'})
        self.assertFalse(result.ok)
        self.assertIn('不止一个',result.reason)
        self.assertEqual(w.digest(),before)
        self.assertIsNone(resolve(w,'listener','蓝外套').eid)
        self.assertNotIn('隐秘甲名',' '.join(result.hints))
        self.assertNotIn('隐秘乙名',' '.join(result.hints))

    def test_refusal_hints_never_enumerate_unknown_true_names(self):
        w=build(seed(two=True));result=resolve(w,'listener','不存在的对象')
        self.assertFalse(result.ok)
        hints=' '.join(result.hints)
        self.assertIn('那个人',hints)
        self.assertNotIn('隐秘甲名',hints)
        self.assertNotIn('隐秘乙名',hints)

    def test_heard_label_for_absent_body_is_known_but_not_an_omniscient_locator(self):
        self.assertTrue(self.introduce().ok)
        self.assertTrue(submit(self.w,self.log,'speaker','move',{'target':'内室'}).ok)
        # The listener remains outside; closing the door makes the body unseen.
        self.w.set_state('room','door','closed')
        result=resolve(self.w,'listener','许宁')
        self.assertFalse(result.ok)
        self.assertIn('看不见',result.reason)
        self.assertIn('自称许宁的人',' '.join(result.hints))
        self.assertNotIn('隐秘甲名',' '.join(result.hints))
        self.assertNotIn('内室',' '.join(result.hints))

    def test_existing_seed_name_knowledge_keeps_canonical_name_and_can_also_use_claim(self):
        self.data=seed(known=True);self.w=build(self.data)
        self.assertEqual(refer(self.w,'listener','speaker'),'隐秘甲名')
        self.assertTrue(self.introduce().ok)
        self.assertEqual(refer(self.w,'listener','speaker'),'隐秘甲名')
        self.assertEqual(resolve(self.w,'listener','隐秘甲名').eid,'speaker')
        self.assertEqual(resolve(self.w,'listener','许宁').eid,'speaker')
        self.assert_replay()

    def test_surname_is_a_surname_claim_not_a_full_identity(self):
        self.assertTrue(self.introduce('我姓许。').ok)
        self.assertEqual(resolve(self.w,'listener','许').eid,'speaker')
        self.assertEqual(refer(self.w,'listener','speaker'),'自称姓许的人')
        self.assertFalse(resolve(self.w,'listener','隐秘甲名').ok)
        self.assert_replay()

    def test_only_narrow_explicit_statements_create_new_claims(self):
        for text in ('他对我说我叫许宁。','我不叫许宁。','我叫许宁？','他说他叫许宁。','「我叫许宁」，她说。'):
            with self.subTest(text=text):
                self.w=build(seed());self.log=EventLog()
                self.assertTrue(self.introduce(text).ok)
                self.assertEqual(heard_name_claims(self.w,'listener','speaker'),[])

    def test_leading_self_name_clause_binds_only_label_and_keeps_complete_received_source(self):
        # E70 deliberately extends the former start-only grammar to one greeting.
        for text in ('你好，我叫许宁。','我叫许宁，校报的。2013年那份通知我看过。',
                     '我叫许宁。校报的。', '我叫许宁！校报的。', '我叫许宁；校报的。'):
            with self.subTest(text=text):
                self.w=build(seed());self.log=EventLog()
                self.assertTrue(self.introduce(text).ok)
                claim=heard_name_claims(self.w,'listener','speaker')[-1]
                self.assertEqual(claim['label'],'许宁')
                self.assertIn(text,claim['source'])
                self.assertEqual(claim['source'],self.w.memory['listener'][-1][1])
                self.assertEqual(resolve(self.w,'listener','许宁').eid,'speaker')
                self.assertFalse(resolve(self.w,'listener','隐秘甲名').ok)
                self.assertEqual(refer(self.w,'listener','speaker'),'自称许宁的人')
                self.assert_replay()

    def test_name_claim_records_honest_action_start_not_a_guessed_hearing_time(self):
        from library import EFFECTS
        before=self.w.clock
        turn=agent_turn(self.w,self.log,'speaker',MockProvider([
            Decision('speak',{'to':'听者','text':'我叫许宁，校报的。'})]),{},effects=EFFECTS)
        self.assertTrue(turn.receipt.ok)
        claim=heard_name_claims(self.w,'listener','speaker')[-1]
        self.assertEqual(claim['started_at'],before)
        self.assertEqual(claim['started_at'],turn.receipt.event.at)
        self.assertNotIn('heard_at',claim)
        self.assertEqual(self.w.memory['listener'][-1][0],self.w.clock)
        self.assertGreater(self.w.memory['listener'][-1][0],claim['started_at'])
        self.assert_replay()

    def test_history_is_not_retroactively_scanned_or_rewritten(self):
        old='那个人说：「我叫旧称。」'
        self.w.memory['listener'].append([599,old])
        self.assertFalse(resolve(self.w,'listener','旧称').ok)
        self.assertIsNone(self.w.get('listener','address_book'))
        self.assertTrue(self.introduce().ok)
        self.assertEqual(self.w.memory['listener'][0],[599,old])
        self.assertFalse(resolve(self.w,'listener','旧称').ok)

    def test_claimed_alias_survives_checkpoint_and_all_new_events_replay(self):
        self.assertTrue(self.introduce().ok)
        w,log=restore(snapshot(self.w,self.log))
        self.assertEqual(resolve(w,'listener','许宁').eid,'speaker')
        self.assertEqual(refer(w,'listener','speaker'),'自称许宁的人')
        self.assertEqual(w.get('listener','address_book'),self.w.get('listener','address_book'))
        self.assertEqual(replay(lambda:build(self.data),log).digest(),w.digest())

    def test_unknown_hidden_name_or_code_alias_cannot_locate_a_body(self):
        self.data=seed()
        person=next(p for p in self.data['people'] if p['id']=='speaker')
        person['prose']='灰夹克，袖口卷着'
        person['aliases']=['隐藏姓名','内部暗号','灰夹克']
        self.w=build(self.data);self.log=EventLog()
        for hidden in ('隐藏姓名','内部暗号'):
            with self.subTest(hidden=hidden):
                before=self.w.digest()
                result=submit(self.w,self.log,'listener','hail',{'who':hidden,'text':'等等。'})
                self.assertFalse(result.ok)
                self.assertEqual(self.w.digest(),before)
        visible=submit(self.w,self.log,'listener','hail',{'who':'灰夹克','text':'等等。'})
        self.assertTrue(visible.ok,visible.reason)
        self.assertNotIn('speaker',self.w.knowledge['listener'])
        self.assert_replay()

    def test_known_alias_and_actually_heard_name_claim_are_still_usable_for_hail(self):
        self.data=seed(known=True)
        next(p for p in self.data['people'] if p['id']=='speaker')['aliases']=['既有称呼']
        self.w=build(self.data);self.log=EventLog()
        self.assertTrue(submit(self.w,self.log,'listener','hail',{'who':'既有称呼','text':'等等。'}).ok)
        self.assert_replay()
        self.data=seed();self.w=build(self.data);self.log=EventLog()
        self.assertTrue(self.introduce('我叫许宁，校报的。').ok)
        self.assertTrue(submit(self.w,self.log,'listener','hail',{'who':'许宁','text':'等等。'}).ok)
        self.assertNotIn('speaker',self.w.knowledge['listener'])
        self.assert_replay()

    def test_unknown_old_visual_alias_does_not_override_current_presentation(self):
        self.data=seed()
        person=next(p for p in self.data['people'] if p['id']=='speaker')
        person['aliases']=['灰夹克']
        person['state']={'presentation_prose':'穿黑外套的人'}
        self.w=build(self.data);self.log=EventLog()
        before=self.w.digest()
        old=submit(self.w,self.log,'listener','hail',{'who':'灰夹克','text':'等等。'})
        self.assertFalse(old.ok)
        self.assertEqual(self.w.digest(),before)
        self.assertTrue(submit(self.w,self.log,'listener','hail',{'who':'黑外套','text':'等等。'}).ok)
        self.assert_replay()

    def test_object_ambiguity_requires_clarification_without_leaking_people(self):
        before=self.w.digest()
        result=resolve(self.w,'listener','纸条')
        self.assertFalse(result.ok)
        self.assertFalse(result.eid)
        self.assertIn('纸条',result.reason)
        self.assertNotIn('隐秘甲名',' '.join(result.hints))
        self.assertNotIn('sheet1',' '.join(result.hints))
        self.assertEqual(self.w.digest(),before)
        # A visible, unambiguous reference remains actionable; refusal must not
        # turn into a ban on all objects or disclose an anonymous person's name.
        data=seed()
        data['objects'][0]['name']='红色纸条'
        data['objects'][1]['name']='蓝色纸条'
        world=build(data)
        self.assertFalse(resolve(world,'listener','纸条').ok)
        self.assertEqual(resolve(world,'listener','红色纸条').eid,'sheet1')


if __name__=='__main__':unittest.main()
