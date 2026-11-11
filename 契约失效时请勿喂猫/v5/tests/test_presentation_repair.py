import copy
import json
from pathlib import Path
import tempfile
import unittest
from engine.core import Entity, World
from engine.events import EventLog, replay
from engine.checkpoint import snapshot, restore
from stories.agent_loop import AgentRun
from stories.presentation_repair import apply_repairs


def world():
    w = World()
    w.add(Entity('room', 'place', '屋内', prose='桌上有一本纸册'))
    for actor in ('a', 'b'):
        w.add(Entity(actor, 'person', actor), parent='room')
    return w


class PresentationRepairTests(unittest.TestCase):
    def apply(self, run, changes):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/'repair.json'
            p.write_text(json.dumps({'reason':'错误的可见描述', 'changes':changes}), encoding='utf8')
            return apply_repairs(run, p)

    def test_explicit_correction_replays_without_rewriting_history_or_belief(self):
        w = world()
        w.memory['a'] = [[0, '桌上有一本纸册']]
        w.beliefs['a'] = [['room', '屋内有本子']]
        run = AgentRun('test', w, EventLog(), items=[
            {'kind':'turn','actor':'a','prompt':{'turn':'眼前：屋内（桌上有一本纸册）'}}])
        old_items, old_world = copy.deepcopy(run.items), copy.deepcopy(w)
        change = {'entity':'room','before':w.entities['room'].prose,'after':'桌上没有纸册'}
        self.apply(run, [change])
        self.assertEqual(run.items[:1], old_items)
        self.assertEqual(w.memory['a'][:1], old_world.memory['a'])
        self.assertEqual(w.beliefs, old_world.beliefs)
        self.assertEqual(w.parent, old_world.parent)
        self.assertEqual(w.entities, old_world.entities)
        self.assertEqual(w.memory['b'], [])
        self.assertIn('环境呈现更正', w.memory['a'][-1][1])
        replayed = replay(lambda: copy.deepcopy(old_world), run.log)
        self.assertEqual(replayed.digest(), w.digest())
        restored, log = restore(snapshot(w, run.log))
        self.assertEqual(restored.digest(), w.digest())
        self.assertEqual(log.to_json(), run.log.to_json())

    def test_last_turn_tool_result_is_corrected_but_unrelated_quote_is_not(self):
        run = AgentRun('test', world(), EventLog(), items=[
            {'kind':'turn','actor':'a','texts':['你细看：屋内（桌上有一本纸册）。']},
            {'kind':'turn','actor':'b','prompt':{'turn':'别人写着桌上有一本纸册'}}])
        self.apply(run, [{'entity':'room','before':'桌上有一本纸册','after':'空桌'}])
        self.assertEqual(len(run.world.memory['a']), 1)
        self.assertEqual(run.world.memory['b'], [])

    def test_stale_or_extended_patch_is_atomic_and_cannot_move_or_change_beliefs(self):
        for change in (
            {'entity':'room','before':'wrong','after':'new'},
            {'entity':'room','before':'桌上有一本纸册','after':'new','parent':'b'},
        ):
            run = AgentRun('test', world(), EventLog())
            before = run.world.digest()
            with self.assertRaises(ValueError):
                self.apply(run, [change])
            self.assertEqual(run.world.digest(), before)
            self.assertEqual(len(run.log), 0)


if __name__ == '__main__': unittest.main()
