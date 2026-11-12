"""A too-small resumed budget must fail before expensive gates or migration."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_experiment


class ResumeBudgetPreflightTests(unittest.TestCase):
    def checkpoint(self, data):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name)/'run.json'
        path.write_text(json.dumps({'checkpoint': data}), encoding='utf-8')
        return path

    def test_focused_actor_count_can_exhaust_before_total_cursor_limit(self):
        path = self.checkpoint({'cursor': 461, 'order': ['a', 'b'],
                                'scheduler': {'turns_by_actor': {'a': 350, 'b': 111}}})
        self.assertEqual(run_experiment.minimum_resume_turns(path), 351)
        before = path.read_bytes()
        error = io.StringIO()
        with patch.object(run_experiment, 'gates') as gates:
            with contextlib.redirect_stderr(error), self.assertRaises(SystemExit):
                run_experiment.main(['s7_campus_12d', '--turns', '240', '--resume', str(path)])
            gates.assert_not_called()
        self.assertIn('至少需要 351', error.getvalue())
        self.assertIn('未运行门禁、调用模型或接入资源', error.getvalue())
        self.assertEqual(path.read_bytes(), before)

    def test_total_cursor_and_legacy_checkpoint_are_also_covered(self):
        path = self.checkpoint({'cursor': 800, 'order': ['a', 'b']})
        self.assertEqual(run_experiment.minimum_resume_turns(path), 401)
        path = self.checkpoint({'cursor': 1, 'order': ['a', 'b'],
                                'scheduler': {'turns_by_actor': {'a': 1, 'b': 0}}})
        self.assertEqual(run_experiment.minimum_resume_turns(path), 2)

    def test_invalid_budget_fields_cannot_guess_a_permissive_limit(self):
        for data in ({'cursor': 1, 'order': []}, {'cursor': True, 'order': ['a']},
                     {'cursor': 1, 'order': ['a'], 'scheduler': None},
                     {'cursor': 1, 'order': ['a'], 'scheduler': {'turns_by_actor': {'a': True}}}):
            with self.assertRaises(ValueError):
                run_experiment.minimum_resume_turns(self.checkpoint(data))


if __name__ == '__main__':
    unittest.main()
