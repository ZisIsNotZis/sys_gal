from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: F401
from engine.events import EventLog
from engine.rules import submit
from engine.seed import load
from engine.surface import render_block, block
from stories.s7_campus_12d.scenario import DEFAULT_SEED, heard_speech, summary, Run


class CampusIntegrationTests(unittest.TestCase):
    def test_zero_action_summary_does_not_invent_a_promise_or_conversation(self):
        outcome = summary(Run("agent-probe", load(DEFAULT_SEED), EventLog()))
        self.assertEqual(outcome["陈默向林瑶实际说过"], [])
        self.assertNotIn("已经发生", outcome["结局"])
        self.assertNotIn("承诺与询问", outcome["结局"])

    def test_actual_seed_consultation_is_private_limited_and_does_not_solve_signature(self):
        w, log = load(DEFAULT_SEED), EventLog()
        for actor in ("lin_yao", "tang_xiaolan", "teacher_fang", "wang_licheng"):
            self.assertNotIn("窄口径记录顾问", render_block(block(w, actor)))
        before = w.digest()
        self.assertFalse(submit(w, log, "chen_mo", "consult",
                               {"target": "台账", "question": "谁签的字？"}).ok)
        self.assertEqual(before, w.digest())
        receipt = submit(w, log, "chen_mo", "consult",
                         {"target": "台账", "question": "纸质台账的借出时间是什么？"})
        self.assertTrue(receipt.ok, receipt.reason)
        self.assertIn("22:05", " ".join(receipt.texts))
        self.assertEqual(w.get("private_ledger_adviser", "consult_quota"), 0)
        self.assertFalse(submit(w, log, "chen_mo", "consult",
                                {"target": "台账", "question": "缺件说明的收件期限是什么？"}).ok)

    def test_private_conversation_activity_is_not_summary_of_heard_words(self):
        w, log = load(DEFAULT_SEED), EventLog()
        for actor in ("lin_yao", "teacher_fang"):
            w.parent[actor] = "campus_archive"
        self.assertTrue(submit(w, log, "chen_mo", "speak",
                               {"to": "teacher_fang", "text": "我想先核对材料。"}).ok)
        self.assertEqual(heard_speech(log, "chen_mo", "lin_yao"), [])
        self.assertTrue(submit(w, log, "chen_mo", "speak", {"text": "我可以把原件给你看。"}).ok)
        self.assertEqual(len(heard_speech(log, "chen_mo", "lin_yao")), 1)


if __name__ == "__main__":
    unittest.main()
