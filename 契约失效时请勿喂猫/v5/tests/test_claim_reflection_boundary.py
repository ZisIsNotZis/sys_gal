"""Matching self-reported names do not merge two observed speakers."""
import unittest
import library
from engine.core import Entity, World
from engine.events import EventLog, replay
from engine.rules import submit


class ClaimedSpeakerReflectionTests(unittest.TestCase):
    def test_same_claimed_name_is_not_one_source_for_a_fragment(self):
        def build():
            w = World(start=600)
            w.add(Entity('room', 'place', '屋内'))
            for eid, name in [('listener', '听者'), ('a', '甲真名'), ('b', '乙真名')]:
                w.add(Entity(eid, 'person', name), parent='room')
            w.knowledge['a'] = ['listener']
            w.knowledge['b'] = ['listener']
            return w
        w, log = build(), EventLog()
        for actor in ('a', 'b'):
            self.assertTrue(submit(w, log, actor, 'speak', {'text':'我叫同名'}, library.EFFECTS).ok)
        fragment = '那天雨停以后我才走到门口'
        for actor in ('a', 'b'):
            self.assertTrue(submit(w, log, actor, 'speak', {
                'to':'听者', 'text': fragment + '。屋里的事我没有看见。'}, library.EFFECTS).ok)
        result = submit(w, log, 'listener', 'reflect', {
            'statement':'两段话同文，暂不能归给同一人', 'source':fragment}, library.EFFECTS)
        self.assertFalse(result.ok)
        self.assertIn('多条', result.reason)
        self.assertEqual(len(result.hints), 2)
        self.assertNotIn('甲真名', ' '.join(result.hints))
        self.assertNotIn('乙真名', ' '.join(result.hints))
        exact = result.hints[0].split('：', 1)[1]
        self.assertTrue(submit(w, log, 'listener', 'reflect', {
            'statement':'先记下这一条具体交付', 'source':exact}, library.EFFECTS).ok)
        self.assertEqual(replay(build, log).digest(), w.digest())


if __name__ == '__main__': unittest.main()
