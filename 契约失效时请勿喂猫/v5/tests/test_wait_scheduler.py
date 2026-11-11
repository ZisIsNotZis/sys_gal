"""Actor-chosen waiting, perceptual wakeups, fair scheduling and causal resume."""
from __future__ import annotations
import copy
import json
import tempfile
import unittest
from pathlib import Path

import yaml
import library
from engine.agent import Decision, MockProvider, ProviderError
from engine.events import replay
from engine.seed import load
from library.waiting import parse_until
from stories.agent_loop import play


def wait(until='+100'):
    return Decision('wait',{'until':until})


def seed(*, start=0, remote_b=False, schedule=None):
    return {'story':'scheduler probe','date':'2026-06-01','start_clock':start,
        'places':[{'id':'hall','name':'门厅'}, {'id':'remote','name':'远屋'}],
        'people':[{'id':a,'name':name,'parent':'remote' if a=='b' and remote_b else 'hall',
                   'identity':'你正在值班。','knows':['a','b','hall','remote','table'],
                   'believes':[{'about':a,'says':'你正在值班。'}]}
                  for a,name in [('a','甲'),('b','乙')]],
        'objects':[{'id':'table','name':'桌子','parent':'hall'}],
        'schedule':schedule or []}


def effect(at,kind,**kwargs):
    return {'at':at,'effect':{'kind':kind,**kwargs}}


def stop(at):
    return effect(at,'stops',place='hall')


class SchedulerTests(unittest.TestCase):
    def run_case(self, data, decisions, *, turns_each=8, time_aware=True):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup)
        seed_path=Path(td.name)/'seed.yml'
        seed_path.write_text(yaml.safe_dump(data,allow_unicode=True),encoding='utf-8')
        run=play('mock',seed_path=seed_path,order=('a','b'),
                 summary=lambda r:{'结局':'探针结束','时刻':r.world.clock},title='调度探针',
                 turns_each=turns_each,provider=MockProvider(decisions),time_aware=time_aware,
                 artifact_dir=Path(td.name)/'trace')
        self.assertEqual(replay(lambda:load(seed_path),run.log).digest(),run.world.digest())
        return run,seed_path

    def turns(self,run):
        return [i for i in run.items if i['kind']=='turn']

    def test_ready_peer_prevents_jump_and_speech_wakes_waiter(self):
        run,_=self.run_case(seed(schedule=[stop(10)]),
            [wait(),Decision('speak',{'to':'甲','text':'我有事想和你说。'}),wait(),wait()])
        self.assertEqual([t['actor'] for t in self.turns(run)[:3]],['a','b','a'])
        self.assertEqual([t['started_at'] for t in self.turns(run)[:3]],[0,1,2])
        self.assertTrue(any(e['kind']=='wake' and e['actor']=='a' and e['reason']=='new_perception'
                            for e in run.scheduler_log))

    def test_unperceived_remote_speech_does_not_wake_waiter(self):
        run,_=self.run_case(seed(remote_b=True,schedule=[stop(5)]),
            [wait(),Decision('speak',{'text':'只有我自己在这里。'}),wait()])
        self.assertEqual([t['actor'] for t in self.turns(run)],['a','b','b'])
        self.assertFalse(any(e['kind']=='wake' and e['actor']=='a' for e in run.scheduler_log))

    def test_wait_confirmation_does_not_immediately_wake_its_owner(self):
        run,_=self.run_case(seed(schedule=[stop(10)]),[wait(),wait()])
        self.assertEqual(len(self.turns(run)),2)
        self.assertFalse(any(e['kind']=='wake' for e in run.scheduler_log))
        self.assertEqual(run.world.clock,10)

    def test_all_waiting_visits_every_event_at_its_original_time(self):
        data=seed(schedule=[effect(20,'open',place='remote'),effect(30,'close',place='remote'),stop(50)])
        run,_=self.run_case(data,[wait('+100'),wait('+200')])
        worlds=[e for e in run.log if e.kind=='world']
        self.assertEqual([e.at for e in worlds],[20,30,50])
        self.assertEqual(len(self.turns(run)),2)
        self.assertEqual([e['to'] for e in run.scheduler_log if e['kind']=='idle_advance'],[20,30,50])

    def test_simultaneous_events_drain_in_sequence_before_woken_actor_decides(self):
        data=seed(schedule=[effect(20,'open',place='remote'),effect(20,'close',place='remote'),
                            effect(20,'remind',who='a',about='b'),stop(30)])
        run,_=self.run_case(data,[wait(),wait(),wait()])
        worlds=[e for e in run.log if e.kind=='world' and e.at==20]
        self.assertEqual([e.what for e in worlds],['open','close','remind'])
        self.assertEqual(self.turns(run)[2]['started_at'],20)
        kinds=[i['kind'] for i in run.items]
        self.assertEqual(kinds[:6],['turn','turn','world','world','world','turn'])

    def test_explicit_wait_crosses_midnight_and_wakes_at_chosen_date(self):
        run,_=self.run_case(seed(start=1438,schedule=[stop(1450)]),
            [wait('2026-06-02 00:05'),wait('+20'),wait('+20')])
        self.assertEqual(self.turns(run)[2]['started_at'],1445)
        self.assertIn('2026-06-02 00:05',self.turns(run)[2]['prompt']['turn'])

    def test_zero_cost_reflection_is_fair_and_does_not_freeze_clock(self):
        decisions=[]
        for _ in range(4):
            decisions += [Decision('reflect',{'statement':'我先观察。','source':'你正在值班。'}),
                          Decision('touch',{'target':'桌子'})]
        run,_=self.run_case(seed(schedule=[stop(4)]),decisions)
        self.assertEqual([t['actor'] for t in self.turns(run)],['a','b']*4)
        self.assertEqual([t['started_at'] for t in self.turns(run)],[0,0,1,1,2,2,3,3])
        self.assertEqual(run.world.clock,4)
        self.assertEqual(run.status,'world_endpoint')

    def test_exhausted_budget_stops_instead_of_skipping_people_or_jumping_calendar(self):
        run,_=self.run_case(seed(schedule=[stop(50)]),[wait()],turns_each=1)
        self.assertEqual(run.status,'turn_limit')
        self.assertEqual(run.world.clock,1)
        self.assertEqual(len(self.turns(run)),1)
        self.assertFalse(any(e['kind']=='idle_advance' for e in run.scheduler_log))

    def test_fixed_mode_wait_until_is_an_explicit_refusal(self):
        run,path=self.run_case(seed(),[wait(),Decision('wait',{})],turns_each=1,time_aware=False)
        self.assertFalse(self.turns(run)[0]['ok'])
        self.assertIn('未启用',self.turns(run)[0]['reason'])
        self.assertEqual(run.world.clock,1)
        self.assertFalse(run.scheduler)

    def test_old_short_wait_keeps_legacy_one_minute_behavior(self):
        run,_=self.run_case(seed(),[Decision('wait',{}),Decision('wait',{})],turns_each=1,time_aware=False)
        self.assertEqual(run.world.clock,2)
        self.assertTrue(all(t['ok'] for t in self.turns(run)))

    def test_past_or_invalid_until_is_refused_without_blocking(self):
        for value in ('2026-05-31 23:59','garbage','+0','2026-06-02T00:00:30','2026-06-02T00:00+08:00'):
            with self.subTest(value=value):
                run,_=self.run_case(seed(),[wait(value)],turns_each=1)
                self.assertFalse(self.turns(run)[0]['ok'])
                self.assertFalse(run.scheduler['blocked'])
                self.assertEqual(run.world.clock,0)

    def test_resume_preserves_blocked_rotation_clock_cadence_and_sessions(self):
        class FailsAfterWaiting(MockProvider):
            def decide(self,messages,tools):
                if self.cursor==2:raise ProviderError('probe')
                return super().decide(messages,tools)
        data=seed(schedule=[effect(20,'remind',who='a',about='b'),stop(30)])
        baseline,path=self.run_case(data,[wait(),wait(),wait()])
        failed=play('mock',seed_path=path,order=('a','b'),summary=lambda r:{'结局':'探针结束'},
                    title='调度探针',turns_each=8,provider=FailsAfterWaiting([wait(),wait()]),
                    artifact_dir=path.parent/'failed',time_aware=True)
        self.assertEqual(failed.status,'provider_failed')
        checkpoint=json.loads((path.parent/'failed'/'run.json').read_text(encoding='utf-8'))
        self.assertIn('b',checkpoint['checkpoint']['scheduler']['blocked'])
        prefix=copy.deepcopy(failed.log.to_json())
        resumed=play('mock',seed_path=path,order=('a','b'),summary=lambda r:{'结局':'探针结束'},
                     title='调度探针',turns_each=8,provider=MockProvider([wait()]),
                     resume_from=path.parent/'failed'/'run.json',artifact_dir=path.parent/'resumed',time_aware=True)
        self.assertEqual(resumed.log.to_json(),baseline.log.to_json())
        self.assertEqual(resumed.history,baseline.history)
        self.assertEqual(resumed.scheduler,baseline.scheduler)
        self.assertEqual(resumed.scheduler_log,baseline.scheduler_log)
        self.assertEqual(resumed.log.to_json()[:len(prefix)],prefix)
        self.assertEqual((path.parent/'failed'/'run.json').read_text(encoding='utf-8'),
                         json.dumps(checkpoint,ensure_ascii=False,indent=1))

    def test_legacy_resume_upgrade_keeps_prefix_and_records_runtime_change(self):
        old,path=self.run_case(seed(schedule=[stop(10)]),[Decision('wait',{}),Decision('wait',{})],
                               turns_each=1,time_aware=False)
        oldlog=copy.deepcopy(old.log.to_json())
        upgraded=play('mock',seed_path=path,order=('a','b'),summary=lambda r:{'结局':'探针结束'},
            title='调度探针',turns_each=5,provider=MockProvider([wait(),wait()]),
            resume_from=path.parent/'trace'/'run.json',artifact_dir=path.parent/'upgraded',time_aware=True)
        self.assertEqual(upgraded.log.to_json()[:len(oldlog)],oldlog)
        self.assertEqual(upgraded.scheduler_log[0]['kind'],'runtime_upgrade')
        self.assertEqual(upgraded.scheduler_log[0]['at'],2)
        self.assertEqual(upgraded.world.clock,10)


class ProvenanceTests(unittest.TestCase):
    def test_resume_appends_current_source_without_overwriting_usage_or_original_grant(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'seed.yml'
            path.write_text(yaml.safe_dump(seed()),encoding='utf-8')
            args=dict(model='mock',seed_path=path,order=('a','b'),
                      summary=lambda r:{'结局':'探针结束'},title='来源探针')
            first=play(**args,turns_each=1,provider=MockProvider([
                Decision('wait',{},usage={'prompt_tokens':10,'completion_tokens':2,'total_tokens':12}),
                Decision('wait',{})]),artifact_dir=Path(td)/'first',
                spend={'grant':'original','provenance':{'source_commit':'old','seed_text':'original seed'}})
            resumed=play(**args,turns_each=2,provider=MockProvider([]),
                resume_from=Path(td)/'first'/'run.json',artifact_dir=Path(td)/'second',
                spend={'grant':'must not replace','provenance':{'source_commit':'new','code_sha256':'new hash'}})
            self.assertEqual(resumed.spend['grant'],'original')
            self.assertEqual(resumed.spend['total_tokens'],12)
            self.assertEqual([p['metadata']['source_commit'] for p in resumed.provenance],['old','new'])
            self.assertEqual(resumed.provenance[0]['metadata']['seed_text'],'original seed')
            self.assertNotEqual(resumed.provenance[0]['run_id'],resumed.provenance[1]['run_id'])

class ObservationBoundaryTests(unittest.TestCase):
    def run_probe(self,data,decisions,boundary):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'seed.yml'
            path.write_text(yaml.safe_dump(data,allow_unicode=True),encoding='utf-8')
            run=play('mock',seed_path=path,order=('a','b'),title='窗口探针',turns_each=8,
                     summary=lambda r:{'结局':'探针结束'},provider=MockProvider(decisions),
                     time_aware=True,until_clock=boundary,artifact_dir=Path(td)/'trace')
            self.assertEqual(replay(lambda:load(path),run.log).digest(),run.world.digest())
            saved=json.loads((Path(td)/'trace'/'run.json').read_text(encoding='utf-8'))
            return run,saved

    def test_boundary_caps_all_blocked_jump_and_drains_same_instant_effects(self):
        run,saved=self.run_probe(seed(schedule=[effect(10,'open',place='remote'),stop(50)]),
                                 [wait(),wait()],10)
        self.assertEqual(run.status,'observation_boundary')
        self.assertEqual(run.world.clock,10)
        self.assertEqual([e.what for e in run.log if e.kind=='world'],['open'])
        self.assertFalse(run.world.flags.get('stopped'))
        self.assertEqual(saved['observation'],{'until_clock':10,'actual_clock':10,'crossed_by_action':False})

    def test_action_crossing_boundary_settles_legally_then_records_actual_clock(self):
        data=seed()
        data['objects'][0]['state']={'accepts':['ink']}
        data['objects'] += [{'id':'pen','name':'笔','parent':'a','state':{'implement':'ink'}}]
        run,saved=self.run_probe(data,[Decision('write',{'target':'桌子','text':'值班记录'})],1)
        self.assertTrue(run.receipts[0].ok)
        self.assertEqual(run.world.clock,2)
        self.assertEqual(run.status,'observation_boundary')
        self.assertEqual(saved['observation'],{'until_clock':1,'actual_clock':2,'crossed_by_action':True})
        self.assertFalse(run.world.flags.get('stopped'))

if __name__=='__main__':unittest.main()
