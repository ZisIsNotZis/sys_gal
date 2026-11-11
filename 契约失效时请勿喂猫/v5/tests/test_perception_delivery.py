"""本人新感知在下一次真实模型请求至少出现一次，不让噪声在曝光前挤掉它。"""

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
from engine.agent import Decision, DecisionParseError, MockProvider, ProviderError, agent_turn
from engine.events import EventLog, replay
from engine.prompt import system_prompt
from engine.seed import build, load
from engine.surface import render_block
from stories.agent_loop import play

ORDER = ("a", "b", *(f"n{i}" for i in range(10)))
ANSWER = "名字是立成写的，我在场同意；旁注是谁写的我没看见。"


def seed():
    return {"story": "delivery-probe", "date": "2026-06-01", "start_clock": 0,
            "places": [{"id": "room", "name": "屋内"}],
            "people": [{"id": actor, "name": actor, "parent": "room",
                        "identity": "开局你不知道谁执笔。", "knows": list(ORDER) + ["room", "table"]}
                       for actor in ORDER],
            "objects": [{"id": "table", "name": "桌子", "parent": "room"}]}


def decisions():
    return [Decision("touch", {"target": "桌子"}),
            Decision("speak", {"to": "a", "text": ANSWER}),
            *[Decision("speak", {"text": f"无关的环境话语{i}。"}) for i in range(10)],
            Decision("wait", {})]


class PerceptionDeliveryTests(unittest.TestCase):
    def run_case(self, *, provider=None, until_clock=None, turns_each=2):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "seed.yml"
        path.write_text(yaml.safe_dump(seed(), allow_unicode=True), encoding="utf-8")
        run = play("mock", seed_path=path, order=ORDER, title="投递探针",
                   summary=lambda r: {"结局": "观察"}, provider=provider or MockProvider(decisions()),
                   time_aware=True, turns_each=turns_each, until_clock=until_clock,
                   artifact_dir=path.parent / "trace")
        self.assertEqual(replay(lambda: load(path), run.log).digest(), run.world.digest())
        return run, path

    def test_private_answer_survives_ten_real_noisy_actions_until_next_request(self):
        run, _ = self.run_case()
        own = [i for i in run.items if i.get("actor") == "a"]
        self.assertEqual(len(own), 2)
        latest = own[-1]
        self.assertIn(ANSWER, latest["prompt"]["turn"])
        self.assertGreater(len(latest["context"]["recent"]), 6)
        self.assertEqual(latest["context"], latest["prompt"]["block"])
        self.assertEqual(render_block(latest["context"]), latest["prompt"]["turn"])
        self.assertEqual(latest["request_messages"][-1]["content"], latest["prompt"]["turn"])
        # Mark only pre-request deliveries; its own new wait receipt is still unread.
        self.assertEqual(run.perception_cursors["a"], len(run.world.memory["a"]) - 1)

    def test_person_who_did_not_hear_the_private_answer_does_not_get_it(self):
        run, _ = self.run_case()
        for item in run.items:
            if item.get("actor") == "n0":
                self.assertNotIn(ANSWER, item["prompt"]["turn"])
        self.assertFalse(any(ANSWER in text for _at, text in run.world.memory["n0"]))

    def test_provider_failure_does_not_advance_the_exposure_cursor(self):
        class Fails(MockProvider):
            def decide(self, messages, tools):
                if self.cursor == 12:
                    raise ProviderError("probe")
                return super().decide(messages, tools)
        run, path = self.run_case(provider=Fails(decisions()))
        self.assertEqual(run.status, "provider_failed")
        self.assertEqual(run.perception_cursors["a"], 0)
        self.assertIn(ANSWER, run.items[-1]["prompt"]["turn"])
        saved = json.loads((path.parent / "trace" / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["checkpoint"]["perception_cursors"]["a"], 0)
        before = copy.deepcopy(run.log.to_json())
        resumed = play("mock", seed_path=path, order=ORDER, title="继续投递", turns_each=2,
                       summary=lambda r: {"结局": "观察"}, provider=MockProvider([Decision("wait", {})]),
                       resume_from=path.parent / "trace" / "run.json", time_aware=True,
                       artifact_dir=path.parent / "resumed")
        self.assertIn(ANSWER, resumed.items[-1]["prompt"]["turn"])
        self.assertEqual(resumed.log.to_json()[:len(before)], before)
        self.assertGreater(resumed.perception_cursors["a"], 0)

    def test_parse_rejection_has_a_response_so_advances_only_requested_prefix(self):
        class Invalid(MockProvider):
            def decide(self, messages, tools):
                if self.cursor == 12:
                    raise DecisionParseError("invalid response")
                return super().decide(messages, tools)
        run, _ = self.run_case(provider=Invalid(decisions()))
        self.assertFalse(run.items[-1]["ok"])
        self.assertIn(ANSWER, run.items[-1]["prompt"]["turn"])
        self.assertEqual(run.perception_cursors["a"], len(run.world.memory["a"]))
        self.assertIn("protocol_feedback", run.items[-1]["prompt"])

    def test_checkpoint_resume_matches_uninterrupted_requests_world_and_cursor(self):
        baseline, _ = self.run_case()
        first, path = self.run_case(until_clock=11)
        self.assertEqual(first.status, "observation_boundary")
        saved = json.loads((path.parent / "trace" / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["checkpoint"]["perception_cursors"], first.perception_cursors)
        prefix = copy.deepcopy(first.log.to_json())
        resumed = play("mock", seed_path=path, order=ORDER, title="继续投递", turns_each=2,
                       summary=lambda r: {"结局": "观察"}, provider=MockProvider([Decision("wait", {})]),
                       resume_from=path.parent / "trace" / "run.json", time_aware=True,
                       artifact_dir=path.parent / "resumed")
        self.assertEqual(resumed.log.to_json()[:len(prefix)], prefix)
        self.assertEqual(resumed.log.to_json(), baseline.log.to_json())
        self.assertEqual(resumed.world.digest(), baseline.world.digest())
        self.assertEqual(resumed.perception_cursors, baseline.perception_cursors)
        self.assertEqual(resumed.history, baseline.history)
        self.assertEqual(resumed.items[-1]["request_messages"], baseline.items[-1]["request_messages"])
        self.assertEqual(replay(lambda: load(path), resumed.log).digest(), resumed.world.digest())

    def test_legacy_checkpoint_backfills_private_originals_without_rewriting_history(self):
        first, path = self.run_case(until_clock=11)
        saved = json.loads((path.parent / "trace" / "run.json").read_text(encoding="utf-8"))
        saved["checkpoint"].pop("perception_cursors")
        legacy = path.parent / "legacy-fixture.json"
        legacy.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        prefix = copy.deepcopy(saved["items"])
        resumed = play("mock", seed_path=path, order=ORDER, title="旧检查点", turns_each=2,
                       summary=lambda r: {"结局": "观察"}, provider=MockProvider([Decision("wait", {})]),
                       resume_from=legacy, time_aware=True, artifact_dir=path.parent / "resumed")
        self.assertEqual(resumed.items[:len(prefix)], prefix)
        self.assertIn(ANSWER, resumed.items[-1]["prompt"]["turn"])
        self.assertIn("2026-06-01 00:00", resumed.items[-1]["prompt"]["turn"])
        changes = [e for e in resumed.scheduler_log if e["kind"] == "legacy_perception_backfill"]
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["from_memory_index"], 0)
        self.assertEqual(set(changes[0]["actors"]), set(ORDER))

    def test_direct_agent_turn_still_defaults_to_six_and_custom_window_is_exact(self):
        for window in (None, 11):
            world = build(seed())
            world.memory["a"] = [[i, f"旧感知{i}"] for i in range(11)]
            kwargs = {} if window is None else {"n_recent": window}
            turn = agent_turn(world, EventLog(), "a", MockProvider([Decision("wait", {})]), {}, **kwargs)
            self.assertEqual(len(turn.context["block"]["recent"]), 6 if window is None else 11)
            self.assertEqual(turn.context["turn"], render_block(turn.context["block"]))

    def test_initial_identity_is_not_rendered_as_updated_current_state(self):
        world = build(seed())
        turn = agent_turn(world, EventLog(), "a", MockProvider([Decision("wait", {})]), {})
        self.assertIn("【开局经历与当时处境】", system_prompt(world, "a"))
        self.assertIn("开局你不知道谁执笔。", turn.context["turn"])
        self.assertIn("【开局经历与当时处境】", turn.context["turn"])
        self.assertNotIn("【你】", turn.context["turn"])


if __name__ == "__main__":
    unittest.main()
