"""Counterexamples for evidence that previously claimed more than it saved."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.agent import Decision, MockProvider, ProviderError
from engine.seed import build
from stories.common import context_view
from stories.s2_borrow_note.agent_run import play_agents


class EvidenceTests(unittest.TestCase):
    def test_resume_summary_retains_speech_from_before_failure(self):
        class StopsAfterSpeech:
            calls = 0

            def decide(self, messages, tools):
                self.calls += 1
                if self.calls > 1:
                    raise ProviderError("offline fixture")
                return Decision("speak", {"text": "先把事情核对清楚。"})

        baseline = play_agents("mock", turns_each=2, order=("jia",), provider=MockProvider([
            Decision("speak", {"text": "先把事情核对清楚。"}), Decision("wait", {})]))
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "old"
            failed = play_agents("mock", turns_each=2, order=("jia",),
                                 provider=StopsAfterSpeech(), artifact_dir=old)
            self.assertEqual(failed.status, "provider_failed")
            resumed = play_agents("mock", turns_each=2, order=("jia",),
                                  provider=MockProvider([Decision("wait", {})]),
                                  resume_from=old / "run.json", artifact_dir=Path(tmp) / "new")
        self.assertEqual(resumed.world.digest(), baseline.world.digest())
        self.assertEqual(resumed.summary, baseline.summary)
        self.assertEqual(resumed.summary["有人当场说话"], 1)

    def test_audit_uses_before_action_request_even_for_legacy_after_snapshot(self):
        run = play_agents("mock", turns_each=1, order=("jia",), provider=MockProvider([
            Decision("unlock", {"target": "抽屉"})]))
        item = run.items[0]
        before = copy.deepcopy(item["prompt"]["block"])
        item["context"] = copy.deepcopy(before)
        item["context"]["glance"]["time"] = "AFTER_ONLY"
        item["context"]["recent"].append("AFTER_ONLY")
        view = context_view(run)
        self.assertNotIn("AFTER_ONLY", view)
        self.assertIn(before["glance"]["time"], view)

    def test_saved_request_history_is_not_replaced_by_current_surface(self):
        run = play_agents("mock", turns_each=1, order=("jia",), provider=MockProvider([
            Decision("wait", {})]))
        run.items[0]["request_messages"] = [{"role": "tool", "content": "HISTORY_ONLY"}]
        run.items[0]["request_tools"] = [{"type": "function", "function": {"name": "wait"}}]
        view = context_view(run)
        self.assertIn("HISTORY_ONLY", view)
        self.assertIn('"tools"', view)

    def test_audit_does_not_publish_private_reasoning_from_low_mode(self):
        run = play_agents("mock", turns_each=1, order=("jia",), provider=MockProvider([
            Decision("wait", {})]))
        run.items[0]["request_messages"] = [{"role": "assistant", "content": "可见话语",
                                           "reasoning_content": "PRIVATE_REASONING_SENTINEL"}]
        view = context_view(run)
        self.assertIn("可见话语", view)
        self.assertNotIn("PRIVATE_REASONING_SENTINEL", view)
        self.assertEqual(run.items[0]["request_messages"][0]["reasoning_content"],
                         "PRIVATE_REASONING_SENTINEL")


class StrictScheduleTests(unittest.TestCase):
    def test_no_unknown_field_is_silently_ignored(self):
        base = {"places": [{"id": "p", "name": "甲地"}],
                "schedule": [{"at": 10, "effect": {"kind": "open", "place": "p"}}]}
        for key, value in (("actor", "a"), ("say", "预定台词"), ("do", "speak")):
            bad = copy.deepcopy(base)
            bad["schedule"][0]["effect"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                build(bad)
        bad = copy.deepcopy(base)
        bad["author_intention"] = "替角色决定"
        with self.assertRaises(ValueError):
            build(bad)
        self.assertEqual(build(base).next_due(), 10)

    def test_duplicate_ids_and_noninteger_schedule_are_rejected(self):
        with self.assertRaises(ValueError):
            build({"places": [{"id": "p", "name": "甲地"}, {"id": "p", "name": "乙地"}]})
        with self.assertRaises(ValueError):
            build({"schedule": [{"at": True, "effect": {"kind": "open"}}]})


if __name__ == "__main__":
    unittest.main()
