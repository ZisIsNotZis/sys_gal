"""协议拒绝必须让提交者知道全部未执行，且不污染世界或下一次API事务。"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import library  # noqa: F401
from engine.agent import ChatProvider, Decision, DecisionParseError, MockProvider, agent_turn
from engine.events import EventLog
from engine.seed import load
from stories.s2_borrow_note.scenario import DEFAULT_SEED


class Response:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps({"choices": [{"message": self.message}],
                           "usage": {"prompt_tokens": 20, "completion_tokens": 8}}).encode()


def call(identifier="one", name="unlock", arguments=None):
    return {"id": identifier, "type": "function", "function": {
        "name": name, "arguments": arguments if arguments is not None
        else json.dumps({"target": "抽屉"}, ensure_ascii=False)}}


class ProtocolFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.world = load(DEFAULT_SEED)
        self.log = EventLog()
        self.history = {}
        self.provider = ChatProvider("deepseek-flash", api_key="dummy", retries=5)

    def fail_turn(self, message):
        with mock.patch("urllib.request.urlopen", return_value=Response(message)) as http:
            with self.assertRaises(DecisionParseError) as caught:
                agent_turn(self.world, self.log, "jia", self.provider, self.history)
        self.assertEqual(http.call_count, 1, "schema errors must not spend a retry budget")
        return caught.exception

    def test_parallel_calls_are_all_refused_and_next_request_explains_that(self):
        message = {"role": "assistant", "content": None,
                   "tool_calls": [call(), call("two", "open")]}
        before = self.world.digest()
        error = self.fail_turn(message)
        self.assertEqual(self.world.digest(), before)
        self.assertEqual(len(self.log), 0)
        self.assertEqual(error.usage["total_tokens"], 28)
        self.assertEqual(json.loads(error.raw), message["tool_calls"])
        self.assertEqual(error.context["response_message"], message)
        original_request = copy.deepcopy(error.context["request_messages"])
        self.assertEqual(len(original_request), 2)
        self.assertNotIn("本轮全部未执行", json.dumps(original_request, ensure_ascii=False))

        turn = agent_turn(self.world, self.log, "jia", MockProvider([Decision("wait", {})]), self.history)
        sent = turn.context["request_messages"]
        self.assertIn("本轮全部未执行", sent[-2]["content"])
        self.assertIn("一次只提交一个工具调用", sent[-2]["content"])
        self.assertIn("未执行的工具调用响应", sent[-3]["content"])
        self.assertIn(error.raw, sent[-3]["content"])
        self.assertEqual(error.context["request_messages"], original_request)
        self.assertTrue(self.world.get("drawer", "locked"), "first call must never be selected and executed")

    def test_feedback_is_private_session_data_not_world_memory(self):
        before_memory = copy.deepcopy(self.world.memory)
        self.history["yi"] = [{"role": "user", "content": "a private prior turn"}]
        before_other_session = copy.deepcopy(self.history["yi"])
        self.fail_turn({"tool_calls": [call(), call("two")]})
        self.assertEqual(self.world.memory, before_memory)
        self.assertEqual(self.history["yi"], before_other_session)
        self.assertNotIn("本轮全部未执行", json.dumps(self.history["yi"], ensure_ascii=False))

    def test_every_malformed_response_gets_a_readable_no_action_receipt(self):
        cases = [
            {"tool_calls": "invalid-array"},
            {"tool_calls": [{"function": {"name": "wait", "arguments": "{}"}}]},
            {"tool_calls": [call(name="unknown")]},
            {"tool_calls": [call(arguments="{")]},
            {"tool_calls": [call(arguments="[]")]},
            {"tool_calls": [call(arguments='{"target":42}')]},
        ]
        for message in cases:
            with self.subTest(message=message):
                before = self.world.digest()
                error = self.fail_turn(message)
                self.assertEqual(self.world.digest(), before)
                self.assertTrue(error.context["protocol_feedback"])
                rows = self.history["jia"][-3:]
                self.assertEqual([m["role"] for m in rows], ["user", "assistant", "user"])
                self.assertTrue(all("tool_calls" not in m for m in rows))
                self.assertTrue(all("tool_call_id" not in m for m in rows))
                self.assertIn("没有任何动作发生", rows[-1]["content"])

    def test_mixed_success_and_failure_keep_three_whole_transactions(self):
        for i in range(10):
            if i % 2:
                self.fail_turn({"tool_calls": [call(), call("two")]})
            else:
                agent_turn(self.world, self.log, "jia", MockProvider([]), self.history)
            rows = self.history["jia"]
            self.assertEqual(len(rows), min(3 * (i + 1), 9))
            for offset in range(0, len(rows), 3):
                group = rows[offset:offset + 3]
                self.assertEqual(group[0]["role"], "user")
                self.assertEqual(group[1]["role"], "assistant")
                if group[2]["role"] == "tool":
                    self.assertEqual(group[1]["tool_calls"][0]["id"], group[2]["tool_call_id"])
                else:
                    self.assertEqual(group[2]["role"], "user")
                    self.assertNotIn("tool_calls", group[1])
                    self.assertIn("本轮全部未执行", group[2]["content"])

    def test_custom_provider_parse_failure_also_receives_feedback(self):
        class BadProvider:
            def decide(self, messages, tools):
                error = DecisionParseError("not-json")
                error.usage = {"total_tokens": 3}
                raise error
        with self.assertRaises(DecisionParseError) as caught:
            agent_turn(self.world, self.log, "jia", BadProvider(), self.history)
        self.assertEqual(caught.exception.raw, "not-json")
        self.assertEqual(caught.exception.usage, {"total_tokens": 3})
        self.assertIn("本轮全部未执行", self.history["jia"][-1]["content"])


if __name__ == "__main__":
    unittest.main()
