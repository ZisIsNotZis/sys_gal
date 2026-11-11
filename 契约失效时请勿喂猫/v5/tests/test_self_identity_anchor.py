"""Named local self identity must not be inferred from other people's quotes."""
import unittest

import library  # noqa: F401
from engine.agent import Decision, MockProvider, agent_turn
from engine.events import EventLog
from engine.seed import build
from engine.surface import block, render_block


class SelfIdentityAnchorTests(unittest.TestCase):
    def test_actual_request_identifies_self_without_disclosing_unknown_other(self):
        world = build({
            'story': 'self anchor', 'date': '2026-06-01', 'start_clock': 0,
            'places': [{'id': 'room', 'name': '房间'}],
            'people': [
                {'id': 'self', 'name': '纪风', 'parent': 'room',
                 'identity': '你是班长，负责传递通知。'},
                {'id': 'other', 'name': '另一人的隐秘真名', 'parent': 'room',
                 'prose': '穿灰外套的人'},
            ],
        })
        log = EventLog()
        turn = agent_turn(world, log, 'self', MockProvider([Decision('wait', {})]), {})
        user = turn.context['request_messages'][-1]['content']
        self.assertIn('【你本人】纪风', user)
        self.assertNotIn('另一人的隐秘真名', user)
        self.assertEqual(user, render_block(turn.context['block']))
        self.assertEqual(turn.context['block']['glance']['self_name'], '纪风')
        self.assertEqual(render_block(block(world, 'self')).count('【你本人】'), 1)

    def test_archived_blocks_without_self_name_still_render_without_invention(self):
        old = {'glance': {'time': '09:00', 'place': '房间', 'self': '你在等人。',
                          'here': [], 'hands': []}, 'recent': [], 'beliefs': []}
        text = render_block(old)
        self.assertNotIn('【你本人】', text)
        self.assertIn('你在等人', text)

    def test_opening_relative_dates_remain_anchored_after_midnight(self):
        world = build({'story': 'opening date', 'date': '2026-06-08', 'start_clock': 990,
                       'places': [{'id': 'room', 'name': '房间'}],
                       'people': [{'id': 'a', 'name': '来客', 'parent': 'room',
                                   'identity': '你明天下午还会经过。'}]})
        world.clock = 1834
        text = render_block(block(world, 'a'))
        self.assertIn('【此刻】2026-06-09 06:34', text)
        self.assertIn('【开局经历与当时处境】（2026-06-08，其中相对日期按该日理解）', text)
        self.assertIn('你明天下午还会经过', text)


if __name__ == '__main__':
    unittest.main()
