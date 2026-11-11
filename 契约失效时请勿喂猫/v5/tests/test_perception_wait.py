"""演员自选按感知等待；无事件的静止是quiescent，不是故事终点。"""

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
from engine.agent import Decision, MockProvider
from engine.events import replay
from engine.seed import load
from library.waiting import is_perception_wait, parse_until
from stories.agent_loop import play


def waiting(until="有新动静"):
    return Decision("wait", {"until": until})


def seed(*, remote_b=False, schedule=None):
    return {
        "story": "perception-wait-probe", "date": "2026-06-01", "start_clock": 0,
        "places": [{"id": "hall", "name": "门厅"}, {"id": "remote", "name": "远屋"}],
        "people": [{"id": actor, "name": name, "parent": "remote" if actor == "b" and remote_b else "hall",
                    "identity": "你正在值班。", "knows": ["a", "b", "hall", "remote"],
                    "believes": [{"about": actor, "says": "你正在值班。"}]}
                   for actor, name in (("a", "甲"), ("b", "乙"))],
        "objects": [], "schedule": schedule or [],
    }


def event(at, kind, **effect):
    return {"at": at, "effect": {"kind": kind, **effect}}


class PerceptionWaitTests(unittest.TestCase):
    def run_case(self, data, decisions, *, turns_each=8, until_clock=None, time_aware=True):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "seed.yml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        run = play("mock", seed_path=path, order=("a", "b"), title="按感知等待探针",
                   summary=lambda r: {"结局": "观察", "时刻": r.world.clock},
                   provider=MockProvider(decisions), turns_each=turns_each,
                   until_clock=until_clock, time_aware=time_aware,
                   artifact_dir=path.parent / "trace")
        self.assertEqual(replay(lambda: load(path), run.log).digest(), run.world.digest())
        return run, path

    def turns(self, run):
        return [i for i in run.items if i["kind"] == "turn"]

    def test_all_voluntarily_waiting_without_events_is_quiescent_at_original_clock(self):
        run, _ = self.run_case(seed(), [waiting(), waiting()])
        self.assertEqual(run.status, "quiescent")
        self.assertEqual(run.world.clock, 2)
        self.assertFalse(run.world.flags.get("stopped"))
        self.assertEqual(len(self.turns(run)), 2)
        self.assertFalse(any(e["kind"] == "wake" for e in run.scheduler_log))
        self.assertFalse(any(e["kind"] == "idle_advance" for e in run.scheduler_log))
        for actor in ("a", "b"):
            waiting_state = run.scheduler["blocked"][actor]
            self.assertEqual(waiting_state["mode"], "perception")
            self.assertIsNone(waiting_state["until"])
            self.assertEqual(waiting_state["seen_memory_count"], len(run.world.memory[actor]))

    def test_observation_horizon_alone_does_not_fast_forward_a_quiescent_world(self):
        run, _ = self.run_case(seed(), [waiting(), waiting()], until_clock=5000)
        self.assertEqual(run.status, "quiescent")
        self.assertEqual(run.world.clock, 2)

    def test_only_actual_perceiver_wakes_after_unseen_event_then_personal_reminder(self):
        data = seed(schedule=[event(20, "open", place="remote"),
                              event(40, "remind", who="a", about="b")])
        run, _ = self.run_case(data, [waiting(), waiting(), waiting()])
        self.assertEqual([t["actor"] for t in self.turns(run)], ["a", "b", "a"])
        self.assertEqual([t["started_at"] for t in self.turns(run)], [0, 1, 40])
        self.assertEqual([e.at for e in run.log if e.kind == "world"], [20, 40])
        self.assertEqual([(e["actor"], e["reason"]) for e in run.scheduler_log if e["kind"] == "wake"],
                         [("a", "new_perception")])
        self.assertEqual(run.status, "quiescent")
        self.assertIn("b", run.scheduler["blocked"])
        self.assertNotIn("远屋的门开了", self.turns(run)[0]["prompt"]["turn"])
        self.assertNotIn("远屋的门开了", self.turns(run)[2]["prompt"]["turn"])

    def test_unheard_remote_speech_is_not_a_wakeup_but_ready_peer_still_acts(self):
        run, _ = self.run_case(seed(remote_b=True),
                               [waiting(), Decision("speak", {"text": "我自己说一句。"}), waiting()])
        self.assertEqual([t["actor"] for t in self.turns(run)], ["a", "b", "b"])
        self.assertFalse(any(e["kind"] == "wake" and e["actor"] == "a" for e in run.scheduler_log))
        self.assertEqual(run.status, "quiescent")

    def test_heard_private_speech_wakes_waiter_without_a_chosen_deadline(self):
        run, _ = self.run_case(seed(),
                               [waiting(), Decision("speak", {"to": "甲", "text": "想请你听我说。"}),
                                waiting(), waiting()])
        self.assertEqual([t["actor"] for t in self.turns(run)], ["a", "b", "a", "b"])
        self.assertEqual([t["started_at"] for t in self.turns(run)], [0, 1, 2, 3])
        self.assertEqual(run.status, "quiescent")

    def test_timed_wait_remains_timed_and_does_not_wake_perception_only_peer(self):
        run, _ = self.run_case(seed(), [waiting(), waiting("+10"), waiting()])
        self.assertEqual([t["actor"] for t in self.turns(run)], ["a", "b", "b"])
        self.assertEqual([t["started_at"] for t in self.turns(run)], [0, 1, 11])
        self.assertEqual([(e["actor"], e["reason"]) for e in run.scheduler_log if e["kind"] == "wake"],
                         [("b", "deadline")])
        self.assertEqual(run.world.clock, 12)

    def test_negative_controls_short_wait_and_plus_three_are_not_promoted_to_indefinite(self):
        for choice, expected_clock in ((Decision("wait", {}), 5), (waiting("+3"), 7)):
            with self.subTest(args=choice.args):
                run, _ = self.run_case(seed(), [copy.deepcopy(choice) for _ in range(6)], turns_each=3)
                self.assertEqual(run.status, "turn_limit")
                self.assertEqual(run.world.clock, expected_clock)
                self.assertFalse(any(w.get("mode") == "perception" for w in run.scheduler["blocked"].values()))

    def test_woken_actor_obeys_next_available_after_zero_cost_choice(self):
        data = seed(schedule=[event(40, "remind", who="a", about="b")])
        reflect = Decision("reflect", {"statement": "我先不离开。", "source": "你正在值班。"})
        run, _ = self.run_case(data, [waiting(), waiting(), reflect, waiting()])
        self.assertEqual([t["started_at"] for t in self.turns(run)], [0, 1, 40, 41])
        self.assertIn(41, [e["to"] for e in run.scheduler_log if e["kind"] == "idle_advance"])
        self.assertEqual(run.status, "quiescent")

    def test_budget_exhaustion_stops_before_other_actor_or_future_event(self):
        run, _ = self.run_case(seed(schedule=[event(50, "stops", place="hall")]),
                               [waiting(), waiting()], turns_each=1)
        self.assertEqual(run.status, "turn_limit")
        self.assertEqual(run.world.clock, 1)
        self.assertEqual(len(self.turns(run)), 1)
        self.assertFalse(any(e["kind"] == "idle_advance" for e in run.scheduler_log))
        self.assertFalse(run.world.flags.get("stopped"))

    def test_perception_wait_is_explicitly_refused_without_scheduler_support(self):
        run, _ = self.run_case(seed(), [waiting(), Decision("wait", {})], turns_each=1, time_aware=False)
        self.assertFalse(self.turns(run)[0]["ok"])
        self.assertIn("未启用", self.turns(run)[0]["reason"])
        self.assertEqual(run.world.clock, 1)

    def test_wait_receipt_does_not_claim_sleep_leave_or_schedule_knowledge(self):
        run, _ = self.run_case(seed(), [waiting(), waiting()])
        text = self.turns(run)[0]["texts"][0]
        self.assertIn("自己实际看到或听到", text)
        self.assertIn("不是自动睡眠或离场", text)
        self.assertIn("没有定时唤醒", text)
        self.assertEqual(run.world.place_of("a"), "hall")
        self.assertTrue(is_perception_wait(" 有新动静 "))
        self.assertFalse(is_perception_wait("明天开门"))
        # Promise/time parsing must not accidentally accept an indefinite wait.
        with self.assertRaises(ValueError):
            parse_until("有新动静", 0, "2026-06-01")

    def test_resume_preserves_indefinite_blocks_and_contiguous_history(self):
        data = seed(schedule=[event(40, "remind", who="a", about="b")])
        baseline, _ = self.run_case(data, [waiting(), waiting(), waiting()])
        first, path = self.run_case(data, [waiting(), waiting()], until_clock=2)
        self.assertEqual(first.status, "observation_boundary")
        checkpoint_path = path.parent / "trace" / "run.json"
        saved = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        for waiting_state in saved["checkpoint"]["scheduler"]["blocked"].values():
            self.assertEqual(waiting_state["mode"], "perception")
            self.assertIsNone(waiting_state["until"])
        prefix = copy.deepcopy(first.log.to_json())
        resumed = play("mock", seed_path=path, order=("a", "b"), title="续跑探针", turns_each=8,
                       summary=lambda r: {"结局": "观察"}, provider=MockProvider([waiting()]),
                       resume_from=checkpoint_path, artifact_dir=path.parent / "resumed", time_aware=True)
        self.assertEqual(resumed.status, "quiescent")
        self.assertEqual(resumed.log.to_json()[:len(prefix)], prefix)
        self.assertEqual(resumed.log.to_json(), baseline.log.to_json())
        self.assertEqual(resumed.world.digest(), baseline.world.digest())
        self.assertEqual(resumed.history, baseline.history)
        self.assertEqual(resumed.scheduler, baseline.scheduler)
        self.assertEqual(resumed.scheduler_log, baseline.scheduler_log)

    def test_actual_world_stop_is_distinct_from_quiescence(self):
        run, _ = self.run_case(seed(schedule=[event(20, "stops", place="hall")]),
                               [waiting(), waiting()])
        self.assertEqual(run.status, "world_endpoint")
        self.assertEqual(run.world.clock, 20)
        self.assertTrue(run.world.flags["stopped"])


if __name__ == "__main__":
    unittest.main()
