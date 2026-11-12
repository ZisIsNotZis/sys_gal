"""Current visible person descriptions compose without hidden names or possessions."""
from __future__ import annotations
import copy
import unittest
import library
from engine.agent import Decision, MockProvider, agent_turn
from engine.events import EventLog, replay
from engine.render import describe
from engine.resolve import resolve, visible_person_candidates
from engine.rules import submit
from engine.seed import build
from library.concepts import resolve_looks


def seed(*, same_place=False, both_hold=False):
    people=[{'id':'observer','name':'老周','parent':'campus','knows':['campus','street','court']},
            {'id':'student','name':'未被认识的林瑶','parent':'street',
             'prose':'旧的错误站位','state':{'presentation_prose':'年轻学生，日常衣着'},
             'aliases':['内部暗号','隐藏姓名'],'knows':['campus','street','court','observer']},
            {'id':'other','name':'未被认识的另一个人','parent':'street' if same_place else 'court',
             'prose':'年轻学生，日常衣着','knows':['campus','street','court','observer']},
            {'id':'far_person','name':'未见人的名字','parent':'far','prose':'年轻学生，日常衣着'}]
    objects=[{'id':'pen','name':'圆点签字笔','parent':'student','state':{'portable':True}},
             {'id':'other_pen','name':'圆点签字笔' if both_hold else '普通铅笔','parent':'other','state':{'portable':True}},
             {'id':'private','name':'不可见私人物件','parent':'student','state':{'private_to':'student'}},
             {'id':'bag','name':'合着的包','parent':'student','state':{'closed':True}},
             {'id':'inside','name':'包内隐藏纸条','parent':'bag'},
             {'id':'gift','name':'茶','parent':'observer','state':{'portable':True}}]
    return {'story':'visible person reference','date':'2026-06-08','start_clock':600,
            'places':[{'id':'campus','name':'校区'},
                      {'id':'street','name':'校区街口','parent':'campus','state':{'door':'open'}},
                      {'id':'court','name':'中庭','parent':'campus','state':{'door':'open'}},
                      {'id':'far','name':'不可见房间'}],
            'people':people,'objects':objects}


class VisiblePersonReferenceTests(unittest.TestCase):
    def setUp(self):
        self.data=seed();self.w=build(self.data);self.log=EventLog()

    def assert_match(self,ref,expected='student'):
        self.assertEqual(resolve(self.w,'observer',ref).eid,expected,ref)
        self.assertEqual(resolve_looks(self.w,'observer',ref),expected,ref)

    def assert_replay(self):
        self.assertEqual(replay(lambda:build(self.data),self.log).digest(),self.w.digest())

    def test_actual_street_appearance_and_pen_hail_uses_real_agent_turn(self):
        phrase='校区街口那个年轻学生，日常衣着，手里拿着圆点签字笔'
        self.assert_match(phrase)
        turn=agent_turn(self.w,self.log,'observer',MockProvider([
            Decision('hail',{'who':phrase,'text':'请等一下。'})]),{})
        self.assertTrue(turn.receipt.ok,turn.receipt.reason)
        self.assertEqual(self.w.memory['other'],[])
        self.assertTrue(any('请等一下' in t for _,t in self.w.memory['student']))
        self.assertNotIn('student',self.w.knowledge['observer'])
        self.assert_replay()

    def test_exact_display_names_a_person_instead_of_the_place_inside_it_for_give(self):
        phrase='那个人（年轻学生，日常衣着；在中庭）'
        self.assert_match(phrase,'other')
        before=self.w.digest()
        distant=submit(self.w,self.log,'observer','give',{'target':'茶','to':phrase})
        self.assertFalse(distant.ok)
        self.assertEqual(self.w.digest(),before)
        self.assertTrue(submit(self.w,self.log,'observer','move',{'target':'中庭'}).ok)
        result=submit(self.w,self.log,'observer','give',{'target':'茶','to':phrase})
        self.assertTrue(result.ok,result.reason)
        self.assertEqual(self.w.container('gift'),'other')
        self.assert_replay()

    def test_full_current_describe_including_hands_is_directly_usable(self):
        display=describe(self.w,'student','observer')
        self.assertIn('在校区街口',display)
        self.assertIn('手里拿着圆点签字笔',display)
        self.assertNotIn('不可见私人物件',display)
        self.assertNotIn('包内隐藏纸条',display)
        self.assert_match(display)

    def test_same_appearance_different_location_is_disambiguated(self):
        self.assert_match('校区街口那个人')
        self.assert_match('在中庭的那个人','other')
        self.assert_match('那个人在中庭','other')
        self.assertEqual(resolve(self.w,'observer','中庭').eid,'court')

    def test_same_appearance_same_place_uses_only_current_visible_direct_holding(self):
        self.data=seed(same_place=True);self.w=build(self.data)
        self.assert_match('校区街口那个年轻学生，手里拿着一支圆点签字笔')
        self.assert_match('校区街口那个年轻学生，手中有普通铅笔','other')

    def test_identical_location_appearance_and_holding_remains_ambiguous(self):
        self.data=seed(same_place=True,both_hold=True);self.w=build(self.data)
        phrase='校区街口那个年轻学生，手里拿着圆点签字笔'
        before=self.w.digest()
        resolution=resolve(self.w,'observer',phrase)
        self.assertFalse(resolution.ok)
        self.assertIn('不止一个',resolution.reason)
        self.assertEqual(set(visible_person_candidates(self.w,'observer',phrase)),{'student','other'})
        self.assertIsNone(resolve_looks(self.w,'observer',phrase))
        result=submit(self.w,self.log,'observer','hail',{'who':phrase,'text':'等等。'})
        self.assertFalse(result.ok)
        self.assertEqual(self.w.digest(),before)
        hints=' '.join(resolution.hints)
        self.assertNotIn('未被认识的林瑶',hints)
        self.assertNotIn('未被认识的另一个人',hints)

    def test_hidden_possessions_names_aliases_and_old_prose_cannot_ground_reference(self):
        for phrase in ('校区街口那个年轻学生，手里拿着不可见私人物件',
                       '校区街口那个年轻学生，手里拿着包内隐藏纸条',
                       '校区街口未被认识的林瑶，手里拿着圆点签字笔',
                       '校区街口内部暗号，手里拿着圆点签字笔',
                       '校区街口那个年轻学生，隐藏姓名',
                       '校区街口旧的错误站位，手里拿着圆点签字笔'):
            with self.subTest(phrase=phrase):
                before=self.w.digest()
                self.assertFalse(resolve(self.w,'observer',phrase).ok)
                self.assertIsNone(resolve_looks(self.w,'observer',phrase))
                self.assertEqual(self.w.digest(),before)

    def test_wrong_location_and_wrong_holding_do_not_match_part_of_description(self):
        for phrase in ('中庭那个年轻学生，手里拿着圆点签字笔',
                       '校区街口那个年轻学生，手里拿着普通铅笔',
                       '不可见房间那个年轻学生，手里拿着圆点签字笔'):
            with self.subTest(phrase=phrase):
                self.assertIsNone(resolve_looks(self.w,'observer',phrase))
                self.assertFalse(resolve(self.w,'observer',phrase).ok)

    def test_unseen_person_is_not_resolved_even_by_matching_appearance(self):
        phrase='不可见房间那个年轻学生，日常衣着'
        self.assertFalse(resolve(self.w,'observer',phrase).ok)
        self.assertIsNone(resolve_looks(self.w,'observer',phrase))
        self.assertNotIn('未见人的名字',' '.join(resolve(self.w,'observer',phrase).hints))

    def test_object_display_and_object_hand_reference_are_not_retyped_as_people(self):
        display=describe(self.w,'pen','observer')
        self.assertIn('那个人手里',display)
        self.assertEqual(resolve(self.w,'observer',display).eid,'pen')
        self.assertEqual(resolve(self.w,'observer','手里的圆点签字笔').eid,'pen')

    def test_known_names_and_heard_claims_keep_same_person_candidate_logic(self):
        self.w.knowledge['observer'].append('student')
        self.assert_match('未被认识的林瑶')
        # The observer moves into the actual same place to hear a private self-report.
        self.w.parent['observer']='street'
        self.w.knowledge['observer'].remove('student')
        self.assertTrue(submit(self.w,self.log,'student','speak',
                               {'to':'老周','text':'我叫许宁，校报的。'}).ok)
        self.assert_match('许宁')
        self.assert_match('校区街口自称许宁的人')
        self.assert_match('在校区街口的自称许宁的人，手里拿着圆点签字笔')
        self.assertNotIn('未被认识的林瑶',describe(self.w,'student','observer'))


if __name__=='__main__':unittest.main()
