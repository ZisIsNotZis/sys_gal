"""包含环不能成为世界；受污染证据仍可原样归档。"""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine import checkpoint
from engine.agent import Decision, MockProvider, agent_turn
from engine.core import Entity, World, apply_atom
from engine.events import Event, EventLog, dump_log, replay
from engine.resolve import resolve
from engine.rules import submit
from engine.seed import load, build
from stories.s6_parcel_station.scenario import DEFAULT_SEED


def fixture():
    w = World()
    for eid, kind, name, parent in (("room", "place", "房间", None),
                                    ("a", "person", "甲", "room"),
                                    ("box", "object", "大盒", "a"),
                                    ("small", "object", "小盒", "box"),
                                    ("table", "object", "桌子", "room")):
        state = {"portable": True}
        if eid in ("box", "small"):
            state["closed"] = False
        if eid == "table":
            state["surface"] = True
        w.add(Entity(eid, kind, name), parent=parent, state=state)
    return w


class TopologySafetyTests(unittest.TestCase):
    def test_self_and_descendant_place_refused_without_any_world_change(self):
        for destination in ("大盒", "小盒"):
            w, log = fixture(), EventLog()
            before = w.digest()
            receipt = submit(w, log, "a", "place", {"target": "大盒", "to": destination})
            self.assertFalse(receipt.ok)
            self.assertIn("自身", receipt.reason)
            self.assertEqual(before, w.digest())
            self.assertEqual(log.events[-1].atoms, ())

    def test_move_atomic_guard_rejects_cycles_missing_parent_and_missing_entity(self):
        for eid, parent in (("box", "box"), ("box", "small"),
                            ("box", "missing"), ("missing", "table"), ("box", None)):
            w = fixture()
            before = w.digest()
            with self.assertRaises(ValueError):
                apply_atom(w, {"op": "move", "e": eid, "to": parent})
            self.assertEqual(before, w.digest())

    def test_create_atomic_guard_precedes_any_mutation(self):
        for parent in ("new", "missing"):
            w = fixture()
            before = w.digest()
            with self.assertRaises(ValueError):
                apply_atom(w, {"op": "create", "e": {"id": "new", "name": "新盒", "kind": "object"}, "to": parent})
            self.assertEqual(before, w.digest())
        apply_atom(w, {"op": "create", "e": {"id": "new", "name": "新盒", "kind": "object"}, "to": "small"})
        w.validate_topology()

    def test_legal_nested_take_place_and_replay(self):
        w, log = fixture(), EventLog()
        for verb, args in (("place", {"target": "大盒", "to": "桌子"}),
                           ("take", {"target": "小盒"}),
                           ("place", {"target": "小盒", "to": "大盒"}),
                           ("take", {"target": "大盒"})):
            result = submit(w, log, "a", verb, args)
            self.assertTrue(result.ok, result.reason)
            w.validate_topology()
        self.assertEqual(replay(fixture, log).digest(), w.digest())

    def test_real_parcel_request_cannot_destroy_pen_visibility(self):
        w, log = load(DEFAULT_SEED), EventLog()
        # Historical missing-counter negative control, not the new seed view.
        w.remove('station_counter_surface')
        self.assertTrue(submit(w, log, "senior_clerk", "take", {"target": "柜台签字笔"}).ok)
        # There is no registered entity named 柜台. Its sole name-substring
        # match is the pen, not a real countertop destination.
        self.assertEqual(resolve(w, "senior_clerk", "柜台").eid, "counter_pen")
        before = w.digest()
        turn = agent_turn(w, log, "senior_clerk", MockProvider([
            Decision("place", {"target": "柜台签字笔", "to": "柜台"})]), {})
        self.assertFalse(turn.receipt.ok)
        self.assertEqual(before, w.digest())
        self.assertEqual(w.container("counter_pen"), "senior_clerk")
        self.assertTrue(resolve(w, "senior_clerk", "柜台签字笔").ok)
        self.assertTrue(submit(w, log, "senior_clerk", "place", {"target": "柜台签字笔", "to": "快递站"}).ok)
        w.validate_topology()

    def test_ambiguous_objects_are_not_chosen_by_arbitrary_id(self):
        w = fixture()
        w.add(Entity("pen1", "object", "黑色签字笔"), parent="room")
        w.add(Entity("pen2", "object", "红色签字笔"), parent="room")
        self.assertFalse(resolve(w, "a", "签字笔").ok)
        self.assertEqual(resolve(w, "a", "红色签字笔").eid, "pen2")
        before = w.digest()
        self.assertFalse(submit(w, EventLog(), "a", "place", {"target": "大盒", "to": "签字笔"}).ok)
        self.assertEqual(before, w.digest())

    def test_bad_checkpoint_rejected_even_with_matching_digest_but_archivable(self):
        for parent in ({"box": "box"}, {"box": "small", "small": "box"}, {"box": "missing"}, {"missing": "room"}):
            w = fixture()
            w.parent.update(parent)
            payload = checkpoint.snapshot(w, EventLog(), label="污染原证据")
            before = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            with self.assertRaises(checkpoint.CheckpointError):
                checkpoint.restore(payload)
            self.assertEqual(json.dumps(payload, ensure_ascii=False, sort_keys=True), before)
            self.assertEqual(json.loads(before)["world"]["parent"], w.parent)
            # Diagnostic traversal terminates; removal must not recurse into a loop.
            self.assertLessEqual(len(w.ancestors("box")), len(w.entities))
            with self.assertRaises(ValueError):
                w.remove("box")

    def test_corrupt_log_can_be_read_and_saved_but_cannot_be_replayed_as_healthy(self):
        row = Event(1, 0, "intent", "a", "place", ({"op": "move", "e": "box", "to": "box"},)).to_json()
        log = EventLog.from_json([copy.deepcopy(row)])
        self.assertEqual(json.loads(dump_log(log)), [row])
        with self.assertRaises(ValueError):
            replay(fixture, log)

    def test_bad_ancestor_types_and_unknown_child_keys_reject_as_checkpoint_errors(self):
        for invalid in ({}, [], ["room"], 7):
            with self.subTest(invalid=invalid):
                w = fixture()
                # box -> small -> malformed parent, reached inside the loop.
                w.parent["box"] = "small"
                w.parent["small"] = invalid
                before = w.digest()
                with self.assertRaises(ValueError):
                    w.validate_parent("box", "small")
                with self.assertRaises(checkpoint.CheckpointError):
                    checkpoint.restore(checkpoint.snapshot(w, EventLog()))
                self.assertEqual(w.digest(), before)
        w = fixture()
        w.parent["unregistered"] = "room"
        with self.assertRaises(checkpoint.CheckpointError):
            checkpoint.restore(checkpoint.snapshot(w, EventLog()))

    def test_seed_cycles_refused_but_forward_parent_succeeds(self):
        base = {"story": "topology", "places": [{"id": "room", "name": "屋"}]}
        for objects in ([{"id": "a", "name": "盒", "parent": "a"}],
                        [{"id": "a", "name": "盒", "parent": "b"},
                         {"id": "b", "name": "箱", "parent": "a"}]):
            with self.assertRaises(ValueError):
                build({**base, "objects": objects})
        w = build({**base, "objects": [{"id": "a", "name": "盒", "parent": "b"},
                                       {"id": "b", "name": "箱", "parent": "room"}]})
        self.assertEqual(w.container("a"), "b")
        self.assertEqual(w.place_of("a"), "room")
        w.validate_topology()


if __name__ == "__main__":
    unittest.main()
