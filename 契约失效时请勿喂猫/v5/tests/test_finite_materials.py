"""Finite new resources are prospective conditions, never retroactive success."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import yaml
import library  # noqa: F401
from engine.events import EventLog, replay
from engine.render import describe
from engine.rules import submit
from engine.seed import build, load
from stories.affordance_repair import apply_repairs
from stories.agent_loop import AgentRun
from stories.common import transcript
from stories.s7_campus_12d.scenario import DEFAULT_SEED

MATERIALS = ('writing_sheet_a', 'writing_sheet_b', 'writing_sheet_c', 'archive_copy_pad')
SURFACES = ('archive_wooden_table', 'courtyard_porch_stool')


def old_seed(new):
    old = copy.deepcopy(new)
    old['objects'] = [o for o in old['objects'] if o['id'] not in MATERIALS]
    for o in old['objects']:
        if o['id'] in SURFACES:
            o['state'].pop('surface', None)
    return old


class FiniteMaterialTests(unittest.TestCase):
    def setUp(self):
        self.new = yaml.safe_load(DEFAULT_SEED.read_text(encoding='utf8'))
        self.old = old_seed(self.new)
        self.run = AgentRun('test', build(self.old), EventLog())
        self.spec = json.loads((DEFAULT_SEED.parent/'material_repair.json').read_text(encoding='utf8'))

    def apply(self, new=None, spec=None):
        with tempfile.TemporaryDirectory() as td:
            p, s = Path(td)/'spec.json', Path(td)/'seed.yml'
            p.write_text(json.dumps(self.spec if spec is None else spec, ensure_ascii=False), encoding='utf8')
            s.write_text(yaml.safe_dump(self.new if new is None else new, allow_unicode=True), encoding='utf8')
            return apply_repairs(self.run, p, s)

    def act(self, actor, verb, **args):
        r = submit(self.run.world, self.run.log, actor, verb, args)
        self.assertTrue(r.ok, r.reason)
        return r

    def test_actual_three_papers_copy_consumption_and_no_free_replenishment(self):
        self.apply()
        w = self.run.world
        for place in ('校区街口', '辅导员办公室'):
            self.act('old_zhou', 'move', target=place)
        for name in ('书写单页甲', '书写单页乙', '书写单页丙'):
            self.act('old_zhou', 'take', target=name)
        for place in ('校区街口', '校史档案室'):
            self.act('old_zhou', 'move', target=place)
        original = copy.deepcopy(w.get('paper_ledger', 'marks'))
        self.assertFalse(submit(w, self.run.log, 'old_zhou', 'take', {'target':'档案复写垫'}).ok)
        secret = original[0]['text']
        before = copy.deepcopy(w.memory)
        for i, paper in enumerate(('书写单页甲', '书写单页乙', '书写单页丙')):
            self.act('old_zhou', 'copy', target='台风纸质台账', paper=paper)
            self.assertNotIn(MATERIALS[i], w.entities)
        self.assertEqual(w.get('paper_ledger', 'marks'), original)
        self.assertEqual(w.flags['copy_seq'], 3)
        self.assertFalse(submit(w, self.run.log, 'old_zhou', 'copy', {'target':'台风纸质台账'}).ok)
        self.assertEqual(w.flags['copy_seq'], 3)
        self.assertFalse(submit(w, self.run.log, 'old_zhou', 'take', {'target':'书写单页甲'}).ok)
        for actor in before:
            self.assertNotIn(secret, str(w.memory[actor][len(before[actor]):]))
        self.assertNotIn(secret, describe(w, 'copy_1', 'old_zhou', detail=True))
        r = self.act('old_zhou', 'read', target='抄件1')
        self.assertIn(secret, str(r.texts))
        self.assertNotIn(secret, str(w.memory['chen_mo']))
        self.assertEqual(replay(lambda: build(self.old), self.run.log).digest(), w.digest())

    def test_surface_changes_only_location_words_and_container_stays_inside(self):
        w = self.run.world
        old_parent = dict(w.parent)
        self.apply()
        self.assertEqual(w.parent, {**old_parent, **{e: self.run.world.parent[e] for e in MATERIALS}})
        r = self.act('chen_mo', 'place', target='撤离通知书原件', to='木桌桌面')
        self.assertIn('档案木桌上', str(r.texts))
        self.assertNotIn('放进', str(r.texts))
        self.assertIn('在档案木桌上', describe(w, 'evacuation_original', 'chen_mo'))
        self.act('lin_yao', 'open', target='深蓝文件夹')
        r = self.act('lin_yao', 'place', target='无障碍方案', to='深蓝文件夹')
        self.assertIn('放进了深蓝文件夹里', str(r.texts))
        self.assertIn('在深蓝文件夹里', describe(w, 'project_plan', 'lin_yao'))
        self.assertEqual(w.container('project_plan'), 'lin_folder')

    def test_migration_preserves_prefix_deadlines_sessions_and_notifies_only_sight(self):
        r, w = self.run, self.run.world
        self.act('chen_mo', 'speak', text='找不到备用纸，先保留这个失败。')
        prefix = copy.deepcopy(r.log.to_json())
        r.history = {'chen_mo':[{'role':'user','content':'历史'}]}
        r.messages = [{'old':'session'}]
        preserved = copy.deepcopy((w.parent, w.clock, w.schedule, r.history, r.messages, w.beliefs))
        mother_memory = copy.deepcopy(w.memory['chen_mother'])
        self.apply()
        self.assertEqual(r.log.to_json()[:-1], prefix)
        parent, clock, schedule, history, messages, beliefs = preserved
        self.assertEqual({e:p for e,p in w.parent.items() if e not in MATERIALS}, parent)
        self.assertEqual((w.clock,w.schedule,r.history,r.messages,w.beliefs), (clock,schedule,history,messages,beliefs))
        self.assertEqual(w.memory['chen_mother'][:len(mother_memory)], mother_memory)
        for hidden in ('书写单页', '档案复写垫'):
            self.assertNotIn(hidden, str(w.memory['chen_mother'][len(mother_memory):]))
        self.assertFalse(any(a['op'] in ('clock','move','schedule','unschedule','flag') for a in r.log.events[-1].atoms))
        r.summary={'结局':'观察'}
        self.assertIn('有限独立空白单页', transcript(r,'材料接入'))
        self.assertEqual(replay(lambda: build(self.old), r.log).digest(), w.digest())

    def test_strict_templates_and_late_invalid_change_are_atomic(self):
        for key,value in (('marks', []), ('count', 3), ('opens','door'), ('money', 100),
                          ('private_to','chen_mo'), ('portable', 1)):
            new = copy.deepcopy(self.new)
            next(o for o in new['objects'] if o['id']=='writing_sheet_c')['state'][key]=value
            before=self.run.world.digest()
            with self.assertRaises(ValueError): self.apply(new)
            self.assertEqual(self.run.world.digest(),before)
            self.assertEqual(len(self.run.log),0)
        for parent in ('chen_mo','lin_folder'):
            new=copy.deepcopy(self.new)
            next(o for o in new['objects'] if o['id']=='writing_sheet_c')['parent']=parent
            with self.assertRaises(ValueError): self.apply(new)
        for field in ('identity',):
            new=copy.deepcopy(self.new)
            next(o for o in new['objects'] if o['id']=='writing_sheet_c')[field]='hidden content'
            with self.assertRaises(ValueError): self.apply(new)
        new=copy.deepcopy(self.new)
        next(p for p in new['places'] if p['id']=='campus_counselor').setdefault('state',{})['private_to']='teacher_fang'
        with self.assertRaises(ValueError): self.apply(new)
        self.assertEqual(len(self.run.log),0)

    def test_surface_requires_absent_fixed_public_configuration_and_no_repeat(self):
        bad=copy.deepcopy(self.spec)
        bad['changes'][-1]['after']=False
        before=self.run.world.digest()
        with self.assertRaises(ValueError): self.apply(spec=bad)
        self.assertEqual(before,self.run.world.digest())
        self.apply()
        before=self.run.world.digest()
        with self.assertRaises(ValueError): self.apply()
        self.assertEqual(before,self.run.world.digest())

    def test_original_add_spec_still_adds_surface_enabled_table_from_earlier_checkpoint(self):
        older=copy.deepcopy(self.old)
        older['objects']=[o for o in older['objects'] if o['id'] not in SURFACES]
        for o in older['objects']:
            if o['id'] in ('draft_article','draft_envelope'): o['state'].pop('accepts',None)
        self.run=AgentRun('test',build(older),EventLog())
        spec=json.loads((DEFAULT_SEED.parent/'affordance_repair.json').read_text(encoding='utf8'))
        self.apply(spec=spec)
        self.assertIs(self.run.world.get('archive_wooden_table','surface'),True)
        self.assertEqual(replay(lambda:build(older),self.run.log).digest(),self.run.world.digest())


if __name__=='__main__': unittest.main()
