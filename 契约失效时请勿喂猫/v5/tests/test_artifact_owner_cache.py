"""Only identical complete disk text may skip a repeated ownership JSON parse."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine.agent import MockProvider
from stories.agent_loop import play, write_artifacts
from stories.artifact_io import read_ownership_text
from stories.s2_borrow_note.scenario import DEFAULT_SEED, summary


class ArtifactOwnerCacheTests(unittest.TestCase):
    def run_story(self):
        return play('mock', seed_path=DEFAULT_SEED, order=('jia',), summary=summary,
                    title='owner-cache', turns_each=1, provider=MockProvider([]))

    def test_identical_complete_text_is_still_read_but_not_reparsed(self):
        run = self.run_story()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            write_artifacts(run, out, run.title)
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            with patch('stories.agent_loop.read_ownership_text', wraps=read_ownership_text) as read, \
                    patch('stories.agent_loop.json.loads', side_effect=AssertionError('unneeded full parse')):
                write_artifacts(run, out, run.title, refresh=True)
            read.assert_called_once_with(out/'run.json')
            self.assertEqual(before, {p.name: p.read_bytes() for p in out.iterdir()})
            self.assertNotIn('_artifact_owner', json.loads((out/'run.json').read_text(encoding='utf8')))

    def test_same_size_and_mtime_do_not_hide_an_external_owner(self):
        run = self.run_story()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            write_artifacts(run, out, run.title)
            path = out/'run.json'
            before_stat = path.stat()
            text = path.read_text(encoding='utf8').replace(run.run_id, 'x'*len(run.run_id), 1)
            path.write_text(text, encoding='utf8')
            os.utime(path, ns=(before_stat.st_atime_ns, before_stat.st_mtime_ns))
            self.assertEqual(path.stat().st_size, before_stat.st_size)
            self.assertEqual(path.stat().st_mtime_ns, before_stat.st_mtime_ns)
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            with self.assertRaises(FileExistsError):
                write_artifacts(run, out, run.title, refresh=True)
            self.assertEqual(before, {p.name: p.read_bytes() for p in out.iterdir()})

    def test_same_owner_with_malformed_changed_body_is_not_overwritten(self):
        run = self.run_story()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            write_artifacts(run, out, run.title)
            path = out/'run.json'
            text = path.read_text(encoding='utf8')
            path.write_text(text[:-1]+'x', encoding='utf8')
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            with self.assertRaises(json.JSONDecodeError):
                write_artifacts(run, out, run.title, refresh=True)
            self.assertEqual(before, {p.name: p.read_bytes() for p in out.iterdir()})

    def test_changing_the_run_identity_cannot_reuse_the_previous_owner_cache(self):
        run = self.run_story()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            write_artifacts(run, out, run.title)
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            run.run_id = 'another-identity'
            with self.assertRaises(FileExistsError):
                write_artifacts(run, out, run.title, refresh=True)
            self.assertEqual(before, {p.name: p.read_bytes() for p in out.iterdir()})

    def test_cache_is_path_scoped_and_only_tracks_a_successful_write(self):
        run = self.run_story()
        loads = json.loads
        with tempfile.TemporaryDirectory() as td:
            first, second = Path(td)/'one', Path(td)/'two'
            write_artifacts(run, first, run.title)
            write_artifacts(run, second, run.title)
            with patch('stories.agent_loop.json.loads', wraps=loads) as parse:
                write_artifacts(run, first, run.title, refresh=True)
            parse.assert_called_once()
            cached = run._artifact_owner
            with patch('stories.agent_loop._write_bundle', side_effect=OSError('not committed')):
                with self.assertRaises(OSError):
                    write_artifacts(run, first, run.title, refresh=True)
            self.assertIs(run._artifact_owner, cached)


if __name__ == '__main__':
    unittest.main()
