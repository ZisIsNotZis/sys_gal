"""Voluntary single portions; no hunger, relationship, wrappers or replenishment."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import yaml
import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import snapshot, restore
from engine.core import Entity
from engine.events import EventLog, replay
from engine.prompt import tool_specs
from engine.rules import submit
from engine.seed import build, load
from engine.surface import render_block
from stories.affordance_repair import apply_repairs
from stories.agent_loop import AgentRun
from stories.common import transcript
from stories.s2_borrow_note.scenario import DEFAULT_SEED as BORROW
from stories.s7_campus_12d.scenario import DEFAULT_SEED as CAMPUS

FOODS=('bottled_tea','bottled_water','wrapped_bread','wrapped_biscuits')


def seed():
    return {'story':'portion','start_clock':0,'places':[{'id':'r','name':'屋内'},{'id':'far','name':'远处'}],
            'people':[{'id':a,'name':a,'parent': 'far' if a=='c' else 'r','knows':['a','b','c','food','box']} for a in ('a','b','c')],
            'objects':[{'id':'food','name':'这一份食饮','parent':'a','state':{'portable':True,'consumable':True}},
                       {'id':'box','name':'盒子','parent':'a','state':{'portable':True,'closed':True}}]}


class FiniteConsumptionTests(unittest.TestCase):
    def setUp(self): self.w,self.log=build(seed()),EventLog()

    def denied(self,actor='a',target='food',**extra):
        before=self.w.digest()
        result=submit(self.w,self.log,actor,'consume',{'target':target,**extra})
        self.assertFalse(result.ok)
        self.assertEqual(self.w.digest(),before)
        self.assertEqual(result.event.atoms,())

    def test_single_portion_cost_actual_witness_and_no_new_wrapper_or_mental_state(self):
        entities=set(self.w.entities)
        beliefs=copy.deepcopy(self.w.beliefs)
        result=submit(self.w,self.log,'a','consume',{'target':'food'})
        self.assertTrue(result.ok,result.reason)
        self.assertEqual(self.w.clock,2)
        self.assertEqual(set(self.w.entities),entities-{'food'})
        self.assertEqual(self.w.beliefs,{k:v for k,v in beliefs.items() if k!='food'})
        self.assertIn('这一份食饮',str(self.w.memory['a']))
        self.assertIn('这一份食饮',str(self.w.memory['b']))
        self.assertEqual(self.w.memory['c'],[])
        for word in ('饱','高兴','信任','空瓶','包装袋'):
            self.assertNotIn(word,str(result.texts))
        self.denied()
        self.assertFalse(submit(self.w,self.log,'a','give',{'target':'food','to':'b'}).ok)
        self.assertEqual(replay(lambda:build(seed()),self.log).digest(),self.w.digest())

    def test_only_direct_owner_not_closed_box_or_private_other_can_consume(self):
        self.denied(actor='b')
        self.w.parent['food']='box'
        self.denied()
        self.w.parent['food']='a'
        self.w.set_state('food','private_to','b')
        self.denied()
        self.w.set_state('food','private_to','a')
        before=copy.deepcopy(self.w.memory['b'])
        self.assertTrue(submit(self.w,self.log,'a','consume',{'target':'food'}).ok)
        self.assertEqual(self.w.memory['b'],before)

    def test_explicit_flag_and_exact_schema_reject_non_food_batches_documents_tools_and_contents(self):
        for key,value in (('count',1),('marks',[]),('records',False),('implement','ink'),
                          ('opens','door'),('closed',False),('consumable',1),('portable',1)):
            self.w=build(seed())
            self.w.set_state('food',key,value)
            self.denied()
        self.w=build(seed())
        self.w.unset_state('food','consumable')
        self.denied()
        self.w=build(seed())
        self.w.add(Entity('hidden','object','隐藏子物'),parent='food',state={'private_to':'c'})
        self.denied()
        self.assertIn('hidden',self.w.entities)
        self.w=build(seed())
        self.denied(amount=2)

    def test_actual_tool_schema_request_receipt_and_checkpoint_continuity(self):
        spec=next(t['function']['parameters'] for t in tool_specs() if t['function']['name']=='consume')
        self.assertEqual(set(spec['properties']),{'target'})
        self.assertEqual(spec['required'],['target'])
        w,log=restore(snapshot(self.w,self.log))
        history={}
        turn=agent_turn(w,log,'a',MockProvider([Decision('consume',{'target':'这一份食饮'})]),history)
        self.assertTrue(turn.receipt.ok)
        self.assertEqual(turn.context['turn'],render_block(turn.context['block']))
        self.assertEqual(turn.context['request_messages'][-1]['content'],turn.context['turn'])
        self.assertEqual(history['a'][-1]['content'],'；'.join(turn.receipt.texts))
        restored,_=restore(snapshot(w,log))
        self.assertNotIn('food',restored.entities)

    def test_both_real_stories_allow_only_actual_individual_portions(self):
        w,log=load(BORROW),EventLog()
        self.assertEqual(w.get('drinking_water','consumable'),True)
        self.assertTrue(submit(w,log,'jia','take',{'target':'未动的水'}).ok)
        self.assertTrue(submit(w,log,'jia','consume',{'target':'未动的水'}).ok)
        self.assertEqual(replay(lambda:load(BORROW),log).digest(),w.digest())
        w,log=load(CAMPUS),EventLog()
        for eid in FOODS:
            owner=w.container(eid)
            self.assertTrue(submit(w,log,owner,'consume',{'target':w.entities[eid].name}).ok)
            self.assertNotIn(eid,w.entities)
        self.assertEqual(replay(lambda:load(CAMPUS),log).digest(),w.digest())

    def migration(self,run,configured,spec=None):
        with tempfile.TemporaryDirectory() as td:
            p,s=Path(td)/'spec.json',Path(td)/'seed.yml'
            p.write_text(json.dumps(spec or json.loads((CAMPUS.parent/'consumption_repair.json').read_text(encoding='utf8')),ensure_ascii=False),encoding='utf8')
            s.write_text(yaml.safe_dump(configured,allow_unicode=True),encoding='utf8')
            return apply_repairs(run,p,s)

    def old_campus(self):
        new=yaml.safe_load(CAMPUS.read_text(encoding='utf8'))
        old=copy.deepcopy(new)
        for row in old['objects']:
            if row['id'] in FOODS: row['state'].pop('consumable')
        return old,new

    def test_explicit_migration_preserves_handoff_prefix_schedule_sessions_and_no_past_consumption(self):
        old,new=self.old_campus()
        r=AgentRun('test',build(old),EventLog())
        self.assertFalse(submit(r.world,r.log,'chen_mother','consume',{'target':'封装饼干'}).ok)
        # A genuine prior handoff must remain a handoff, not become consumption.
        for target in ('校区街口','旧家属院'):
            self.assertTrue(submit(r.world,r.log,'chen_mo','move',{'target':target}).ok)
        self.assertTrue(submit(r.world,r.log,'chen_mother','give',{'target':'封装饼干','to':'陈默'}).ok)
        r.history={'chen_mo':[{'role':'user','content':'旧会话'}]};r.messages=[{'old':'session'}]
        before=copy.deepcopy((r.world.parent,r.world.clock,r.world.schedule,r.world.memory,r.history,r.messages,r.log.to_json()))
        self.migration(r,new)
        parent,clock,schedule,memory,history,messages,prefix=before
        self.assertEqual((r.world.parent,r.world.clock,r.world.schedule,r.history,r.messages),(parent,clock,schedule,history,messages))
        self.assertEqual(r.log.to_json()[:-1],prefix)
        for a,rows in memory.items():self.assertEqual(r.world.memory[a][:len(rows)],rows)
        self.assertEqual(set(a['op'] for a in r.log.events[-1].atoms),{'set','remember'})
        self.assertEqual(r.world.container('wrapped_biscuits'),'chen_mo')
        self.assertTrue(submit(r.world,r.log,'chen_mo','consume',{'target':'封装饼干'}).ok)
        self.assertEqual(replay(lambda:build(old),r.log).digest(),r.world.digest())
        r.summary={'结局':'观察'}
        self.assertIn('未移动、补货或追认旧消费',transcript(r,'食饮接入'))

    def test_migration_is_atomic_and_cannot_enable_batches_records_keys_or_replenish(self):
        old,new=self.old_campus()
        for key,value in (('count',1),('marks',[]),('records',False),('opens','door'),('implement','ink')):
            bad=copy.deepcopy(new)
            next(o for o in bad['objects'] if o['id']=='wrapped_biscuits')['state'][key]=value
            r=AgentRun('test',build(old),EventLog());before=r.world.digest()
            with self.assertRaises(ValueError):self.migration(r,bad)
            self.assertEqual(r.world.digest(),before)
            self.assertEqual(len(r.log),0)
        r=AgentRun('test',build(old),EventLog())
        self.migration(r,new)
        before=r.world.digest()
        with self.assertRaises(ValueError):self.migration(r,new)
        self.assertEqual(r.world.digest(),before)
        self.assertTrue(submit(r.world,r.log,'tang_xiaolan','consume',{'target':'封装面包'}).ok)
        before=r.world.digest()
        with self.assertRaises(ValueError):self.migration(r,new)
        self.assertEqual(r.world.digest(),before)
        self.assertNotIn('wrapped_bread',r.world.entities)


if __name__=='__main__':unittest.main()
