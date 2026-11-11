"""New initial-condition experiment, not transplanted baseline history or romance."""
import unittest
import yaml

import library  # noqa: F401
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import load
from stories.s7_campus_12d.scenario import DEFAULT_SEED, play


class CampusPersonalStakesSeedTests(unittest.TestCase):
    def setUp(self):
        self.seed=yaml.safe_load(DEFAULT_SEED.read_text(encoding='utf8'))
        self.w=load(DEFAULT_SEED)

    def test_private_stakes_and_historical_blindness_survive_without_new_shared_truth(self):
        beginnings={'chen_mo':'你对林瑶的在意藏在帮忙里',
                    'lin_yao':'对你而言追问第二遍像乞讨',
                    'tang_xiaolan':'你希望有人在你不讲消息的时候也肯坐下来',
                    'chen_mother':'你希望儿子把不能答应的事早一点说',
                    'teacher_fang':'你想帮学生少走弯路',
                    'ji_feng':'你热心，也有一点把责任当成被选中的证明',
                    'old_zhou':'你想有人听你讲当年',
                    'wang_shouyi':'你觉得儿子总怕别人看你像个糊涂老人',
                    'wang_licheng':'你担心一句代签被剪成冒名',
                    'reporter_xu':'你希望唐小岚把草稿还给你'}
        self.assertEqual({e.id for e in self.w.entities.values() if e.kind=='person'},set(beginnings))
        for actor,start in beginnings.items():self.assertTrue(self.w.entities[actor].identity.startswith(start))
        self.assertIn('不知道他为什么走',self.w.entities['lin_yao'].identity)
        self.assertIn('没有看见他回来',self.w.entities['lin_yao'].identity)
        self.assertIn('不知道他是谁',self.w.entities['chen_mo'].identity)
        self.assertIn('没有去地下室',self.w.entities['old_zhou'].identity)
        self.assertIn('路线旁注不是你写的',self.w.entities['wang_licheng'].identity)
        self.assertIn('路线旁注是谁补的你没看见',self.w.entities['wang_shouyi'].identity)
        self.assertIn('不知道签名是谁执笔',self.w.entities['chen_mother'].identity)
        self.assertIn('不知道撤离文书谁执笔',self.w.entities['reporter_xu'].identity)
        self.assertEqual(self.w.get('evacuation_original','marks')[0]['style'],'wang_son_hand')
        self.assertEqual(self.w.get('evacuation_original','marks')[1]['style'],'unknown_hand')
        self.assertEqual(self.w.get('witness_memo','marks'),[])
        self.assertIn('来源没公开',self.w.entities['lin_yao'].identity)
        self.assertIn('没有得到公开传播的许可',self.w.entities['tang_xiaolan'].identity)

    def test_opening_business_knowledge_has_sources_but_no_read_or_receipt_history(self):
        for actor in ('chen_mo','lin_yao','teacher_fang'):
            initial=[text for _about,text in self.w.beliefs[actor] if text.startswith('开局业务知情：')]
            self.assertEqual(len(initial),1)
            self.assertIn('通知',initial[0])
            self.assertIn('材料收件簿',initial[0])
            self.assertFalse(self.w.memory[actor])
            for forbidden in ('22:05','23:30','王立成代写','楼道里哭声'):
                self.assertNotIn(forbidden,initial[0])
        self.assertIn('没有权限',self.w.entities['teacher_fang'].identity)
        self.assertEqual(self.w.get('private_ledger_adviser','consult_quota'),1)
        self.assertIn('一共能问一次',str(self.w.beliefs['chen_mo']))

    def test_nine_individual_papers_are_finite_and_public_without_extra_tools(self):
        pages=[e for e in self.w.entities if e.startswith('writing_sheet_')]
        self.assertEqual(len(pages),9)
        self.assertEqual(len({self.w.entities[e].name for e in pages}),9)
        self.assertEqual(sum(self.w.container(e)=='campus_archive' for e in pages),3)
        self.assertEqual(sum(self.w.container(e)=='campus_counselor' for e in pages),6)
        for page in pages:
            self.assertEqual(self.w.state[page],{'portable':True,'accepts':['ink','graphite']})
            self.assertEqual(self.w.children(page),[])
        self.assertEqual(sum(bool(self.w.get(e,'implement')) for e in self.w.entities),4)
        self.assertEqual(self.w.container('office_pen'),'teacher_fang')
        self.assertFalse(any(row['effect'].get('item') in pages for row in self.seed['schedule']))
        log=EventLog()
        for page in pages:
            actor='chen_mo' if self.w.container(page)=='campus_archive' else 'teacher_fang'
            self.assertTrue(submit(self.w,log,actor,'take',{'target':self.w.entities[page].name}).ok)
        self.assertTrue(submit(self.w,log,'chen_mo','write',{'target':'书写单页丁','text':'我只记自己愿意留下的一句话。'}).ok)
        self.assertEqual(replay(lambda:load(DEFAULT_SEED),log).digest(),self.w.digest())

    def test_real_institutional_delays_refusal_and_no_phantom_cabinet_remain(self):
        self.assertNotIn('铁柜',self.w.entities['campus_archive'].prose)
        self.assertEqual(self.w.container('borrowing_register'),'old_record_box')
        self.assertEqual(self.w.container('old_record_box'),'record_transfer_vault')
        self.assertTrue(self.w.get('record_transfer_vault','locked'))
        deliveries={r['effect'].get('item'):r['at'] for r in self.seed['schedule'] if r['effect']['kind']=='deliver'}
        self.assertEqual(deliveries,{'old_record_box':4800,'handover_stub':6240})
        self.assertEqual(str(self.seed['date']),'2026-03-16')
        self.assertEqual(max(r['at'] for r in self.seed['schedule']),16860)
        self.assertTrue(all(r['effect']['kind'] in ('open','close','deliver','post') for r in self.seed['schedule']))
        outcomes=[play(route).summary['结局'] for route in ('a','b')]
        self.assertNotEqual(*outcomes)


if __name__=='__main__':unittest.main()
