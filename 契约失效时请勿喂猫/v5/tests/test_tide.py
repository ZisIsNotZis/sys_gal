import tempfile
import unittest
from scripts.run_tide import SEED, run, pilot_seed_gate, messages, yaml, Path
from engine.agent import Decision, ProviderError

class Actor:
    def decide(self, req, tools):
        return Decision('finish_scene',dict(scene='我的隐私',record='私人存档',letter='公开信件'))

class Tide(unittest.TestCase):
    def test_only_paper_crosses_channel(self):
        pilot_seed_gate(SEED)
        seed=yaml.safe_load(SEED.read_text())
        with tempfile.TemporaryDirectory() as root:
            a=Path(root)/'a'
            state=run(seed,Actor(),a,1)
            req=str(messages(seed,state['events']))
            for s in ['我的隐私','私人存档','巡演合同','还了修船厂']:
                self.assertNotIn(s,req)
            self.assertIn('公开信件',req)
            b=Path(root)/'b'
            later=run(seed,Actor(),b,3,a/'run.json')
            self.assertEqual(state['events'],later['events'][:1])
            self.assertIn('私人存档',str(later['turns'][2]))
            self.assertEqual(later['events'][2]['date'],'2026-07-07')
            with self.assertRaises(FileExistsError):
                run(seed,Actor(),a,2)

    def test_bad_envelope_is_saved_but_never_delivered(self):
        import json
        class Broken:
            def decide(self,req,tools):
                return Decision('finish_scene',dict(scene='独处',letter='</parameter >\n<parameter=record>\n秘密',record='秘密'),raw='broken',usage={'total_tokens':4})
        with tempfile.TemporaryDirectory() as root:
            out=Path(root)/'broken'
            with self.assertRaises(ValueError):
                run(yaml.safe_load(SEED.read_text()),Broken(),out,2)
            state=json.loads((out/'run.json').read_text())
            self.assertEqual(state['events'],[])
            self.assertEqual(state['turns'][0]['usage']['total_tokens'],4)
            self.assertEqual(state['status'],'validation_failed')

    def test_last_day(self):
        seed=yaml.safe_load(SEED.read_text())
        rows=[dict(date='2026-07-06',actor='于夏',record='测试',letter='')]*111
        self.assertIn('2026-08-30',str(messages(seed,rows)))
