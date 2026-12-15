"""显式opt-in的有界交互机会，不保证任何人物愿意合作或履约。"""
from __future__ import annotations

import builtins
import copy
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml
import library  # noqa: F401
from engine.agent import Decision, MockProvider, ProviderError
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build, load
from stories.agent_loop import play


def seed(noise=8):
    actors = ("a", "b", "old", *(f"n{i}" for i in range(noise)))
    return {"story": "interaction-probe", "date": "2026-06-01", "start_clock": 0,
            "places": [{"id": "hall", "name": "街口"},
                       {"id": "room", "name": "档案间", "parent": "hall"},
                       {"id": "court", "name": "中庭", "parent": "hall"}],
            "people": [{"id": actor, "name": actor, "parent": "court" if actor == "old" else "room",
                        "identity": f"actor={actor}; you are on duty", "knows": list(actors) + ["hall", "room", "court", "pen", "register", "table"]}
                       for actor in actors],
            "objects": [{"id": "pen", "name": "圆笔", "parent": "b", "state": {"portable": True, "implement": "ink"}},
                        {"id": "register", "name": "报名簿", "parent": "court", "state": {"records": True, "accepts": ["ink"], "marks": []}},
                        {"id": "table", "name": "桌面", "parent": "room"},
                        {"id": "notice", "name": "公共通知", "parent": "room",
                         "state": {"marks": [{"text": "今天按原有时段办理。", "ink": "printed", "style": "printed"}]}}],
            "schedule": [{"at": 100, "effect": {"kind": "stops", "place": "hall"}}]}


class PenProvider:
    def __init__(self, counts=None, old_policy="cooperate", fail_after=None, background="speak"):
        self.counts = dict(counts or {})
        self.old_policy = old_policy
        self.calls = 0
        self.fail_after = fail_after
        self.background = background

    def decide(self, messages, tools):
        if self.fail_after is not None and self.calls == self.fail_after:
            raise ProviderError("probe")
        actor = re.search(r"actor=([a-z0-9]+);", messages[0]["content"]).group(1)
        index = self.counts.get(actor, 0)
        self.counts[actor] = index + 1
        self.calls += 1
        if actor == "a":
            hands = next((line for line in messages[-1]["content"].splitlines() if line.startswith("【手里】")), "")
            if index in (1, 4) and "圆笔" not in hands:
                # Stay at the handoff until the pen has actually arrived. The
                # old fixture left first, then relied on cross-room giving.
                self.counts[actor] = index
                return Decision("wait", {"until": "有新动静"})
            plan = [Decision("speak", {"to": "b", "text": "借笔给老周用，用完还你。"}),
                    Decision("move", {"target": "街口"}), Decision("move", {"target": "中庭"}),
                    Decision("give", {"target": "圆笔", "to": "old"}),
                    Decision("move", {"target": "街口"}), Decision("move", {"target": "档案间"}),
                    Decision("give", {"target": "圆笔", "to": "b"})]
            return copy.deepcopy(plan[index]) if index < len(plan) else Decision("wait", {"until": "有新动静"})
        if actor == "b":
            return Decision("give", {"target": "圆笔", "to": "a"}) if index == 0 else Decision("wait", {"until": "有新动静"})
        if actor == "old":
            hands = next((line for line in messages[-1]["content"].splitlines() if line.startswith("【手里】")), "")
            if "圆笔" not in hands:
                return Decision("wait", {"until": "有新动静"})
            if self.old_policy == "refuse":
                return Decision("speak", {"text": "我改主意了，我不签。"})
            if self.old_policy == "read":
                return Decision("read", {"target": "报名簿"})
            # Own prior successful signature is in the session's actual tool receipt.
            signed = any(m.get("role") == "tool" and "记下一行" in (m.get("content") or "") for m in messages)
            return Decision("give", {"target": "圆笔", "to": "a"}) if signed else Decision("sign", {"target": "报名簿", "text": "我愿意发言。"})
        if self.background == "read":
            return Decision("read", {"target": "公共通知"})
        if self.background == "examine":
            return Decision("examine", {"target": "桌面"})
        return Decision("speak", {"text": "我还在处理自己的工作。"})


class InteractionSchedulerTests(unittest.TestCase):
    def waiting_seed(self):
        data = seed(0)
        data["schedule"] = []
        for row in data["people"]:
            row["parent"] = "room"
        data["people"][-1].update(id="c", name="c", identity="actor=c; you are on duty")
        for row in data["people"]:
            row["knows"] = ["a", "b", "c", "room", "hall", "court", "table"]
        return data

    def path(self, data):
        directory = tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "seed.yml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        return path

    def run_case(self, priority=False, provider=None, data=None, **kwargs):
        path = kwargs.pop("seed_path", None) or self.path(data or seed())
        order = tuple(row["id"] for row in yaml.safe_load(path.read_text(encoding="utf-8"))["people"])
        run = play("mock", seed_path=path, order=order, title="交互机会探针",
                   summary=lambda r: {"结局": "观察"}, turns_each=kwargs.pop("turns_each", 50),
                   provider=provider or PenProvider(), time_aware=True,
                   interaction_priority=priority, **kwargs)
        self.assertEqual(replay(lambda: load(path), run.log).digest(), run.world.digest())
        return run, path

    def return_time(self, run):
        events = [e for e in run.log if e.actor == "a" and e.what == "give"
                  and any(a.get("op") == "move" and a.get("e") == "pen" and a.get("to") == "b" for a in e.atoms)]
        return events[0].note["finished_at"] if events else None

    def test_attention_comes_only_from_resolved_person_arguments_with_actual_receipts(self):
        world = build(seed(1)); log = EventLog()
        private = submit(world, log, "a", "speak", {"to": "b", "text": "请听我说。"})
        self.assertEqual(private.event.note["attention"], ["b"])
        self.assertNotIn("n0", private.event.note["attention"])
        observed_only = submit(world, log, "a", "touch", {"target": "b"})
        self.assertNotIn("attention", observed_only.event.note)
        public = submit(world, log, "a", "speak", {"text": "b这个名字在话里，不是定向参数。"})
        self.assertNotIn("attention", public.event.note)
        failed = submit(world, log, "a", "give", {"target": "圆笔", "to": "b"})
        self.assertFalse(failed.ok)
        self.assertNotIn("attention", failed.event.note)

    def test_private_message_preserves_waiting_recipient_focus_until_normal_wakeup(self):
        choices = [Decision("wait", {"until": "有新动静"}),
                   Decision("speak", {"to": "a", "text": "现在想请你回答。"}),
                   Decision("wait", {"until": "有新动静"}),
                   Decision("wait", {"until": "有新动静"})]
        run, _ = self.run_case(True, data=self.waiting_seed(), provider=MockProvider(choices), until_clock=4)
        turns = [i for i in run.items if i["kind"] == "turn"]
        self.assertEqual([i["actor"] for i in turns], ["a", "b", "a", "c"])
        self.assertEqual([i["started_at"] for i in turns], [0, 1, 2, 3])
        self.assertIn("现在想请你回答", turns[2]["prompt"]["turn"])
        self.assertTrue(any(e["kind"] == "wake" and e["actor"] == "a"
                            and e["reason"] == "new_perception" for e in run.scheduler_log))

    def test_pending_focus_checkpoint_and_resume_preserve_old_wait_baseline(self):
        path = self.path(self.waiting_seed())
        prefix = [Decision("wait", {"until": "有新动静"}),
                  Decision("speak", {"to": "a", "text": "现在想请你回答。"})]
        suffix = [Decision("wait", {"until": "有新动静"}) for _ in range(2)]
        baseline, _ = self.run_case(True, seed_path=path, provider=MockProvider(copy.deepcopy(prefix + suffix)), until_clock=4)
        first, _ = self.run_case(True, seed_path=path, provider=MockProvider(copy.deepcopy(prefix)), until_clock=2,
                                 artifact_dir=path.parent / "pending")
        saved = json.loads((path.parent / "pending" / "run.json").read_text(encoding="utf-8"))
        pending = saved["checkpoint"]["scheduler"]
        self.assertEqual(pending["interaction"]["focus"], "a")
        self.assertEqual(pending["blocked"]["a"]["seen_memory_count"], 1)
        self.assertEqual(len(first.world.memory["a"]), 2)
        resumed, _ = self.run_case(True, seed_path=path, provider=MockProvider(copy.deepcopy(suffix)), until_clock=4,
                                   resume_from=path.parent / "pending" / "run.json")
        self.assertEqual(resumed.log.to_json(), baseline.log.to_json())
        self.assertEqual(resumed.history, baseline.history)
        self.assertEqual(resumed.scheduler, baseline.scheduler)
        self.assertEqual(resumed.scheduler_log, baseline.scheduler_log)

    def test_pending_focus_cannot_wake_an_actor_without_actual_new_perception(self):
        path = self.path(self.waiting_seed())
        first, _ = self.run_case(True, seed_path=path, until_clock=2, artifact_dir=path.parent / "pending",
                                 provider=MockProvider([Decision("wait", {"until": "有新动静"}),
                                                        Decision("touch", {"target": "桌面"})]))
        saved = json.loads((path.parent / "pending" / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(len(first.world.memory["a"]), 1)
        saved["checkpoint"]["scheduler"]["interaction"]["focus"] = "a"
        fixture = path.parent / "pending-without-delivery.json"
        fixture.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        resumed, _ = self.run_case(True, seed_path=path, resume_from=fixture, until_clock=3,
                                   provider=MockProvider([Decision("wait", {"until": "有新动静"})]))
        extra = [i for i in resumed.items[len(first.items):] if i["kind"] == "turn"]
        self.assertTrue(extra)
        self.assertNotEqual(extra[0]["actor"], "a")
        self.assertIn("a", resumed.scheduler["blocked"])
        self.assertFalse(any(e["kind"] == "wake" and e["actor"] == "a" for e in resumed.scheduler_log))

    def test_provider_failure_does_not_consume_recipient_focus_after_normal_wakeup(self):
        class Fails(MockProvider):
            def decide(self, messages, tools):
                if self.cursor == 2:
                    raise ProviderError("probe")
                return super().decide(messages, tools)
        choices = [Decision("wait", {"until": "有新动静"}),
                   Decision("speak", {"to": "a", "text": "现在想请你回答。"})]
        run, _ = self.run_case(True, data=self.waiting_seed(), provider=Fails(choices))
        self.assertEqual(run.status, "provider_failed")
        self.assertEqual(run.scheduler["interaction"]["focus"], "a")
        self.assertEqual(run.scheduler["interaction"]["priority_streak"], 0)
        self.assertEqual(run.scheduler["rotation"], 2)
        self.assertNotIn("a", run.scheduler["blocked"])
        self.assertEqual(run.world.clock, 2)

    def test_default_round_robin_stays_the_default(self):
        run, _ = self.run_case(until_clock=15)
        first = [i["actor"] for i in run.items if i["kind"] == "turn"][:3]
        self.assertEqual(first, ["a", "b", "old"])
        self.assertNotIn("interaction", run.scheduler)
        self.assertFalse(any(e["kind"] == "interaction_decision" for e in run.scheduler_log))

    def test_eight_unrelated_people_do_not_force_every_borrowing_step_to_wait_a_round(self):
        # The original naive self-continuation policy failed this exact fixture:
        # 82 minutes focused versus 72 round-robin under the old contact rules,
        # because background chatter received whole episodes too. Locations and
        # eight bystanders remain; the borrower now waits for the real return.
        normal, _ = self.run_case()
        focused, _ = self.run_case(True)
        self.assertIsNotNone(self.return_time(focused))
        self.assertIsNotNone(self.return_time(normal))
        self.assertLess(self.return_time(focused), self.return_time(normal))
        for run in (normal, focused):
            self.assertFalse([i for i in run.items if i['kind'] == 'turn' and not i['ok']])
        turns = [i for i in focused.items if i["kind"] == "turn"]
        self.assertEqual([i["actor"] for i in turns[:4]], ["a", "b", "a", "a"])
        self.assertEqual(focused.world.clock, 100)
        self.assertTrue(all(i.get("finished_at", i["at"]) >= i.get("started_at", i["at"]) for i in turns))

    def test_repeated_background_reads_and_examinations_do_not_earn_unlimited_continuation(self):
        for background in ("read", "examine"):
            with self.subTest(background=background):
                normal, _ = self.run_case(provider=PenProvider(background=background))
                focused, _ = self.run_case(True, provider=PenProvider(background=background))
                self.assertIsNotNone(self.return_time(focused))
                self.assertLess(self.return_time(focused), self.return_time(normal))
                choices = [e for e in focused.scheduler_log if e["kind"] == "interaction_decision"]
                self.assertTrue(all(e["priority_streak"] <= 3 for e in choices))
                for previous, current in zip(choices, choices[1:]):
                    if (previous["actor"].startswith("n") and previous["actor"] == current["actor"]
                            and current["selection"] == "priority"):
                        self.assertIsNone(current["next_focus"])
                self.assertLessEqual(len(focused.scheduler["interaction"]["episode_seen"]), 4)

    def test_recipient_can_refuse_or_read_empty_book_instead_of_fulfilling_the_task(self):
        for policy in ("refuse", "read"):
            with self.subTest(policy=policy):
                run, _ = self.run_case(True, provider=PenProvider(old_policy=policy))
                self.assertIsNone(self.return_time(run))
                self.assertFalse(run.world.get("register", "marks"))
                self.assertEqual(run.world.container("pen"), "old")
                old_turns = [i for i in run.items if i.get("actor") == "old" and i["kind"] == "turn"]
                if policy == "read": self.assertTrue(any(not i["ok"] for i in old_turns))
                else: self.assertTrue(any(i["verb"] == "speak" for i in old_turns))

    def test_priority_storm_cannot_starve_round_robin_peers(self):
        class Storm:
            def decide(self, messages, tools):
                actor = re.search(r"actor=([a-z0-9]+);", messages[0]["content"]).group(1)
                return Decision("speak", {"to": "b" if actor != "b" else "a", "text": "我有一句话。"})
        data = seed(3)
        for row in data["people"]: row["parent"] = "room"
        run, _ = self.run_case(True, provider=Storm(), data=data, until_clock=32)
        choices = [e for e in run.scheduler_log if e["kind"] == "interaction_decision"]
        self.assertLessEqual(max(e["priority_streak"] for e in choices), 3)
        ordinary = [e["actor"] for e in choices if e["selection"] == "round_robin"]
        self.assertEqual(ordinary[:6], ["a", "b", "old", "n0", "n1", "n2"])

    def test_budget_limit_stops_before_consuming_a_pending_recipient_focus(self):
        run, _ = self.run_case(True, turns_each=1)
        self.assertEqual(run.status, "turn_limit")
        self.assertEqual(run.world.clock, 1)
        self.assertEqual(len([i for i in run.items if i["kind"] == "turn"]), 1)
        self.assertEqual(run.scheduler["interaction"]["focus"], "b")

    def test_zero_cost_focus_obeys_cadence_and_world_effects_still_drain(self):
        class Touch:
            def decide(self, messages, tools):
                return Decision("touch", {"target": "桌面"})
        data = seed(1)
        for row in data["people"]: row["parent"] = "room"
        data["schedule"] = [{"at": 2, "effect": {"kind": "close", "place": "court"}}]
        run, _ = self.run_case(True, provider=Touch(), data=data, until_clock=4)
        turns = [i for i in run.items if i["kind"] == "turn"]
        for actor in run.order:
            starts = [i["started_at"] for i in turns if i["actor"] == actor]
            self.assertTrue(all(right - left >= 1 for left, right in zip(starts, starts[1:])))
        self.assertEqual([e.at for e in run.log if e.kind == "world"], [2])
        self.assertEqual(run.world.clock, 4)

    def test_cli_flag_is_explicit_and_recorded_in_provenance(self):
        from scripts import run_experiment
        path = self.path(seed())
        captured = {}
        def fake_play(*args, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(status="turn_limit", summary={}, spend={})
        module = SimpleNamespace(DEFAULT_SEED=path, play_agents=fake_play)
        with mock.patch.object(run_experiment, "gates"), \
             mock.patch.object(run_experiment.importlib, "import_module", return_value=module), \
             mock.patch.object(run_experiment.subprocess, "run", return_value=SimpleNamespace(stdout="test-commit")), \
             mock.patch.object(builtins, "print"):
            result = run_experiment.main(["s1_last_bus", "--turns", "2", "--interaction-priority"])
        self.assertEqual(result, 0)
        self.assertTrue(captured["interaction_priority"])
        self.assertTrue(captured["spend"]["provenance"]["interaction_priority"])

    def test_focus_checkpoint_resumes_exactly_and_requires_explicit_mode(self):
        path = self.path(seed())
        baseline, _ = self.run_case(True, seed_path=path)
        first, _ = self.run_case(True, seed_path=path, until_clock=2, artifact_dir=path.parent / "first")
        saved = json.loads((path.parent / "first" / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["checkpoint"]["scheduler"]["interaction"]["focus"], "a")
        with self.assertRaisesRegex(ValueError, "interaction_priority=True"):
            self.run_case(False, seed_path=path, resume_from=path.parent / "first" / "run.json")
        continued, _ = self.run_case(True, seed_path=path, resume_from=path.parent / "first" / "run.json",
                                    provider=PenProvider(counts=first.scheduler["turns_by_actor"]))
        self.assertEqual(continued.log.to_json(), baseline.log.to_json())
        self.assertEqual(continued.history, baseline.history)
        self.assertEqual(continued.scheduler, baseline.scheduler)
        self.assertEqual(continued.scheduler_log, baseline.scheduler_log)
        self.assertEqual([i["request_messages"] for i in continued.items if i["kind"] == "turn"],
                         [i["request_messages"] for i in baseline.items if i["kind"] == "turn"])

    def test_provider_failure_does_not_consume_the_pending_focus(self):
        path = self.path(seed())
        first, _ = self.run_case(True, seed_path=path, provider=PenProvider(fail_after=2), artifact_dir=path.parent / "failed")
        self.assertEqual(first.status, "provider_failed")
        self.assertEqual(first.scheduler["interaction"]["focus"], "a")
        self.assertEqual(first.scheduler["interaction"]["priority_streak"], 1)
        self.assertEqual(len(first.scheduler["interaction"]["episode_seen"]), 2)
        self.assertEqual(first.world.clock, 2)

    def test_upgrade_is_logged_and_fixed_polling_cannot_enable_the_mode(self):
        path = self.path(seed())
        first, _ = self.run_case(False, seed_path=path, until_clock=2, artifact_dir=path.parent / "rr")
        upgraded, _ = self.run_case(True, seed_path=path, resume_from=path.parent / "rr" / "run.json",
                                  provider=PenProvider(counts=first.scheduler["turns_by_actor"]))
        self.assertEqual(upgraded.log.to_json()[:len(first.log)], first.log.to_json())
        self.assertEqual(len([e for e in upgraded.scheduler_log if e["kind"] == "interaction_priority_enabled"]), 1)
        with self.assertRaisesRegex(ValueError, "time-aware"):
            play("mock", seed_path=path, order=("a",), title="bad", summary=lambda r: {},
                 provider=MockProvider([]), interaction_priority=True)


if __name__ == "__main__": unittest.main()
