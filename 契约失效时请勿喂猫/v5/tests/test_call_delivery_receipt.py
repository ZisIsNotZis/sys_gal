"""A valid dial is distinct from delivery to an actual listener."""
import unittest
from test_phone_affordances import seed
from engine.agent import Decision, MockProvider, agent_turn
from engine.events import EventLog, replay
from engine.seed import build


class CallDeliveryReceiptTests(unittest.TestCase):
    def run_call(self, initial, actor, text):
        world, log = build(initial), EventLog()
        turn = agent_turn(world, log, actor,
                          MockProvider([Decision("call", {"text": text})]), {})
        self.assertTrue(turn.receipt.ok, turn.receipt.reason)
        self.assertEqual(replay(lambda: build(initial), log).digest(), world.digest())
        return world, turn.receipt

    def test_empty_local_endpoint_is_an_honest_successful_dial_without_delivery(self):
        initial = seed()
        initial["people"][0]["parent"] = "hall"
        initial["people"][1]["parent"] = "hall"
        world, receipt = self.run_call(initial, "receiver", "值班人，请接电话。")
        self.assertIn("对端无人接收", receipt.texts[0])
        self.assertIn("不能保证有人听见", world.memory["receiver"][-1][1])
        for person in ("caller", "local", "far"):
            self.assertEqual(world.memory[person], [])

    def test_actual_listeners_receive_but_caller_learns_no_identity_or_location(self):
        world, receipt = self.run_call(seed(), "receiver", "这里有一句话。")
        own = receipt.texts[0]
        self.assertIn("已送达通话另一端", own)
        self.assertIn("不表示对方回应", own)
        for hidden in ("值班人", "旁人", "值班室"):
            self.assertNotIn(hidden, own)
        for listener in ("caller", "local"):
            self.assertIn("这里有一句话", world.memory[listener][-1][1])
        self.assertEqual(world.memory["far"], [])

    def test_addressing_someone_in_text_does_not_route_to_them(self):
        world, receipt = self.run_call(seed(), "caller", "门外人，你听见吗？")
        self.assertIn("已送达通话另一端", receipt.texts[0])
        self.assertIn("门外人，你听见吗", world.memory["receiver"][-1][1])
        self.assertNotIn("门外人，你听见吗", str(world.memory["far"]))
        self.assertNotIn("门外人，你听见吗", str(world.memory["local"]))


if __name__ == "__main__":
    unittest.main()
