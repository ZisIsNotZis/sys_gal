"""A sightline is not a shared room or permission to reveal hidden locations."""
from __future__ import annotations
import copy
import unittest
import library
from engine.core import apply_atom
from engine.events import Event, EventLog, replay
from engine.render import STATE_RENDERERS, describe, effective_prose
from engine.resolve import in_sight
from engine.rules import Ctx, REGISTRY, submit
from engine.seed import build
from engine.surface import block, render_block


def seed(*, origin='street', known=True, closed=False, private_actor=False):
    return {'story':'spatial perception probe','date':'2026-06-08','start_clock':600,
        'places':[{'id':'street','name':'外场'},
                  {'id':'cafe','name':'门厅','parent':'street','state':{'door':'closed' if closed else 'open'}},
                  {'id':'nook','name':'偏房','parent':'street','state':{'door':'open'}},
                  {'id':'hidden','name':'隐秘隔间','parent':'street',
                   'state':{'door':'open','private_to':'mover'}},
                  {'id':'far','name':'远处'}],
        'people':[{'id':'mover','name':'来客真名','parent':origin,'prose':'深色外套',
                   'state':{'private_to':'mover'} if private_actor else {},
                   'knows':['street','cafe','nook','hidden','viewer','peer']},
                  {'id':'viewer','name':'观察者','parent':'cafe',
                   'knows':['street','cafe','nook','peer']+(['mover'] if known else [])},
                  {'id':'peer','name':'同伴','parent':'cafe','knows':['mover','viewer','street','cafe']},
                  {'id':'distant','name':'远人','parent':'far','knows':['mover','street','cafe','nook']}],
        'objects':[{'id':'secret','name':'隐秘物件','parent':'mover',
                    'prose':'不可公开的描述','state':{'private_to':'mover','portable':True}}]}


def memories(world,actor):
    return ' '.join(text for _,text in world.memory.get(actor,[]))


class SpatialPerceptionTests(unittest.TestCase):
    def test_visible_person_description_distinguishes_street_from_viewers_room(self):
        w=build(seed())
        self.assertTrue(in_sight(w,'viewer','mover'))
        text=describe(w,'mover','viewer')
        self.assertIn('在外场',text)
        self.assertNotIn('在门厅',text)
        self.assertIn(text,render_block(block(w,'viewer')))

    def test_visible_unknown_person_stays_anonymous_while_place_is_observable(self):
        w=build(seed(known=False))
        text=describe(w,'mover','viewer')
        self.assertIn('那个人',text)
        self.assertIn('在外场',text)
        self.assertNotIn('来客真名',text)

    def test_known_or_unknown_unseen_person_does_not_reveal_current_place_or_description(self):
        for known in (True,False):
            with self.subTest(known=known):
                w=build(seed(origin='nook',known=known))
                self.assertFalse(in_sight(w,'viewer','mover'))
                text=describe(w,'mover','viewer')
                self.assertNotIn('偏房',text)
                self.assertNotIn('深色外套',text)
                self.assertNotIn('在',text)
                if not known:self.assertNotIn('来客真名',text)

    def test_visible_street_to_sibling_room_is_not_an_arrival_into_viewers_room(self):
        data=seed();w=build(data);log=EventLog()
        result=submit(w,log,'mover','move',{'target':'偏房'})
        self.assertTrue(result.ok,result.reason)
        text=memories(w,'viewer')
        self.assertIn('离开外场',text)
        self.assertIn('走出了你的视野',text)
        self.assertNotIn('偏房',text)
        self.assertNotIn('走了进来',text)
        self.assertNotIn('门厅',text)
        self.assertEqual(w.place_of('mover'),'nook')
        self.assertEqual(w.memory['distant'],[])
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_exit_into_still_visible_parent_names_actual_source_and_destination(self):
        data=seed(origin='cafe');w=build(data);log=EventLog()
        self.assertTrue(submit(w,log,'mover','move',{'target':'外场'}).ok)
        text=memories(w,'viewer')
        self.assertIn('从门厅走到外场',text)
        self.assertNotIn('走了进来',text)
        self.assertIn('在外场',describe(w,'mover','viewer'))
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_arrival_into_viewers_actual_room_names_the_correct_boundary(self):
        data=seed();w=build(data);log=EventLog()
        self.assertTrue(submit(w,log,'mover','move',{'target':'门厅'}).ok)
        self.assertIn('从外场走到门厅',memories(w,'viewer'))
        self.assertIn('在门厅',describe(w,'mover','viewer'))
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_arrival_from_private_room_does_not_name_unseen_origin(self):
        data=seed(origin='hidden');w=build(data);log=EventLog()
        self.assertFalse(in_sight(w,'viewer','mover'))
        self.assertTrue(submit(w,log,'mover','move',{'target':'外场'}).ok)
        text=memories(w,'viewer')
        self.assertIn('走到外场',text)
        self.assertIn('进入你的视野',text)
        self.assertNotIn('隐秘隔间',text)
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_private_mover_is_not_announced_to_unauthorized_observers(self):
        data=seed(private_actor=True);w=build(data);log=EventLog()
        self.assertEqual(describe(w,'mover','viewer'),'某样东西')
        self.assertTrue(submit(w,log,'mover','move',{'target':'门厅'}).ok)
        self.assertEqual(w.memory['viewer'],[])
        self.assertEqual(w.memory['peer'],[])
        self.assertEqual(w.memory['distant'],[])
        self.assertEqual(describe(w,'mover','viewer'),'某样东西')
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())

    def test_closed_door_blocks_sight_and_movement_without_a_fictitious_arrival(self):
        w=build(seed(closed=True));before=copy.deepcopy(w.memory)
        self.assertFalse(in_sight(w,'viewer','mover'))
        self.assertNotIn('外场',describe(w,'mover','viewer'))
        result=submit(w,EventLog(),'mover','move',{'target':'门厅'})
        self.assertFalse(result.ok)
        self.assertEqual(w.memory,before)
        self.assertEqual(w.place_of('mover'),'street')

    def test_prospective_render_does_not_mutate_world_and_keeps_unknown_person_unnamed(self):
        w=build(seed(known=False));before=w.digest();parents=dict(w.parent)
        perceptions=REGISTRY['move'].render(Ctx(w,'mover','move',{'target':'nook'}))
        self.assertEqual(w.digest(),before)
        self.assertEqual(w.parent,parents)
        text=dict(perceptions)['viewer']
        self.assertIn('那个人',text)
        self.assertNotIn('来客真名',text)
        self.assertNotIn('偏房',text)

    def test_visible_location_does_not_enable_private_cross_room_speech(self):
        w=build(seed());before=w.digest();old=copy.deepcopy(w.memory)
        self.assertIn('在外场',describe(w,'mover','viewer'))
        result=submit(w,EventLog(),'viewer','speak',{'to':'来客真名','text':'私话不能隔空到达。'})
        self.assertFalse(result.ok)
        self.assertIn('不在同一处',result.reason)
        self.assertEqual(w.digest(),before)
        self.assertEqual(w.memory,old)


class PresentationOverlayTests(unittest.TestCase):
    def test_default_override_and_invalid_override_use_the_same_description_pipeline(self):
        w=build(seed())
        self.assertEqual(STATE_RENDERERS['presentation_prose'],(None,None))
        self.assertEqual(effective_prose(w,'mover'),'深色外套')
        w.set_state('mover','presentation_prose','浅色外套')
        self.assertEqual(effective_prose(w,'mover'),'浅色外套')
        text=describe(w,'mover','viewer')
        self.assertIn('浅色外套',text)
        self.assertIn('在外场',text)
        self.assertNotIn('深色外套',text)
        w.set_state('mover','presentation_prose',{'not':'a description'})
        self.assertEqual(effective_prose(w,'mover'),'深色外套')
        w.set_state('mover','presentation_prose','')
        self.assertEqual(effective_prose(w,'mover'),'')

    def test_overlay_set_event_replays_without_rewriting_entity_or_moving_anything(self):
        data=seed();w=build(data);log=EventLog();parents=dict(w.parent)
        atom={'op':'set','e':'mover','k':'presentation_prose','v':'不含错误地点的外套描述'}
        apply_atom(w,atom)
        log.append(Event(id=1,at=w.clock,kind='maintenance',actor=None,what='presentation correction',
                         atoms=(atom,),note={'reason':'presentation-only correction','before':'深色外套',
                                             'after':atom['v'],'digest_after':w.digest()}))
        self.assertEqual(w.entities['mover'].prose,'深色外套')
        self.assertEqual(w.parent,parents)
        self.assertTrue(all(not rows for rows in w.memory.values()))
        self.assertEqual(replay(lambda:build(data),log).digest(),w.digest())
        self.assertIn(atom['v'],describe(w,'mover','viewer'))

    def test_overlay_cannot_reveal_private_or_unseen_person_and_private_object(self):
        w=build(seed(origin='hidden'))
        for eid in ('mover','secret'):
            w.set_state(eid,'presentation_prose','不该泄露的位置或描写')
            text=describe(w,eid,'viewer')
            self.assertNotIn('不该泄露',text)
            self.assertNotIn('隐秘隔间',text)
        self.assertNotIn('深色外套',describe(w,'mover','viewer'))


if __name__=='__main__':unittest.main()
