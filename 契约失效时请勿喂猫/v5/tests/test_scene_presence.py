"""自主退场能力：新seed条件，不把口头道别追认为移动。"""
from pathlib import Path
import copy
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yaml
import library  # noqa: F401
from engine import checkpoint
from engine.agent import Decision, MockProvider
from engine.events import EventLog, replay
from engine.resolve import in_sight, resolve, resolve_place
from engine.rules import submit, advance_to
from engine.seed import build, load
from library.scene_presence import ROUTES_FLAG
from stories.agent_loop import play
from stories.s6_parcel_station.scenario import DEFAULT_SEED as PARCEL
from stories.s7_campus_12d.scenario import DEFAULT_SEED as CAMPUS


def seed():
    return {"story": "scene-presence", "date": "2026-06-01", "start_clock": 600,
            "places": [{"id": "gate", "name": "出口", "state": {"scene_boundary": True}},
                       {"id": "room", "name": "房间", "parent": "gate", "state": {"door": "open"}},
                       *[{"id": x+"_outside", "name": "场景外", "state": {"private_to": x, "offstage_for": x}} for x in ("a", "b")]],
            "people": [{"id": x, "name": x, "parent": "gate", "knows": ["a", "b", "gate", "room", "paper", "phone"],
                        "state": {"offstage_place": x+"_outside"}} for x in ("a", "b")],
            "objects": [{"id": "paper", "name": "纸页", "parent": "a", "state": {"portable": True, "marks": [{"ink": "ink", "text": "私下持有的一页文字"}]}},
                        {"id": "phone", "name": "电话", "parent": "gate", "state": {"line_to": "a"}}]}


class ScenePresenceTests(unittest.TestCase):
    def setUp(self):
        self.w, self.log = build(seed()), EventLog()

    def act(self, actor, verb, **args):
        receipt = submit(self.w, self.log, actor, verb, args)
        self.assertTrue(receipt.ok, receipt.reason)
        return receipt

    def denied(self, actor, verb, **args):
        before = self.w.digest()
        self.assertFalse(submit(self.w, self.log, actor, verb, args).ok)
        self.assertEqual(self.w.digest(), before)

    def test_actual_exit_carries_items_hides_scene_and_returns_only_to_origin(self):
        entities = dict(self.w.entities)
        self.act("a", "leave_scene")
        self.assertEqual(self.w.clock, 602)
        self.assertEqual(self.w.container("a"), "a_outside")
        self.assertEqual(self.w.container("paper"), "a")
        self.assertFalse(in_sight(self.w, "b", "a"))
        self.assertFalse(in_sight(self.w, "a", "b"))
        other = str(self.w.memory["b"])
        for secret in ("a_outside", "场景外", "到家", "睡", "私下持有"):
            self.assertNotIn(secret, other)
        self.act("a", "read", target="纸页")
        source = self.w.memory["a"][-1][1]
        self.act("a", "reflect", statement="我暂时想保留这页。", source=source)
        before = len(self.w.memory["a"])
        self.act("b", "speak", text="站内无关的说话")
        self.act("b", "announce", text="出口的普通广播")
        self.assertEqual(len(self.w.memory["a"]), before)
        self.act("a", "wait")
        advance_to(self.w, self.log, 700)
        self.assertEqual(self.w.container("a"), "a_outside", "no automatic return")
        self.denied("a", "reenter_scene", target="房间")
        returned = self.act("a", "reenter_scene")
        self.assertEqual(self.w.container("a"), "gate")
        self.assertNotIn("a", self.w.flags[ROUTES_FLAG])
        self.assertIn("b", returned.event.note["wake_attention"])
        self.assertEqual(self.w.entities, entities)
        self.assertEqual(replay(lambda: build(seed()), self.log).digest(), self.w.digest())

    def test_private_root_is_not_a_public_shortcut_or_guessable_destination(self):
        for ref in ("b_outside", "场景外"):
            self.assertFalse(resolve(self.w, "a", ref).ok)
            self.assertFalse(resolve_place(self.w, "a", ref).ok)
        self.act("a", "leave_scene")
        self.denied("a", "move", target="b_outside")
        self.denied("a", "move", target="出口")
        self.denied("a", "leave_scene")

    def test_locked_room_and_blocked_boundary_cannot_be_bypassed(self):
        self.act("a", "move", target="房间")
        self.w.set_state("room", "door", "closed")
        self.w.set_state("room", "locked", True)
        self.denied("a", "leave_scene")
        self.w.parent["a"] = "gate"
        for key, value in (("door", "closed"), ("locked", True), ("egress_blocked", True)):
            self.w.set_state("gate", key, value)
            self.denied("a", "leave_scene")
            self.w.unset_state("gate", key)
        self.denied("a", "leave_scene", target="房间")
        self.act("a", "leave_scene")
        self.w.set_state("gate", "locked", True)
        self.denied("a", "reenter_scene")
        self.assertIn("a", self.w.flags[ROUTES_FLAG], "blocked return must retain original route")

    def test_invalid_binding_and_unknown_return_have_no_effect(self):
        self.denied("a", "reenter_scene")
        for field, value in (("private_to", "b"), ("offstage_for", "b")):
            original = self.w.get("a_outside", field)
            self.w.set_state("a_outside", field, value)
            self.denied("a", "leave_scene")
            self.w.set_state("a_outside", field, original)
        self.w.set_state("a", "offstage_place", "b_outside")
        self.denied("a", "leave_scene")
        self.w.set_state("a", "offstage_place", "a_outside")
        self.w.parent["a"] = "a_outside"  # Starting outside does not invent a ticket.
        self.denied("a", "reenter_scene")

    def test_existing_explicit_telephone_channel_still_reaches_offstage_person(self):
        self.act("a", "leave_scene")
        self.act("b", "call", text="这句只通过原有电话通道送到。")
        self.assertIn("这句只通过原有电话通道送到", str(self.w.memory["a"]))
        self.assertEqual(self.w.container("a"), "a_outside")

    def test_checkpoint_preserves_ticket_full_prefix_and_no_seed_magic(self):
        self.act("a", "leave_scene")
        prefix = copy.deepcopy(self.log.to_json())
        w, log = checkpoint.restore(checkpoint.snapshot(self.w, self.log))
        self.assertEqual(log.to_json(), prefix)
        self.assertTrue(submit(w, log, "a", "reenter_scene", {}).ok)
        self.assertEqual(log.to_json()[:len(prefix)], prefix)
        self.assertEqual(replay(lambda: build(seed()), log).digest(), w.digest())
        legacy = seed()
        legacy["people"][0].pop("state")
        old = build(legacy)
        self.assertFalse(submit(old, EventLog(), "a", "leave_scene", {}).ok)

    def test_both_real_seeds_bind_every_actor_to_empty_private_root_and_one_boundary(self):
        for path, boundary in ((PARCEL, "parcel_porch"), (CAMPUS, "campus_lane")):
            w, log = load(path), EventLog()
            self.assertEqual([e for e in w.entities if w.get(e, "scene_boundary")], [boundary])
            private_roots = set()
            self.assertNotIn(ROUTES_FLAG, w.flags)
            for person in [e for e in w.entities if w.kind_of(e) == "person"]:
                outside = w.get(person, "offstage_place")
                self.assertNotIn(outside, private_roots)
                private_roots.add(outside)
                self.assertIsNone(w.container(outside))
                self.assertEqual(w.children(outside), [])
                self.assertEqual(w.get(outside, "private_to"), person)
                self.assertEqual(w.get(outside, "offstage_for"), person)
                source = w.place_of(person)
                # Actual normal movement into the boundary, never direct relocation.
                if source != boundary:
                    if w.container(source) != boundary and w.container(boundary) != source:
                        result = submit(w, log, person, "move", {"target": w.entities[w.container(source)].name})
                        self.assertTrue(result.ok, result.reason)
                    if w.place_of(person) != boundary:
                        result = submit(w, log, person, "move", {"target": w.entities[boundary].name})
                        self.assertTrue(result.ok, result.reason)
                self.assertTrue(submit(w, log, person, "leave_scene", {}).ok)
                self.assertTrue(submit(w, log, person, "reenter_scene", {}).ok)
            self.assertEqual(replay(lambda: load(path), log).digest(), w.digest())

    def test_actual_arrival_wakes_direct_waiter_but_offstage_noise_does_not(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"seed.yml"
            path.write_text(yaml.safe_dump(seed(), allow_unicode=True), encoding="utf8")
            run = play("mock", seed_path=path, order=("a", "b"), title="退返场离线探针",
                       summary=lambda r: {"结局": "观察"}, provider=MockProvider([
                           Decision("leave_scene", {}), Decision("wait", {"until": "+100"}),
                           Decision("reenter_scene", {}), Decision("wait", {"until": "有新动静"}),
                           Decision("wait", {"until": "有新动静"})]),
                       time_aware=True, turns_each=3, artifact_dir=Path(td)/"trace")
            self.assertTrue(any(row["kind"] == "wake" and row.get("actor") == "b" for row in run.scheduler_log))
            self.assertEqual(replay(lambda: load(path), run.log).digest(), run.world.digest())
            quiet = play("mock", seed_path=path, order=("a", "b"), title="场景外等待",
                         summary=lambda r: {"结局": "观察"}, provider=MockProvider([
                             Decision("leave_scene", {}), Decision("speak", {"text": "出口的无关动静"}),
                             Decision("wait", {"until": "+100", "wake_on": "any"}),
                             Decision("speak", {"text": "又一次出口的无关动静"}),
                             Decision("wait", {"until": "+100"})]),
                         time_aware=True, turns_each=3, until_clock=610, artifact_dir=Path(td)/"quiet")
            self.assertEqual(quiet.world.container("a"), "a_outside")
            self.assertFalse(any(row["kind"] == "wake" and row.get("actor") == "a" for row in quiet.scheduler_log))
            self.assertNotIn("出口的无关动静", str(quiet.world.memory["a"]))


if __name__ == "__main__":
    unittest.main()
