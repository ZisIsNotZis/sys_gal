"""A noun in surrounding prose must not turn its room into that object."""
import unittest
from engine.core import Entity, World
from engine.resolve import resolve


class ReferenceBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.w = w = World()
        w.add(Entity('room', 'place', '阅览屋', prose='桌上有旧册和借阅登记'))
        w.add(Entity('actor', 'person', '读者'), parent='room')
        w.add(Entity('box', 'object', '封存箱'), parent='room', state={'closed': True})
        w.add(Entity('book', 'object', '借阅登记本', aliases=('旧登记册',)), parent='box')
        w.knowledge['actor'].append('book')

    def test_known_short_name_is_unseen_not_the_room(self):
        for ref in ('借阅登记', '桌上那本借阅登记', '旧登记'):
            with self.subTest(ref=ref):
                r = resolve(self.w, 'actor', ref)
                self.assertFalse(r)
                self.assertIn('你现在看不见', r.reason)
                self.assertIn('借阅登记本', r.hints[0])
                self.assertNotIn('封存箱', r.hints[0])

    def test_unregistered_thing_in_room_prose_is_not_a_room_alias(self):
        self.w.knowledge['actor'].clear()
        self.assertFalse(resolve(self.w, 'actor', '借阅登记'))
        self.assertEqual(resolve(self.w, 'actor', '阅览屋').eid, 'room')

    def test_visible_named_object_wins_and_private_names_stay_hidden(self):
        self.w.state['box']['closed'] = False
        self.assertEqual(resolve(self.w, 'actor', '旧登记').eid, 'book')
        self.w.state['book']['private_to'] = 'other'
        r = resolve(self.w, 'actor', '借阅登记')
        self.assertFalse(r)
        self.assertFalse(any('借阅登记本' in s for s in r.hints))


if __name__ == '__main__':
    unittest.main()
