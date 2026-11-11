"""Acyclic containment is insufficient: a destination needs physical capacity."""
import copy
import unittest
import library
from engine.agent import Decision, MockProvider, agent_turn
from engine.checkpoint import restore, snapshot
from engine.core import apply_atom
from engine.events import Event, EventLog, replay
from engine.resolve import in_sight
from engine.rules import submit
from engine.seed import build, load
from stories.s6_parcel_station.scenario import DEFAULT_SEED


def seed():
    return {"story": "placement-capability", "date": "2026-06-01", "start_clock": 600,
            "places": [{"id": "room", "name": "本屋"},
                       {"id": "hall", "name": "隔屋", "parent": "room", "state": {"door": "open"}}],
            "people": [{"id": "a", "name": "甲", "parent": "room", "knows": ["room", "b"]},
                       {"id": "b", "name": "乙", "parent": "room", "knows": ["room", "a"]}],
            "objects": [
                {"id": "item", "name": "物件", "parent": "a", "state": {"portable": True}},
                {"id": "pen", "name": "台边签字笔", "parent": "room", "state": {"portable": True, "implement": "ink"}},
                {"id": "box", "name": "开放盒", "parent": "room", "state": {"closed": False}},
                {"id": "envelope", "name": "空信封", "parent": "room", "state": {"closed": False}},
                {"id": "table", "name": "桌面", "parent": "room", "state": {"surface": True}},
                {"id": "paper", "name": "普通纸", "parent": "room", "state": {"accepts": ["ink"]}},
            ]}


class PlacementCapabilityTests(unittest.TestCase):
    def place(self, world, log, destination):
        return submit(world, log, "a", "place", {"target": "物件", "to": destination})

    def test_real_cash_to_fuzzy_counter_cannot_enter_the_pen_or_undo_handoff(self):
        # Preserve the observed old seed's missing-counter condition. The new
        # seed's declared surface is covered by test_parcel_honest_affordances.
        def historical_world():
            w = load(DEFAULT_SEED)
            w.remove('station_counter_surface')
            return w
        world, log = historical_world(), EventLog()
        given = submit(world, log, "station_owner", "give", {"target": "赔付现金", "to": "林早"})
        self.assertTrue(given.ok, given.reason)
        prefix = copy.deepcopy(log.to_json())
        before = world.digest()
        turn = agent_turn(world, log, "senior_clerk", MockProvider([
            Decision("place", {"target": "赔付现金", "to": "柜台"})]), {})
        self.assertFalse(turn.receipt.ok)
        self.assertIn("容器", turn.receipt.reason)
        self.assertEqual(world.digest(), before)
        self.assertEqual(world.container("compensation_cash"), "senior_clerk")
        self.assertEqual(log.to_json()[:len(prefix)], prefix)
        self.assertIn("快递站", " ".join(turn.receipt.hints))
        self.assertTrue(submit(world, log, "senior_clerk", "place", {
            "target": "赔付现金", "to": "快递站"}).ok)
        self.assertEqual(replay(historical_world, log).digest(), world.digest())

    def test_place_room_hands_open_boxes_envelope_and_declared_surface_stay_legal(self):
        for destination, parent in (("本屋", "room"), ("乙", "b"),
                                    ("开放盒", "box"), ("空信封", "envelope"), ("桌面", "table")):
            with self.subTest(destination=destination):
                world, log = build(seed()), EventLog()
                result = self.place(world, log, destination)
                self.assertTrue(result.ok, result.reason)
                self.assertEqual(world.container("item"), parent)
                if parent in ("a", "b"):
                    self.assertIn("手中", result.texts[0])
                    self.assertNotIn("进了", result.texts[0])
                self.assertEqual(replay(lambda: build(seed()), log).digest(), world.digest())

    def test_ordinary_object_and_writable_paper_are_not_implicit_containers(self):
        for destination in ("台边签字笔", "普通纸"):
            world, log = build(seed()), EventLog()
            before = world.digest()
            result = self.place(world, log, destination)
            self.assertFalse(result.ok)
            self.assertEqual(world.digest(), before)
            self.assertEqual(log.events[-1].atoms, ())

    def test_existing_child_does_not_grant_capacity_to_an_undeclared_object(self):
        data = seed()
        data["objects"].append({"id": "child", "name": "旧内件", "parent": "pen"})
        world, log = build(data), EventLog()
        before = world.digest()
        self.assertFalse(self.place(world, log, "台边签字笔").ok)
        self.assertEqual(world.digest(), before)

    def test_closed_container_refuses_even_if_also_marked_surface(self):
        data = seed()
        next(o for o in data["objects"] if o["id"] == "box")["state"]["closed"] = True
        world, log = build(data), EventLog()
        before = world.digest()
        self.assertFalse(self.place(world, log, "开放盒").ok)
        self.assertEqual(world.digest(), before)
        # The current tree has no separate on-top/inside relation: closed hides
        # descendants, so a surface tag must not manufacture invisible placement.
        world.set_state("box", "surface", True)
        before = world.digest()
        self.assertFalse(self.place(world, log, "开放盒").ok)
        self.assertEqual(world.digest(), before)

    def test_visible_across_open_door_is_not_same_place_contact(self):
        for destination, eid in (("桌面", "table"), ("乙", "b")):
            data = seed()
            rows = data["objects"] if eid == "table" else data["people"]
            next(row for row in rows if row["id"] == eid)["parent"] = "hall"
            world, log = build(data), EventLog()
            self.assertTrue(in_sight(world, "a", eid))
            before = world.digest()
            result = self.place(world, log, destination)
            self.assertFalse(result.ok)
            self.assertIn("同处", result.reason)
            self.assertEqual(world.digest(), before)

    def test_person_destination_cannot_bypass_private_payload_access(self):
        data = seed()
        next(o for o in data["objects"] if o["id"] == "item")["state"]["private_to"] = "a"
        world, log = build(data), EventLog()
        before = world.digest()
        result = self.place(world, log, "乙")
        self.assertFalse(result.ok)
        self.assertEqual(world.digest(), before)
        self.assertEqual(world.memory["b"], [])

    def test_private_container_is_not_disclosed_as_a_legal_hint(self):
        data = seed()
        next(o for o in data["objects"] if o["id"] == "box")["state"]["private_to"] = "b"
        world, log = build(data), EventLog()
        result = self.place(world, log, "台边签字笔")
        self.assertFalse(result.ok)
        self.assertNotIn("开放盒", " ".join(result.hints))

    def test_legacy_invalid_move_can_remain_in_history_without_granting_future_capacity(self):
        data = seed()
        world, log = build(data), EventLog()
        atom = {"op": "move", "e": "item", "to": "pen"}
        apply_atom(world, atom)
        log.append(Event(1, world.clock, "intent", "a", "place", (atom,)))
        bad_prefix = copy.deepcopy(log.to_json())
        world, log = restore(snapshot(world, log))
        self.assertTrue(submit(world, log, "a", "take", {"target": "物件"}).ok)
        self.assertFalse(self.place(world, log, "台边签字笔").ok)
        self.assertEqual(log.to_json()[:1], bad_prefix)
        self.assertEqual(world.container("item"), "a")
        self.assertEqual(replay(lambda: build(data), log).digest(), world.digest())


if __name__ == "__main__":
    unittest.main()
