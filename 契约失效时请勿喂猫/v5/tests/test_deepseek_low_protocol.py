"""The live low-mode request was rejected before the first character could act."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest import mock
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.agent import ChatProvider, DecisionParseError, ProviderError, agent_turn
from engine.events import EventLog
from engine.seed import load
from engine.prompt import tool_specs
from stories.s2_borrow_note.scenario import DEFAULT_SEED
from tests.test_protocol_feedback import Response, call


class DeepSeekLowProtocolTests(unittest.TestCase):
    def test_low_uses_auto_and_explicit_low_thinking_none_stays_required(self):
        provider = ChatProvider("deepseek-flash", api_key="dummy", reasoning_effort="low", retries=1)
        seen = []
        def respond(request, timeout=None):
            seen.append(json.loads(request.data))
            return Response({"role": "assistant", "reasoning_content": "PRIVATE_TEST_SENTINEL",
                             "content": None, "tool_calls": [call(name="wait", arguments="{}")]})
        with mock.patch("urllib.request.urlopen", respond):
            provider.decide([{"role": "user", "content": "one action"}], tool_specs())
        self.assertEqual(seen[0]["tool_choice"], "auto")
        self.assertEqual(seen[0]["thinking"], {"type": "enabled"})
        self.assertEqual(seen[0]["reasoning_effort"], "low")
        self.assertNotIn("temperature", seen[0])
        none = ChatProvider("deepseek-flash", reasoning_effort="none").request_options()
        self.assertEqual(none["tool_choice"], "required")
        self.assertEqual(none["thinking"], {"type": "disabled"})
        self.assertEqual(ChatProvider("deepseek-flash").request_options()["reasoning_effort"], "none")
        with self.assertRaises(ValueError):
            ChatProvider("deepseek-flash", reasoning_effort="high")

    def test_low_text_only_is_billed_unexecuted_feedback_without_extra_retry(self):
        provider = ChatProvider("deepseek-flash", api_key="dummy", reasoning_effort="low", retries=5)
        w, log, history = load(DEFAULT_SEED), EventLog(), {}
        before = w.digest()
        msg = {"role": "assistant", "reasoning_content": "PRIVATE_TEST_SENTINEL", "content": "先核对。"}
        with mock.patch("urllib.request.urlopen", return_value=Response(msg)) as http:
            with self.assertRaises(DecisionParseError) as caught:
                agent_turn(w, log, "jia", provider, history)
        self.assertEqual(http.call_count, 1)
        self.assertEqual(caught.exception.usage["total_tokens"], 28)
        self.assertEqual(w.digest(), before)
        self.assertEqual(len(log), 0)
        self.assertNotIn("PRIVATE_TEST_SENTINEL", caught.exception.raw)
        self.assertEqual(history["jia"][-2]["reasoning_content"], "PRIVATE_TEST_SENTINEL")
        self.assertIn("本轮全部未执行", history["jia"][-1]["content"])

    def test_legacy_none_history_can_resume_low_without_inventing_reasoning(self):
        p = ChatProvider("deepseek-flash", reasoning_effort="low")
        original = [{"role": "assistant", "content": "previous visible reply"}]
        saved = copy.deepcopy(original)
        sent = p.prepare_messages(original)
        self.assertEqual(sent[0]["reasoning_content"], "")
        self.assertEqual(original, saved)

    def test_permanent_http_error_is_preserved_without_repeated_identical_requests(self):
        provider = ChatProvider("deepseek-flash", api_key="dummy", reasoning_effort="low", retries=5)
        with mock.patch("urllib.request.urlopen", side_effect=HTTPError("url", 400, "bad", {}, None)) as http:
            with self.assertRaisesRegex(ProviderError, "HTTP 400"):
                provider.decide([{"role": "user", "content": "x"}], tool_specs())
        self.assertEqual(http.call_count, 1)


if __name__ == "__main__":
    unittest.main()
