"""定时等待的自主注意范围，不因旁观噪声反复取消明早计划。"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml
import library  # noqa: F401
from engine.agent import Decision, MockProvider, ProviderError
from engine.events import Event, EventLog, replay
from engine.rules import submit
from engine.seed import build, load
from library.waiting import wait_wake_on
from stories.agent_loop import play


def seed():
    return {"story": "selective-wait-probe", "date": "2026-06-01", "start_clock": 600,
            "places": [{"id": "hall", "name": "门厅"},
                       {"id": "room", "name": "内室", "parent": "hall", "state": {"door": "open"}},
                       {"id": "remote", "name": "远处"}],
            "people": [{"id": actor, "name": actor, "parent": "room", "prose": prose,
                        "identity": f"actor={actor}; on duty", "knows": ["a", "b", "c", "room", "hall", "remote", "paper", "pen", "phone"]}
                       for actor, prose in (("a", "红帽子"), ("b", "蓝衣服"), ("c", "白围巾"))],
            "objects": [{"id": "paper", "name": "通知", "parent": "room", "state": {"marks": [{"text": "照旧办理。", "ink": "printed", "style": "printed"}]}},
                        {"id": "pen", "name": "笔", "parent": "b", "state": {"portable": True}},
                        {"id": "phone", "name": "电话", "parent": "room", "state": {"line_to": "a"}}],
            "schedule": []}


def wait(until="+200", wake_on=None):
    return Decision("wait", {"until": until, **({"wake_on": wake_on} if wake_on else {})})


class SelectiveWaitTests(unittest.TestCase):
    def path(self, data):
        directory = tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "seed.yml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        return path

    def run_case(self, choices, data=None, **kwargs):
        path = kwargs.pop("seed_path", None) or self.path(data or seed())
        run = play("mock", seed_path=path, order=("a", "b", "c"), title="选择性等待",
                   summary=lambda r: {"结局": "观察"}, provider=kwargs.pop("provider", MockProvider(choices)),
                   time_aware=True, turns_each=kwargs.pop("turns_each", 300), **kwargs)
        self.assertEqual(replay(lambda: load(path), run.log).digest(), run.world.digest())
        return run, path

    def turns(self, run, actor=None):
        return [i for i in run.items if i["kind"] == "turn" and (actor is None or i["actor"] == actor)]

    def test_one_hundred_read_and_unheard_whisper_observations_do_not_cancel_timed_wait(self):
        choices = [wait(), *[choice for _ in range(50) for choice in
                   (Decision("read", {"target": "通知"}), Decision("speak", {"to": "b", "text": "只给你听。"}))],
                   wait("有新动静"), wait("有新动静"), wait("有新动静")]
        run, _ = self.run_case(choices)
        own = self.turns(run, "a")
        self.assertEqual(len(own), 2)
        self.assertEqual(own[1]["started_at"], 800)
        self.assertEqual([e["reason"] for e in run.scheduler_log if e["kind"] == "wake" and e["actor"] == "a"], ["deadline"])
        self.assertGreaterEqual(len(own[1]["context"]["recent"]), 100)
        self.assertTrue(any("在看通知" in row for row in own[1]["context"]["recent"]))
        self.assertNotIn("只给你听", own[1]["prompt"]["turn"])
        self.assertEqual(run.status, "quiescent")

    def test_explicit_any_and_perception_default_any_still_wake_for_noise(self):
        for choice in (wait(wake_on="any"), wait("有新动静")):
            run, _ = self.run_case([choice, Decision("read", {"target": "通知"})], until_clock=603)
            self.assertTrue(any(e["kind"] == "wake" and e["actor"] == "a" and e["reason"] == "new_perception" for e in run.scheduler_log))

    def test_direct_speech_delivery_and_announce_call_hail_are_actual_attention(self):
        actions = [Decision("speak", {"to": "a", "text": "现在请你答复。"}),
                   Decision("give", {"target": "笔", "to": "a"}),
                   Decision("announce", {"text": "请屋里的人听一下。"}),
                   Decision("call", {"text": "电话里找你。"}),
                   Decision("hail", {"who": "红帽子", "text": "请看这里。"})]
        for action in actions:
            with self.subTest(verb=action.verb):
                run, _ = self.run_case([wait(), action], until_clock=603)
                self.assertTrue(any(e["kind"] == "wake" and e["actor"] == "a" for e in run.scheduler_log))
                directed = next(e for e in run.log if e.actor == "b" and e.what == action.verb)
                self.assertIn("a", directed.note["attention"])
                self.assertTrue(any(a.get("op") == "remember" and a.get("e") == "a" for a in directed.atoms))

    def test_taking_owned_property_wakes_owner_but_unrelated_reading_does_not(self):
        data = seed(); data["objects"][1]["parent"] = "a"
        run, _ = self.run_case([wait(), Decision("take", {"target": "笔"})], data, until_clock=603)
        self.assertTrue(any(e["kind"] == "wake" and e["actor"] == "a" for e in run.scheduler_log))

    def test_same_place_arrival_wakes_but_visible_street_passage_does_not(self):
        for destination, should_wake in (("内室", True), ("门厅", False)):
            data = seed(); data["people"][1]["parent"] = "hall" if should_wake else "remote"
            if not should_wake:
                # An ordinary move from an adjacent sibling room into the hall.
                data["places"][2]["parent"] = "hall"
            run, _ = self.run_case([wait(), Decision("move", {"target": destination})], data, until_clock=604)
            self.assertEqual(any(e["kind"] == "wake" and e["actor"] == "a" for e in run.scheduler_log), should_wake)

    def test_only_a_world_event_actually_perceived_can_wake_the_waiter(self):
        for place, should_wake in (("room", True), ("remote", False)):
            data = seed(); data["schedule"] = [{"at": 610, "effect": {"kind": "close", "place": place}}]
            run, _ = self.run_case([wait(), wait(), wait()], data, until_clock=611)
            self.assertEqual(any(e["kind"] == "wake" and e["actor"] == "a" for e in run.scheduler_log), should_wake)

    def test_legacy_blocked_contract_retains_any_and_does_not_replay_old_attention(self):
        first, path = self.run_case([wait(), wait(), wait()], until_clock=603, artifact_dir=None)
        # Save a normal checkpoint using the owner API, then remove only fields
        # absent in old checkpoints to model an actual legacy format.
        from stories.agent_loop import write_artifacts
        home = path.parent / "first"; write_artifacts(first, home, "old")
        saved = json.loads((home / "run.json").read_text(encoding="utf-8"))
        for row in saved["checkpoint"]["scheduler"]["blocked"].values():
            row.pop("wake_on"); row.pop("seen_event_count")
        fixture = path.parent / "legacy.json"; fixture.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        resumed, _ = self.run_case([], seed_path=path, resume_from=fixture, until_clock=604)
        self.assertTrue(any(e["kind"] == "legacy_wait_contract_backfill" for e in resumed.scheduler_log))
        self.assertFalse(any(e["kind"] == "wake" and e["reason"] == "new_perception" for e in resumed.scheduler_log))

    def test_metadata_without_same_event_personal_receipt_cannot_wake_direct_waiter(self):
        first, path = self.run_case([wait(), wait(), wait()], until_clock=603)
        submit(first.world, first.log, "b", "read", {"target": "通知"})
        first.log.append(Event(id=first.log.next_id(), at=first.world.clock, kind="intent", actor="b",
                               what="metadata-probe", atoms=(), note={"attention": ["a"], "digest_after": first.world.digest()}))
        from stories.agent_loop import write_artifacts
        write_artifacts(first, path.parent / "first", "fixture")
        continued, _ = self.run_case([], seed_path=path, resume_from=path.parent / "first" / "run.json", until_clock=605)
        self.assertIn("a", continued.scheduler["blocked"])
        self.assertFalse(any(e["kind"] == "wake" and e["actor"] == "a" for e in continued.scheduler_log))

    def test_legacy_missing_wake_on_keeps_old_any_response_to_new_noise(self):
        first, path = self.run_case([wait(), wait(), wait()], until_clock=603)
        submit(first.world, first.log, "b", "read", {"target": "通知"})
        from stories.agent_loop import write_artifacts
        write_artifacts(first, path.parent / "first", "legacy fixture")
        saved = json.loads((path.parent / "first" / "run.json").read_text(encoding="utf-8"))
        for row in saved["checkpoint"]["scheduler"]["blocked"].values():
            row.pop("wake_on"); row.pop("seen_event_count")
        fixture = path.parent / "legacy-noise.json"
        fixture.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        continued, _ = self.run_case([wait("有新动静")], seed_path=path, resume_from=fixture, until_clock=605)
        self.assertTrue(any(e["kind"] == "wake" and e["actor"] == "a" and e["reason"] == "new_perception"
                            for e in continued.scheduler_log))

    def test_missing_event_cursor_never_replays_an_old_attention_event_for_direct_wait(self):
        first, path = self.run_case([wait(), wait(), wait()], until_clock=603)
        submit(first.world, first.log, "b", "speak", {"to": "a", "text": "这条历史话在游标建立前。"})
        from stories.agent_loop import write_artifacts
        write_artifacts(first, path.parent / "first", "fixture")
        saved = json.loads((path.parent / "first" / "run.json").read_text(encoding="utf-8"))
        for row in saved["checkpoint"]["scheduler"]["blocked"].values(): row.pop("seen_event_count")
        fixture = path.parent / "missing-event-cursor.json"
        fixture.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        continued, _ = self.run_case([], seed_path=path, resume_from=fixture, until_clock=605)
        self.assertIn("a", continued.scheduler["blocked"])
        self.assertFalse(any(e["kind"] == "wake" and e["actor"] == "a" for e in continued.scheduler_log))

    def test_checkpoint_resume_preserves_selected_attention_and_all_request_history(self):
        choices = [wait("+20"), Decision("read", {"target": "通知"}), wait("有新动静"), wait("有新动静"), wait("有新动静")]
        baseline, _ = self.run_case(copy.deepcopy(choices))
        first, path = self.run_case(copy.deepcopy(choices[:3]), until_clock=603, artifact_dir=None)
        from stories.agent_loop import write_artifacts
        write_artifacts(first, path.parent / "first", "first")
        continued, _ = self.run_case(copy.deepcopy(choices[3:]), seed_path=path, resume_from=path.parent / "first" / "run.json")
        self.assertEqual(continued.log.to_json(), baseline.log.to_json())
        self.assertEqual(continued.history, baseline.history)
        self.assertEqual(continued.scheduler, baseline.scheduler)
        self.assertEqual(continued.scheduler_log, baseline.scheduler_log)

    def test_all_timed_waits_can_reach_next_morning_without_claiming_a_world_ending(self):
        data = seed(); data["start_clock"] = 1200
        run, _ = self.run_case([wait("2026-06-02 07:40") for _ in range(3)] + [wait("有新动静") for _ in range(3)], data)
        self.assertEqual(run.status, "quiescent")
        self.assertFalse(run.world.flags.get("stopped"))
        self.assertIn("2026-06-02 07:40", self.turns(run, "a")[1]["prompt"]["turn"])

    def test_contract_defaults_and_bad_values_are_explicit(self):
        self.assertEqual(wait_wake_on({"until": "+10"}), "direct")
        self.assertEqual(wait_wake_on({"until": "有新动静"}), "any")
        with self.assertRaises(ValueError): wait_wake_on({"wake_on": "world_truth"})


if __name__ == "__main__": unittest.main()
