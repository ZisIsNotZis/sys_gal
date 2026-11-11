"""模型看到的call接口必须能用；设备选择不能绕过可达与私密边界。"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import library  # noqa: F401
from engine.agent import ChatProvider, Decision, MockProvider, agent_turn
from engine.events import EventLog, replay
from engine.prompt import tool_specs
from engine.rules import submit
from engine.seed import build
from library.concepts import _phone_end


def seed():
    return {"story": "phone-affordance-probe", "date": "2026-06-01", "start_clock": 600,
            "places": [{"id": "room", "name": "值班室"},
                       {"id": "hall", "name": "门外", "parent": "room"},
                       {"id": "elsewhere", "name": "远处"}],
            "people": [{"id": "caller", "name": "值班人", "parent": "room", "knows": ["phone", "receiver", "bag", "room", "hall"]},
                       {"id": "local", "name": "旁人", "parent": "room"},
                       {"id": "receiver", "name": "接听人", "parent": "elsewhere", "knows": ["caller"]},
                       {"id": "far", "name": "门外人", "parent": "hall"}],
            "objects": [{"id": "phone", "name": "值班电话", "parent": "room", "state": {"line_to": "receiver"}},
                        {"id": "bag", "name": "封口包", "parent": "room", "state": {"closed": True}}]}


class Response:
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self):
        return json.dumps({"choices": [{"message": {"role": "assistant", "content": None,
            "tool_calls": [{"id": "call-1", "type": "function", "function": {"name": "call",
                            "arguments": json.dumps({"text": "我想问你今晚回来吗？"})}}]}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()


class PhoneAffordanceTests(unittest.TestCase):
    def setUp(self):
        self.initial = seed()
        self.world = build(self.initial)
        self.log = EventLog()

    def call(self, actor="caller", **args):
        return submit(self.world, self.log, actor, "call", {"text": "只有那头该听见这句。", **args})

    def test_actual_schema_allows_text_only_and_optional_explicit_target(self):
        tool = next(t["function"] for t in tool_specs() if t["function"]["name"] == "call")
        self.assertEqual(tool["parameters"]["required"], ["text"])
        self.assertIn("target", tool["parameters"]["properties"])

    def test_mock_agent_turn_text_only_uses_the_unique_reachable_phone(self):
        turn = agent_turn(self.world, self.log, "caller", MockProvider([Decision("call", {"text": "我想问你今晚回来吗？"})]), {})
        self.assertTrue(turn.receipt.ok, turn.receipt.reason)
        self.assertIn("今晚回来", self.world.memory["receiver"][-1][1])
        self.assertEqual(replay(lambda: build(self.initial), self.log).digest(), self.world.digest())

    def test_chat_provider_schema_and_text_only_response_reach_world_end_to_end(self):
        captured = []
        def respond(request, timeout=None):
            captured.append(json.loads(request.data))
            return Response()
        with mock.patch("urllib.request.urlopen", respond):
            turn = agent_turn(self.world, self.log, "caller", ChatProvider("deepseek-flash", api_key="dummy", retries=1), {})
        self.assertTrue(turn.receipt.ok, turn.receipt.reason)
        self.assertEqual(turn.decision.usage["total_tokens"], 15)
        schema = next(t["function"]["parameters"] for t in captured[0]["tools"] if t["function"]["name"] == "call")
        self.assertEqual(schema["required"], ["text"])
        self.assertIn("target", schema["properties"])

    def test_multiple_reachable_phones_require_selection_then_explicit_target_works(self):
        self.world.add(type(self.world.entities["phone"])(id="second", kind="object", name="备用电话"),
                       parent="room", state={"line_to": "receiver"})
        before = self.world.digest()
        receipt = self.call()
        self.assertFalse(receipt.ok)
        self.assertIn("多部", receipt.reason)
        self.assertIn("target", receipt.reason)
        self.assertEqual(before, self.world.digest())
        self.assertIn("备用电话", " ".join(receipt.hints))
        self.assertTrue(self.call(target="备用电话").ok)

    def test_nonreachable_phones_cannot_be_selected_by_guessed_name_id_or_omission(self):
        for modification in ("private", "sealed", "unseen", "visible-but-other-place"):
            with self.subTest(modification=modification):
                self.world = build(self.initial)
                if modification == "private": self.world.set_state("phone", "private_to", "local")
                elif modification == "sealed": self.world.parent["phone"] = "bag"
                elif modification == "unseen": self.world.parent["phone"] = "elsewhere"
                else: self.world.parent["phone"] = "hall"
                before = self.world.digest()
                for args in ({}, {"target": "phone"}, {"target": "值班电话"}):
                    receipt = self.call(**args)
                    self.assertFalse(receipt.ok)
                    self.assertEqual(before, self.world.digest())
                    self.assertNotIn("值班电话", " ".join(receipt.hints))
                    self.assertNotIn("坏", receipt.reason)

    def test_a_hidden_second_phone_does_not_create_false_ambiguity_or_leak_its_name(self):
        self.world.add(type(self.world.entities["phone"])(id="hidden", kind="object", name="秘密电话"),
                       parent="bag", state={"line_to": "receiver"})
        self.assertEqual(_phone_end(self.world, "caller"), "phone")
        self.assertTrue(self.call().ok)
        self.assertFalse(self.call(target="秘密电话").ok)

    def test_same_named_devices_cannot_be_silently_selected_by_order(self):
        self.world.add(type(self.world.entities["phone"])(id="second", kind="object", name="值班电话"),
                       parent="room", state={"line_to": "receiver"})
        before = self.world.digest()
        self.assertFalse(self.call(target="值班电话").ok)
        self.assertEqual(before, self.world.digest())
        self.assertTrue(self.call(target="second").ok)

    def test_negative_control_without_endpoint_selection_reproduces_the_compliant_dead_end(self):
        before = self.world.digest()
        with mock.patch("library.concepts._phone_end", return_value=None):
            turn = agent_turn(self.world, self.log, "caller",
                              MockProvider([Decision("call", {"text": "我想问你今晚回来吗？"})]), {})
        self.assertFalse(turn.receipt.ok)
        self.assertEqual(before, self.world.digest())
        self.assertEqual(self.world.memory["receiver"], [])

    def test_declared_remote_endpoint_can_reply_without_local_visibility(self):
        self.assertTrue(self.call().ok)
        outside_before = copy.deepcopy(self.world.memory["far"])
        receipt = self.call(actor="receiver")
        self.assertTrue(receipt.ok, receipt.reason)
        self.assertIn("听筒", receipt.texts[0])
        self.assertIn("传出声音", self.world.memory["caller"][-1][1])
        self.assertEqual(self.world.memory["far"], outside_before)

    def test_local_onlooker_gets_only_activity_not_the_outgoing_private_words(self):
        self.assertTrue(self.call().ok)
        self.assertNotIn("只有那头", " ".join(t for _, t in self.world.memory["local"]))
        self.assertIn("听不清", self.world.memory["local"][-1][1])
        self.assertNotIn("只有那头", " ".join(t for _, t in self.world.memory["far"]))

    def test_private_device_does_not_broadcast_remote_reply_to_unauthorized_observers(self):
        self.world.set_state("phone", "private_to", "caller")
        self.assertTrue(self.call().ok)
        before = copy.deepcopy(self.world.memory["local"])
        # Private access also prevents using the hidden source as a virtual-end loophole.
        self.assertFalse(self.call(actor="receiver").ok)
        self.assertEqual(before, self.world.memory["local"])

    def test_invalid_remote_object_never_receives_phantom_person_memory(self):
        self.world.set_state("phone", "line_to", "bag")
        before = self.world.digest()
        self.assertFalse(self.call().ok)
        self.assertEqual(before, self.world.digest())
        self.assertNotIn("bag", self.world.memory)


if __name__ == "__main__": unittest.main()
