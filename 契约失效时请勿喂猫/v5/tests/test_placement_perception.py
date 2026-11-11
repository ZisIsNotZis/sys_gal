"""Cross-room placement reports and non-omniscient inside-door affordances."""
import unittest
from dataclasses import replace
from unittest.mock import patch

import library
from library import EFFECTS
from engine.core import Entity, World
from engine.events import EventLog
from engine.render import describe
from engine.rules import REGISTRY, submit


def fixture(blocked=False):
    w = World()
    for eid, name, parent, state in [
        ('counter', '站内', None, {}), ('porch', '雨棚', 'counter', {}),
        ('store', '库房', 'counter', {'door': 'open', 'locked': False, 'egress_blocked': blocked}),
        ('box', '封存盒', 'store', {'closed': False}),
    ]:
        w.add(Entity(eid, 'place' if eid in ('counter','porch','store') else 'object', name), parent=parent, state=state)
    for eid, name, parent in [('a','甲','counter'),('b','乙','porch')]:
        w.add(Entity(eid,'person',name),parent=parent)
        w.knowledge[eid]=['a','b','counter','porch','store','box','parcel']
    w.add(Entity('parcel','object','长包'),parent='a',state={'portable':True})
    return w, EventLog()


class PlacementPerceptionTests(unittest.TestCase):
    def test_cross_room_observer_hears_actual_destination_not_here(self):
        w,log=fixture()
        r=submit(w,log,'a','place',{'target':'长包','to':'站内'})
        self.assertTrue(r.ok)
        self.assertEqual(w.container('parcel'),'counter')
        for actor in ['a','b']:
            text=w.memory[actor][-1][1]
            self.assertIn('站内',text)
            self.assertNotIn('这儿',text)
        self.assertEqual(w.place_of('b'),'porch')

    def test_cross_room_destination_is_refused_and_private_local_destination_never_leaks(self):
        w,log=fixture()
        before=w.digest()
        r=submit(w,log,'a','place',{'target':'长包','to':'封存盒'})
        self.assertFalse(r.ok)
        self.assertIn('同处',r.reason)
        self.assertEqual(w.digest(),before)
        self.assertEqual(w.memory['b'],[])
        # A local private box remains usable by its owner, without revealing
        # that destination to the adjacent observer who sees the actor.
        w,log=fixture();w.parent['box']='counter';w.state['box']['private_to']='a'
        self.assertTrue(submit(w,log,'a','place',{'target':'长包','to':'封存盒'}).ok)
        text=w.memory['b'][-1][1]
        self.assertNotIn('封存盒',text)
        self.assertNotIn('长包',text)
        self.assertIn('收起',text)
        self.assertEqual(w.container('parcel'),'box')

    def test_private_item_generates_no_observer_record(self):
        w,log=fixture();w.state['parcel']['private_to']='a'
        self.assertTrue(submit(w,log,'a','place',{'target':'长包','to':'站内'}).ok)
        self.assertEqual(w.memory['b'],[])

    def test_closed_adjacent_place_is_nameable_but_not_a_placement_route(self):
        w,log=fixture();w.state['store'].update(door='closed',locked=True)
        self.assertFalse(submit(w,log,'a','place',{'target':'长包','to':'库房'}).ok)
        self.assertEqual(w.container('parcel'),'a')
        w.parent['a']='store'
        self.assertTrue(submit(w,log,'a','place',{'target':'长包','to':'库房'}).ok)

    def test_local_container_closure_is_rechecked_during_settlement(self):
        w,log=fixture();w.parent['box']='counter'
        w.schedule_effect(1,{'kind':'close_box'})
        def close_box(world,effect):
            return [{'op':'set','e':'box','k':'closed','v':True}]
        with patch.dict(REGISTRY,{'place':replace(REGISTRY['place'],cost=2)}):
            r=submit(w,log,'a','place',{'target':'长包','to':'封存盒'},
                     effects={**EFFECTS,'close_box':close_box})
        self.assertFalse(r.ok)
        self.assertTrue(r.interrupted)
        self.assertEqual(w.container('parcel'),'a')

    def test_inside_affordance_does_not_disclose_blockage_or_promise_success(self):
        views=[]
        for blocked in (False,True):
            w,log=fixture(blocked);w.parent['a']='store';w.state['store'].update(door='closed',locked=True)
            view=describe(w,'store','a');views.append(view)
            self.assertIn('可用 open 尝试',view)
            self.assertNotIn('开门机构',describe(w,'store','b'))
            r=submit(w,log,'a','open',{'target':'库房'})
            self.assertEqual(r.ok,not blocked)
            self.assertEqual(w.get('store','door'),'closed' if blocked else 'open')
        self.assertEqual(views[0],views[1])

    def test_outside_lock_and_private_door_still_deny_access(self):
        w,log=fixture();w.state['store'].update(door='closed',locked=True)
        self.assertFalse(submit(w,log,'a','open',{'target':'库房'}).ok)
        w.state['store']['private_to']='b'
        self.assertFalse(submit(w,log,'a','open',{'target':'库房'}).ok)


if __name__=='__main__':unittest.main()
