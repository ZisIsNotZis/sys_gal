"""Observed action affordance failures and their negative controls."""
from __future__ import annotations
import copy
import unittest
import library
from engine.events import EventLog, replay
from engine.render import describe
from engine.resolve import in_sight, resolve_place, visible
from engine.rules import Ctx, REGISTRY, advance_to, drain, submit
from engine.seed import build
from library import EFFECTS


def seed(*, blocked=False, door='closed', locked=True):
    people=[('a','甲','room'),('b','乙','room'),('c','丙','hall'),('d','丁','remote')]
    ids=[p[0] for p in people]+['hall','room','remote','bag','secret','private_note','public_note']
    return {'story':'action-affordance probe','date':'2026-06-08','start_clock':600,
        'places':[{'id':'hall','name':'大厅'},
                  {'id':'room','name':'库房','parent':'hall',
                   'state':{'door':door,'locked':locked,'egress_blocked':blocked}},
                  {'id':'remote','name':'远屋'}],
        'people':[{'id':p,'name':name,'parent':place,'knows':ids} for p,name,place in people],
        'objects':[{'id':'bag','name':'布包','parent':'a','state':{'closed':True,'portable':True}},
                   {'id':'secret','name':'乙的秘密文件','parent':'bag','state':{'private_to':'b','marks':[{'text':'隐藏正文','ink':'printed'}]}},
                   {'id':'public_note','name':'公开纸条','parent':'bag','state':{'marks':[{'text':'纸条正文','ink':'printed'}]}},
                   {'id':'private_note','name':'甲的私人物件','parent':'a','state':{'private_to':'a','portable':True}}]}


class DoorAffordanceTests(unittest.TestCase):
    def test_ordinary_locked_door_opens_from_inside_without_moving_anyone(self):
        data=seed();w=build(data);log=EventLog();parents=dict(w.parent)
        result=submit(w,log,'a','open',{'target':'库房的门'})
        self.assertTrue(result.ok,result.reason)
        self.assertEqual(w.get('room','door'),'open')
        self.assertFalse(w.get('room','locked'))
        self.assertEqual(w.parent,parents)
        self.assertTrue(submit(w,log,'a','move',{'target':'库房外'}).ok)
        self.assertEqual(w.place_of('a'),'hall')
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_external_lock_still_blocks_entry_and_has_actionable_feedback(self):
        w=build(seed());log=EventLog();before=w.digest()
        result=submit(w,log,'c','open',{'target':'库房'})
        self.assertFalse(result.ok)
        self.assertIn('锁着',result.reason)
        self.assertEqual(w.digest(),before)
        move=submit(w,log,'c','move',{'target':'库房'})
        self.assertFalse(move.ok)
        self.assertIn('unlock',' '.join(move.hints))
        self.assertIn('knock',' '.join(move.hints))

    def test_explicit_egress_block_cannot_be_bypassed_from_inside(self):
        data=seed(blocked=True);w=build(data);log=EventLog();before=w.digest()
        opened=submit(w,log,'a','open',{'target':'库房'})
        self.assertFalse(opened.ok)
        self.assertIn('内侧',opened.reason)
        self.assertEqual(w.digest(),before)
        moved=submit(w,log,'a','move',{'target':'库房外'})
        self.assertFalse(moved.ok)
        self.assertIn('knock',' '.join(moved.hints))
        self.assertEqual(w.place_of('a'),'room')
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_inside_closed_door_move_explains_open_then_parent_destination(self):
        w=build(seed());result=resolve_place(w,'a','库房外')
        self.assertFalse(result)
        self.assertIn('open',' '.join(result.hints))
        self.assertIn('大厅',' '.join(result.hints))
        self.assertNotIn('你已经在库房',result.reason)
        door=resolve_place(w,'a','库房的门')
        self.assertFalse(door)
        self.assertIn('不是另一个地点',door.reason)
        self.assertIn('open',' '.join(door.hints))
        from_outside=resolve_place(w,'c','库房外')
        self.assertFalse(from_outside)
        self.assertIn('大厅',from_outside.reason)
        self.assertNotIn('已经在库房',from_outside.reason)

    def test_inside_knock_reaches_both_sides_without_moving_or_unlocking(self):
        data=seed();w=build(data);log=EventLog();parents=dict(w.parent)
        result=submit(w,log,'a','knock',{'target':'库房的门'})
        self.assertTrue(result.ok,result.reason)
        self.assertIn('内侧',result.texts[0])
        for actor in ('b','c'):
            self.assertIn('从里面',' '.join(text for _,text in w.memory[actor]))
        self.assertEqual(w.memory['d'],[])
        self.assertEqual(w.parent,parents)
        self.assertTrue(w.get('room','locked'))
        self.assertEqual(w.get('room','door'),'closed')
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_outside_knock_is_heard_as_from_outside(self):
        w=build(seed());result=submit(w,EventLog(),'c','knock',{'target':'库房'})
        self.assertTrue(result.ok)
        self.assertIn('外侧',result.texts[0])
        self.assertIn('从外面',' '.join(t for _,t in w.memory['a']))


class PromiseAndContainerTests(unittest.TestCase):
    def test_iso_relative_and_absolute_minutes_schedule_the_same_reminder_only(self):
        for value in ('2026-06-09 08:30','+1350','+1350分钟','1950',1950):
            with self.subTest(value=value):
                data=seed();w=build(data);log=EventLog()
                result=submit(w,log,'a','promise',{'to':'乙','text':'把包交给你','at':value})
                self.assertTrue(result.ok,result.reason)
                self.assertEqual(w.next_due(),1950)
                self.assertIn('2026-06-09 08:30',' '.join(result.texts))
                other_memories=copy.deepcopy({a:w.memory[a] for a in ('b','c','d')})
                advance_to(w,log,1950);events=drain(w,log,EFFECTS)
                recipients=[a['e'] for e in events for a in e.atoms if a.get('op')=='remember']
                self.assertEqual(recipients,['a'])
                self.assertEqual({a:w.memory[a] for a in ('b','c','d')},other_memories)
                self.assertEqual(w.container('bag'),'a','a reminder must not perform the promised action')
                self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_shared_wait_parser_accepts_unambiguous_minute_suffix(self):
        from library.waiting import parse_until
        self.assertEqual(parse_until('+1分钟',600,'2026-06-08'),601)
        self.assertEqual(parse_until('+790',600,'2026-06-08'),1390)
        self.assertEqual(parse_until('+790 分钟',600,'2026-06-08'),1390)

    def test_bad_promise_time_explains_accepted_formats(self):
        w=build(seed());before=w.digest()
        result=submit(w,EventLog(),'a','promise',{'to':'乙','text':'核对','at':'明早'})
        self.assertFalse(result.ok)
        for piece in ('YYYY-MM-DD HH:MM','+分钟数','绝对分钟数'):
            self.assertIn(piece,result.reason)
        self.assertEqual(w.digest(),before)
        self.assertIsNone(w.next_due())

    def test_promise_requires_another_visible_person_in_same_place(self):
        w=build(seed(door='open',locked=False));log=EventLog()
        self.assertTrue(in_sight(w,'a','c'))
        for to in ('丙','布包','甲'):
            with self.subTest(to=to):
                before=w.digest()
                result=submit(w,log,'a','promise',{'to':to,'text':'核对','at':'+60'})
                self.assertFalse(result.ok)
                self.assertEqual(w.digest(),before)
                self.assertIsNone(w.next_due())
        self.assertIn('不是你自己',REGISTRY['promise'].when(Ctx(w,'a','promise',{'to':'a','text':'核对','at':'+60'})))

    def test_open_container_is_explicitly_open_without_revealing_marks_text(self):
        data=seed();w=build(data);log=EventLog()
        result=submit(w,log,'a','open',{'target':'布包'})
        self.assertTrue(result.ok)
        rendered=describe(w,'bag','a',detail=True)
        self.assertIn('开着口',rendered)
        self.assertNotIn('纸条正文',rendered)
        self.assertNotIn('隐藏正文',' '.join(result.texts))
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())


class PrivacyAndAcousticTests(unittest.TestCase):
    def test_open_filters_private_children_without_hiding_legitimate_closed_contents(self):
        w=build(seed());self.assertNotIn('secret',visible(w,'a'))
        receipt=submit(w,EventLog(),'a','open',{'target':'布包'})
        self.assertTrue(receipt.ok)
        said=' '.join(receipt.texts)
        self.assertIn('公开纸条',said)
        self.assertNotIn('乙的秘密文件',said)
        self.assertNotIn('隐藏正文',said)

    def test_give_private_object_to_unauthorized_recipient_has_no_memory_or_effect_leak(self):
        data=seed();w=build(data);log=EventLog();before=w.digest();memories=copy.deepcopy(w.memory)
        receipt=submit(w,log,'a','give',{'target':'甲的私人物件','to':'乙'})
        self.assertFalse(receipt.ok)
        self.assertEqual(w.digest(),before)
        self.assertEqual(w.memory,memories)
        self.assertEqual(w.container('private_note'),'a')
        self.assertEqual(receipt.event.atoms,())

    def retell_world(self,door='open'):
        w=build(seed(door=door,locked=False))
        w.memory['a'].append([599,'同处的人说：「收件人改口了」'])
        return w

    def test_private_retell_cannot_cross_visible_open_door(self):
        w=self.retell_world();before=w.digest();memories=copy.deepcopy(w.memory)
        receipt=submit(w,EventLog(),'a','retell',{'to':'丙','text':'收件人改口了','about':'收件人'})
        self.assertFalse(receipt.ok)
        self.assertIn('不在同一处',receipt.reason)
        self.assertEqual(w.digest(),before)
        self.assertEqual(w.memory,memories)

    def test_public_retell_full_words_reach_only_same_place(self):
        w=self.retell_world();receipt=submit(w,EventLog(),'a','retell',{'text':'收件人改口了','about':'收件人'})
        self.assertTrue(receipt.ok)
        self.assertIn('收件人改口了',' '.join(t for _,t in w.memory['b']))
        outside=' '.join(t for _,t in w.memory['c'])
        self.assertNotIn('收件人',outside)
        self.assertIn('听不清内容',outside)
        self.assertEqual(w.memory['d'],[])

    def test_same_place_private_retell_and_recipient_shape(self):
        w=self.retell_world();receipt=submit(w,EventLog(),'a','retell',{'to':'乙','text':'收件人改口了','about':'收件人'})
        self.assertTrue(receipt.ok)
        self.assertIn('收件人改口了',' '.join(t for _,t in w.memory['b']))
        self.assertNotIn('收件人',' '.join(t for _,t in w.memory['c']))
        for to in ('a','bag'):
            reason=REGISTRY['retell'].when(Ctx(w,'a','retell',{'to':to,'text':'收件人改口了','about':'收件人'}))
            self.assertTrue(reason)


if __name__=='__main__':unittest.main()
