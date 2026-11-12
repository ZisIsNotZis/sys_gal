"""Authored scenery supports actual reading/opening without new evidence."""
import copy
import unittest

import library  # noqa: F401
from engine.core import Entity
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import load
from engine.surface import glance
from stories.s7_campus_12d.scenario import DEFAULT_SEED, play


class CampusPromisedFixturesTests(unittest.TestCase):
    def setUp(self):
        self.world, self.log = load(DEFAULT_SEED), EventLog()

    def act(self, actor, verb, **args):
        result = submit(self.world, self.log, actor, verb, args)
        self.assertTrue(result.ok, result.reason)
        return result

    def reject(self, actor, verb, **args):
        before = self.world.digest()
        result = submit(self.world, self.log, actor, verb, args)
        self.assertFalse(result.ok)
        self.assertEqual(self.world.digest(), before)
        self.assertEqual(result.event.atoms, ())
        return result

    def test_reporter_reads_real_fixed_notice_only_after_reading(self):
        knowledge = copy.deepcopy(self.world.knowledge)
        self.act('reporter_xu', 'move', target='校区街口')
        before = len(self.world.memory['tang_xiaolan'])
        self.assertIn('公告橱窗', str(glance(self.world, 'reporter_xu')))
        self.assertNotIn('每日08:00', str(glance(self.world, 'reporter_xu')))
        result = self.act('reporter_xu', 'read', target='公告橱窗')
        text = ' '.join(result.texts)
        self.assertIn('每日08:00开馆，17:00闭馆', text)
        self.assertIn(self.world.get('lane_notice_display', 'marks')[0]['text'],
                      self.world.get('duty_notice', 'marks')[0]['text'])
        self.assertEqual(self.world.knowledge, knowledge)
        self.assertNotIn('每日08:00', str(self.world.memory['tang_xiaolan'][before:]))
        self.reject('reporter_xu', 'take', target='公告橱窗')
        self.reject('reporter_xu', 'write', target='公告橱窗', text='另开窗口')

    def test_old_cupboard_opens_empty_and_accepts_only_real_placed_items(self):
        result = self.act('wang_licheng', 'open', target='走廊尽头的旧物柜')
        self.assertIn('未见物品', ' '.join(result.texts))
        self.assertEqual(self.world.children('courtyard_old_cupboard'), [])
        self.reject('wang_licheng', 'take', target='旧物柜')
        self.assertEqual(self.world.container('wang_shouyi'), 'old_courtyard')
        self.act('wang_licheng', 'take', target='红色哨子')
        self.act('wang_licheng', 'place', target='红色哨子', to='旧物柜')
        self.assertEqual(self.world.container('old_whistle'), 'courtyard_old_cupboard')
        self.assertEqual(replay(lambda: load(DEFAULT_SEED), self.log).digest(), self.world.digest())

    def test_closed_and_private_contents_are_not_revealed_by_new_fixture(self):
        self.world.add(Entity('plain_block', 'object', '测试木块'),
                       parent='courtyard_old_cupboard')
        self.world.add(Entity('private_note', 'object', '私密短笺'),
                       parent='courtyard_old_cupboard', state={'private_to': 'chen_mother'})
        self.assertIn('旧物柜', str(glance(self.world, 'wang_licheng')))
        self.assertNotIn('测试木块', str(glance(self.world, 'wang_licheng')))
        self.assertNotIn('私密短笺', str(glance(self.world, 'wang_licheng')))
        result = self.act('wang_licheng', 'open', target='旧物柜')
        self.assertIn('测试木块', ' '.join(result.texts))
        self.assertNotIn('私密短笺', ' '.join(result.texts))
        self.assertNotIn('私密短笺', str(glance(self.world, 'wang_licheng')))
        self.reject('wang_licheng', 'take', target='私密短笺')

    def test_out_of_view_targets_do_not_teleport_or_reveal_people(self):
        self.reject('reporter_xu', 'open', target='旧物柜')
        self.assertEqual(self.world.container('reporter_xu'), 'campus_cafe')
        self.reject('reporter_xu', 'take', target='旧物柜')
        self.act('reporter_xu', 'move', target='校区街口')
        self.act('reporter_xu', 'leave_scene')
        self.reject('reporter_xu', 'read', target='公告橱窗')
        self.assertEqual(self.world.container('reporter_xu'), 'reporter_xu_offstage')

    def test_existing_offline_routes_keep_distinct_endings(self):
        self.assertNotEqual(play('a').summary['结局'], play('b').summary['结局'])


if __name__ == '__main__':
    unittest.main()
