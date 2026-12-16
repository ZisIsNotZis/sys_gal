"""缓存命中/未命中必须留在账上；缺席不等于零。

背景：`_usage()` 从前只归一三个键，上游每次都在报的
`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` 在落盘前被丢掉，
于是「缓存命中率」在任何归档里都查不出来，也无法事后补算。
这几条断言钉住两件事：报了就留下、没报不补零。
"""
import json
import unittest
from unittest.mock import patch

import library  # noqa: F401
from engine.agent import _usage, ChatProvider, agent_turn
from engine.events import EventLog
from engine.seed import load
from stories.agent_loop import AgentRun, _charge
from stories.s2_borrow_note.scenario import DEFAULT_SEED


class Reply:
    """带任意 usage 的回包。"""

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


def tool_call(identifier="one", name="wait", arguments="{}"):
    return {"id": identifier, "type": "function",
            "function": {"name": name, "arguments": arguments}}


class CacheUsageTests(unittest.TestCase):
    def test_hit_and_miss_survive_normalisation(self):
        raw = {"prompt_tokens": 1000, "completion_tokens": 20, "total_tokens": 1020,
               "prompt_cache_hit_tokens": 768, "prompt_cache_miss_tokens": 232}
        usage = _usage(raw)
        self.assertEqual(usage["prompt_cache_hit_tokens"], 768)
        self.assertEqual(usage["prompt_cache_miss_tokens"], 232)
        self.assertEqual(usage["prompt_tokens"], 1000)

    def test_responses_style_details_are_read_too(self):
        raw = {"input_tokens": 500, "output_tokens": 10,
               "input_tokens_details": {"cached_tokens": 384}}
        usage = _usage(raw)
        self.assertEqual(usage["prompt_cache_hit_tokens"], 384)
        self.assertNotIn("prompt_cache_miss_tokens", usage)

    def test_absent_keys_are_not_fabricated_as_zero(self):
        usage = _usage({"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11})
        self.assertEqual(set(usage), {"prompt_tokens", "completion_tokens", "total_tokens"})

    def test_charge_accumulates_cache_and_skips_when_unreported(self):
        run = AgentRun(variant="t", world=None, log=None)
        _charge(run, {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105,
                      "prompt_cache_hit_tokens": 64, "prompt_cache_miss_tokens": 36})
        _charge(run, {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105,
                      "prompt_cache_hit_tokens": 32, "prompt_cache_miss_tokens": 68})
        self.assertEqual(run.spend["prompt_cache_hit_tokens"], 96)
        self.assertEqual(run.spend["prompt_cache_miss_tokens"], 104)

        plain = AgentRun(variant="t", world=None, log=None)
        _charge(plain, {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105})
        self.assertNotIn("prompt_cache_hit_tokens", plain.spend)
        self.assertNotIn("prompt_cache_miss_tokens", plain.spend)

    def test_a_real_turn_carries_the_two_counts_into_the_item(self):
        """端到端：provider 报了就出现在那一回合的 usage 里。"""
        payload = {
            "choices": [{"message": {"role": "assistant", "content": "",
                                     "tool_calls": [tool_call()]}}],
            "usage": {"prompt_tokens": 300, "completion_tokens": 6, "total_tokens": 306,
                      "prompt_cache_hit_tokens": 192, "prompt_cache_miss_tokens": 108},
        }
        world, log, history = load(DEFAULT_SEED), EventLog(), {}
        provider = ChatProvider("deepseek-flash", api_key="SECRET_KEY",
                                reasoning_effort="none", retries=1, timeout=7)
        with patch("urllib.request.urlopen", return_value=Reply(payload)) as http:
            turn = agent_turn(world, log, "jia", provider, history)
        self.assertEqual(http.call_count, 1)
        usage = turn.decision.usage
        self.assertEqual(usage["prompt_cache_hit_tokens"], 192)
        self.assertEqual(usage["prompt_cache_miss_tokens"], 108)


if __name__ == "__main__":
    unittest.main()
