"""Compact checkpoints retain the complete payload and directory safeguards."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from engine.agent import MockProvider
from engine.checkpoint import restore, snapshot
from stories.agent_loop import play, write_artifacts
from stories.s2_borrow_note.scenario import DEFAULT_SEED, summary


class ArtifactSerializationTests(unittest.TestCase):
    def run_story(self, **kw):
        return play('mock', seed_path=DEFAULT_SEED, order=('jia',),
                    summary=summary, title='serialization', turns_each=1,
                    provider=MockProvider([]), **kw)

    def test_full_payload_matches_legacy_pretty_and_refresh_is_byte_stable(self):
        run = self.run_story()
        # Private protocol fields remain complete in checkpoints, never printed.
        run.history['jia'][1]['reasoning_content'] = 'private-protocol-sentinel'
        run.messages.append({'opaque': {'reasoning_content': 'private-session-sentinel'}})
        original_dumps = json.dumps
        def legacy_dumps(value, **kw):
            if 'separators' in kw:
                kw.pop('separators')
                kw['indent'] = 1
            return original_dumps(value, **kw)
        with tempfile.TemporaryDirectory() as td:
            old, new = Path(td)/'old', Path(td)/'new'
            with patch('stories.agent_loop.json.dumps', side_effect=legacy_dumps):
                write_artifacts(run, old, 'serialization')
            write_artifacts(run, new, 'serialization')
            expected = json.loads((old/'run.json').read_text(encoding='utf-8'))
            actual = json.loads((new/'run.json').read_text(encoding='utf-8'))
            self.assertEqual(actual, expected)
            self.assertLess((new/'run.json').stat().st_size, (old/'run.json').stat().st_size)
            for name in ('transcript.md', 'context.md', 'events.jsonl'):
                self.assertEqual((old/name).read_bytes(), (new/name).read_bytes())
            before = {p.name: p.read_bytes() for p in new.iterdir()}
            write_artifacts(run, new, 'serialization', refresh=True)
            self.assertEqual(before, {p.name: p.read_bytes() for p in new.iterdir()})
            world, log = restore(actual['checkpoint']['state'])
            self.assertEqual(snapshot(world, log), actual['checkpoint']['state'])
            resumed = self.run_story(resume_from=old/'run.json')
            self.assertEqual(resumed.history, run.history)
            self.assertEqual(resumed.messages, run.messages)
            self.assertEqual(resumed.world.digest(), run.world.digest())
            self.assertEqual(resumed.log.to_json(), run.log.to_json())

    def test_external_owner_change_is_rejected_without_overwrite(self):
        run = self.run_story()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            write_artifacts(run, out, 'serialization')
            payload = json.loads((out/'run.json').read_text(encoding='utf-8'))
            payload['run_id'] = 'external-owner'
            (out/'run.json').write_text(json.dumps(payload), encoding='utf-8')
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            with self.assertRaises(FileExistsError):
                write_artifacts(run, out, 'serialization', refresh=True)
            self.assertEqual(before, {p.name: p.read_bytes() for p in out.iterdir()})
