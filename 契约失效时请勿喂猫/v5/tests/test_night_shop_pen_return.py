"""The last pen was left in the storeroom; it must be fetched before handover."""
import unittest
from engine.events import replay
from engine.seed import load
from stories.s4_night_shop.scenario import DEFAULT_SEED, play


class NightShopPenReturnTests(unittest.TestCase):
    def test_all_routes_fetch_the_actual_pen_without_changing_cash_endings(self):
        endings = set()
        for variant in 'abcd':
            with self.subTest(variant=variant):
                run = play(variant)
                turns = [x for x in run.items if x.get('kind') == 'turn']
                take = next(x for x in reversed(turns) if x['verb'] == 'take' and x['target'] == '笔')
                i = turns.index(take)
                self.assertEqual(take['context']['glance']['place'], '后仓')
                self.assertTrue(take['ok'])
                self.assertEqual((turns[i - 1]['verb'], turns[i - 1]['target']), ('move', '后仓'))
                self.assertEqual((turns[i + 1]['verb'], turns[i + 1]['target']), ('move', '店内'))
                self.assertEqual(turns[-1]['verb'], 'shift')
                self.assertEqual(turns[-1]['context']['glance']['place'], '店内')
                self.assertTrue(turns[-1]['ok'])
                self.assertEqual([r.reason for r in run.receipts if not r.ok], [])
                self.assertEqual(run.world.clock, 1929)
                self.assertEqual(replay(lambda: load(DEFAULT_SEED), run.log).digest(), run.world.digest())
                endings.add(run.summary['结局'])
        self.assertEqual(len(endings), 4)


if __name__ == '__main__':
    unittest.main()
