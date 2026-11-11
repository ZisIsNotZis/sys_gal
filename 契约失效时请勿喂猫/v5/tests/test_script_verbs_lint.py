"""The script gate inspects executable action data, not get() defaults."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from v5_lint import script_verbs


class ScriptVerbLintTests(unittest.TestCase):
    def test_metadata_defaults_do_not_masquerade_as_actions(self):
        source = '''
def summary(run):
    x = run.get("metadata", {})
    return x.get("provenance", {}).get("state", {})
SCRIPTS = {"a": [("actor", "read", {})]}
'''
        self.assertEqual(script_verbs(source), {'read'})

    def test_unknown_literal_verb_is_detected_in_real_triples_and_helpers(self):
        source = '''
def opening(actor):
    return [(actor, "unregistered_action", {})]
COMMON = opening("a")
SCRIPTS = {"a": COMMON + [("a", "read", {})]}
'''
        self.assertEqual(script_verbs(source), {'read', 'unregistered_action'})

    def test_pair_actions_are_checked_but_unused_examples_are_not_executed(self):
        source = '''
UNUSED = [("a", "unused_example", {})]
def opening():
    return [("unknown_pair", {})]
SCRIPTS = {"a": opening()}
'''
        self.assertEqual(script_verbs(source), {'unknown_pair'})

    def test_missing_script_root_fails_instead_of_silently_passing(self):
        with self.assertRaises(ValueError):
            script_verbs('def summary(run): return run.get("state", {})')


if __name__ == '__main__':
    unittest.main()
