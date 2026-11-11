"""Story-directory declarations must not masquerade as executed evidence."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import v5_lint


class ActualUsageTests(unittest.TestCase):
    def test_declared_or_refused_verb_is_not_a_successful_world_action(self):
        rows = [{"kind": "refused", "what": "consult"},
                {"kind": "world", "what": "open"},
                {"kind": "intent", "what": "read"},
                {"kind": "intent", "what": "unregistered_verb"}]
        self.assertEqual(v5_lint.successful_verbs(json.dumps(rows).encode()), {"read"})

    def test_both_legacy_json_array_and_linewise_events_count_same_evidence(self):
        rows = [{"kind": "intent", "what": "read"}, {"kind": "intent", "what": "speak"}]
        whole = json.dumps(rows).encode()
        lines = "\n".join(json.dumps(row) for row in rows).encode()
        self.assertEqual(v5_lint.successful_verbs(whole), v5_lint.successful_verbs(lines))


if __name__ == "__main__":
    unittest.main()
