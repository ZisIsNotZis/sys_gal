"""Looking into an open container reports sight, never omniscient emptiness."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.core import Entity
from engine.events import EventLog
from engine.render import describe, visible_contents
from engine.rules import submit
from engine.seed import build
from engine.surface import render_block


def world():
    return build({'places':[{'id':'hall','name':'门厅'},
                            {'id':'room','name':'屋内','parent':'hall','state':{'door':'open'}},
                            {'id':'far','name':'远处'}],
                  'people':[{'id':'a','name':'甲','parent':'room'},
                            {'id':'b','name':'乙','parent':'hall'},
                            {'id':'c','name':'丙','parent':'far'}],
                  'objects':[{'id':'cabinet','name':'柜子','parent':'room','state':{'closed':False}},
                             {'id':'table','name':'桌子','parent':'room','state':{'surface':True}},
                             {'id':'ordinary','name':'普通物件','parent':'room'}]})


class VisibleContainerContentTests(unittest.TestCase):
    def setUp(self): self.w,self.log=world(),EventLog()

    def add(self,eid,name,parent='cabinet',state=None,kind='object'):
        self.w.add(Entity(eid,kind,name),parent=parent,state=state)

    def test_empty_and_private_only_have_identical_visible_absence(self):
        empty=visible_contents(self.w,'cabinet','a')
        self.assertEqual(empty,'里面此刻可见物品：未见物品')
        self.add('private','不该泄露的物件',state={'private_to':'c'})
        self.assertEqual(visible_contents(self.w,'cabinet','a'),empty)
        self.assertNotIn('空',empty)
        self.assertEqual(visible_contents(self.w,'cabinet',None),'')

    def test_mixed_children_are_one_level_labels_not_text_or_hidden_identity(self):
        self.add('paper','纸页',state={'marks':[{'text':'秘密正文','ink':'ink','style':'秘密作者'}]})
        self.add('private','私密物件',state={'private_to':'c'})
        self.add('box','内盒',state={'closed':True})
        self.add('nested','内层秘密','box')
        self.add('unknown','秘密真名',kind='person')
        detail=describe(self.w,'cabinet','a',detail=True)
        self.assertIn('纸页、内盒、那个人',detail)
        for secret in ('秘密正文','秘密作者','私密物件','内层秘密','秘密真名'):
            self.assertNotIn(secret,detail)
        self.assertNotIn('可见物品',describe(self.w,'cabinet','a'))

    def test_actual_sight_same_adjacent_closed_door_and_private_boundaries(self):
        self.add('paper','纸页')
        for actor in ('a','b'):
            self.assertIn('纸页',visible_contents(self.w,'cabinet',actor))
        self.assertEqual(visible_contents(self.w,'cabinet','c'),'')
        self.w.set_state('room','door','closed')
        self.assertEqual(visible_contents(self.w,'cabinet','b'),'')
        self.assertNotIn('可见物品',describe(self.w,'cabinet','b',detail=True))
        self.assertIn('纸页',visible_contents(self.w,'cabinet','a'))
        self.w.set_state('cabinet','private_to','c')
        self.assertEqual(visible_contents(self.w,'cabinet','a'),'')

    def test_surface_wording_and_no_guessing_plain_objects_or_closed_containers(self):
        self.add('paper','纸页','table')
        self.assertEqual(visible_contents(self.w,'table','a'),'表面此刻可见物品：纸页')
        self.assertEqual(visible_contents(self.w,'ordinary','a'),'')
        self.w.set_state('cabinet','closed',True)
        self.assertEqual(visible_contents(self.w,'cabinet','a'),'')
        self.w.set_state('table','closed',True)
        self.assertEqual(visible_contents(self.w,'table','a'),'')

    def test_examine_and_open_refusal_actual_tool_response_without_world_effect(self):
        before=self.w.digest()
        refusal=agent_turn(self.w,self.log,'a',MockProvider([Decision('open',{'target':'柜子'})]),{})
        self.assertFalse(refusal.receipt.ok)
        self.assertEqual(refusal.receipt.hints,['里面此刻可见物品：未见物品'])
        self.assertEqual(self.w.digest(),before)
        self.assertEqual(self.log.events[-1].atoms,())
        self.assertEqual(refusal.context['turn'],render_block(refusal.context['block']))
        self.assertNotIn('可见物品',refusal.context['turn'])
        history={}
        seen=agent_turn(self.w,self.log,'a',MockProvider([Decision('examine',{'target':'柜子'})]),history)
        self.assertIn('里面此刻可见物品：未见物品',str(seen.receipt.texts))
        self.assertEqual(history['a'][-1]['content'],'；'.join(seen.receipt.texts))
        self.assertEqual(seen.context['request_messages'][-1]['content'],seen.context['turn'])

    def test_closed_door_failed_request_does_not_give_contents_hint(self):
        self.w.set_state('room','door','closed')
        before=copy.deepcopy(self.w.memory)
        r=submit(self.w,self.log,'b','open',{'target':'柜子'})
        self.assertFalse(r.ok)
        self.assertNotIn('可见物品',str(r.hints))
        self.assertEqual(self.w.memory,before)

    def test_successful_open_uses_same_prospective_sight_without_unknown_name_leak(self):
        self.w.set_state('cabinet','closed',True)
        self.add('unknown','不可泄露的真名',kind='person')
        self.add('private','私密内容',state={'private_to':'c'})
        self.add('box','内盒',state={'closed':True})
        self.add('nested','封闭内层物件','box')
        r=submit(self.w,self.log,'a','open',{'target':'柜子'})
        self.assertTrue(r.ok,r.reason)
        self.assertIn('里面此刻可见物品：那个人、内盒',str(r.texts))
        for hidden in ('不可泄露的真名','私密内容','封闭内层物件'):
            self.assertNotIn(hidden,str(r.texts))
        self.assertIs(self.w.get('cabinet','closed'),False)


if __name__=='__main__': unittest.main()
