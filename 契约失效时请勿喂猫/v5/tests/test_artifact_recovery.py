"""Evidence survives a Windows sharing violation after an accepted turn."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from engine.agent import Decision, MockProvider
from engine.checkpoint import restore
from stories.agent_loop import ArtifactWriteError, play, write_artifacts
from stories.artifact_io import read_snapshot_bytes, read_snapshot_text, replace_with_retry
from stories.s2_borrow_note.scenario import DEFAULT_SEED, summary
from scripts import pack_trajectory as pack


class ArtifactRecoveryTests(unittest.TestCase):
    def run_story(self, provider=None, **kw):
        return play('mock', seed_path=DEFAULT_SEED, order=('jia',), summary=summary,
                    title='evidence recovery', turns_each=2,
                    provider=provider or MockProvider([]), **kw)

    def test_transient_sharing_violation_retries_then_commits(self):
        real_replace = os.replace
        calls = []
        def replace(src, dst):
            calls.append(str(dst))
            if len(calls) <= 2:
                raise PermissionError('temporary reader')
            return real_replace(src, dst)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            run = self.run_story()
            with patch('stories.artifact_io.os.replace', side_effect=replace), \
                    patch('stories.artifact_io.time.sleep'):
                write_artifacts(run, out, 'recovery')
            self.assertEqual(len(calls), 6)
            self.assertEqual(json.loads(read_snapshot_text(out/'run.json'))['checkpoint']['cursor'], run.cursor)
            self.assertFalse(list(out.glob('.*.tmp')))

    def test_ownership_read_lock_preserves_last_paid_turn_without_touching_source(self):
        calls, original_bytes = [], {}
        with tempfile.TemporaryDirectory() as td:
            stories = Path(td)/'stories'
            out = stories/'example'/'runs'/'agent-read-lock'
            class Provider:
                def decide(self, *args):
                    calls.append(1)
                    original_bytes.update({p.name: p.read_bytes() for p in out.iterdir()})
                    return Decision('wait', {}, raw='last paid before ownership lock',
                                    usage={'prompt_tokens': 9, 'completion_tokens': 2, 'total_tokens': 11})
            real_read = read_snapshot_text
            def read(path):
                if calls and Path(path) == out/'run.json':
                    raise PermissionError('exclusive reader prevents ownership check')
                return real_read(path)
            with patch('stories.artifact_io.read_snapshot_text', side_effect=read), \
                    patch('stories.artifact_io.OWNERSHIP_READ_RETRY_SECONDS', 0):
                with self.assertRaises(ArtifactWriteError) as caught:
                    self.run_story(Provider(), artifact_dir=out)
            self.assertEqual(len(calls), 1)
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, original_bytes)
            error = caught.exception
            saved = json.loads(read_snapshot_text(error.recovery_dir/'run.json'))
            self.assertEqual(saved['status'], 'artifact_failed')
            self.assertEqual(saved['failure']['stage'], 'ownership_read')
            self.assertFalse(saved['failure']['ownership_verified'])
            self.assertEqual(saved['checkpoint']['cursor'], 1)
            self.assertEqual(saved['spend']['total_tokens'], 11)
            self.assertEqual(saved['items'][-1]['raw'], 'last paid before ownership lock')
            retained = json.loads(read_snapshot_text(error.retained_tmp))
            self.assertEqual(saved['checkpoint'], retained['checkpoint'])
            self.assertEqual(saved['sessions'], retained['sessions'])
            self.assertEqual(saved['items'], retained['items'])
            world, log = restore(saved['checkpoint']['state'])
            self.assertEqual(world.digest(), saved['digest'])
            self.assertEqual(json.loads(read_snapshot_text(error.recovery_dir/'events.jsonl')), log.to_json())
            resumed = self.run_story(resume_from=error.recovery_dir/'run.json')
            self.assertEqual(resumed.log.to_json(), self.run_story().log.to_json())
            with patch.dict(os.environ, {'PATH': 'C:/Users/Administrator/.cache/sys_gal-tools'
                                         + os.pathsep + os.environ.get('PATH', '')}):
                unit = pack.units(stories)[('example', error.recovery_dir.name)]
                packed = pack.pack_unit(unit, packs_root=Path(td)/'packs')[0]
                _, unpacked = pack.unpacked(packed)
                self.assertEqual(unpacked, {p.name: p.read_bytes() for p in unit.files})

    def test_transient_ownership_read_retry_does_not_adopt_other_owner(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            first, other = self.run_story(), self.run_story()
            write_artifacts(first, out, 'owner')
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            with patch('stories.artifact_io.read_snapshot_text',
                       side_effect=[PermissionError('transient'), (out/'run.json').read_text(encoding='utf8')]) as read, \
                    patch('stories.artifact_io.time.sleep'):
                with self.assertRaises(FileExistsError):
                    write_artifacts(other, out, 'owner', refresh=True)
            self.assertEqual(read.call_count, 2)
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)
            self.assertEqual(list(Path(td).iterdir()), [out])
            with patch('stories.artifact_io.read_snapshot_text',
                       side_effect=[PermissionError('transient'), (out/'run.json').read_text(encoding='utf8')]), \
                    patch('stories.artifact_io.time.sleep'):
                write_artifacts(first, out, 'owner', refresh=True)
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)

    def test_exhausted_last_turn_is_complete_recoverable_and_packable(self):
        real_replace = os.replace
        provider_calls = []
        source_bytes_at_failure = {}
        class Provider:
            def decide(self, messages, tools):
                provider_calls.append(1)
                return Decision('wait', {}, raw='mock accepted last turn',
                                usage={'prompt_tokens': 13, 'completion_tokens': 4, 'total_tokens': 17})
        with tempfile.TemporaryDirectory() as td:
            stories = Path(td)/'stories'
            out = stories/'example'/'runs'/'agent-probe'
            def replace(src, dst):
                if Path(dst) == out/'run.json' and provider_calls:
                    for p in out.iterdir():
                        if not p.name.startswith('.'):
                            source_bytes_at_failure.setdefault(p.name, p.read_bytes())
                    raise PermissionError('persistent reader')
                return real_replace(src, dst)
            with patch('stories.artifact_io.os.replace', side_effect=replace), \
                    patch('stories.artifact_io.REPLACE_RETRY_SECONDS', 0):
                with self.assertRaises(ArtifactWriteError) as caught:
                    self.run_story(Provider(), artifact_dir=out)
            error = caught.exception
            self.assertEqual(len(provider_calls), 1)  # never call provider again
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()
                              if not p.name.startswith('.')}, source_bytes_at_failure)
            self.assertTrue(error.retained_tmp.is_absolute())
            self.assertEqual(hashlib.sha256(error.retained_tmp.read_bytes()).hexdigest(), error.retained_sha256)
            retained = json.loads(read_snapshot_text(error.retained_tmp))
            recovery = json.loads(read_snapshot_text(error.recovery_dir/'run.json'))
            self.assertEqual(retained['checkpoint']['cursor'], 1)
            self.assertEqual(recovery['status'], 'artifact_failed')
            self.assertEqual(recovery['checkpoint'], retained['checkpoint'])
            self.assertEqual(recovery['items'], retained['items'])
            self.assertEqual(recovery['sessions'], retained['sessions'])
            self.assertEqual(recovery['spend'], retained['spend'])
            self.assertEqual(recovery['spend']['total_tokens'], 17)
            self.assertEqual(recovery['items'][-1]['usage']['total_tokens'], 17)
            self.assertEqual(recovery['items'][-1]['raw'], 'mock accepted last turn')
            self.assertIn('mock accepted last turn', read_snapshot_text(error.recovery_dir/'context.md'))
            world, log = restore(recovery['checkpoint']['state'])
            self.assertEqual(world.digest(), recovery['digest'])
            self.assertEqual(json.loads(read_snapshot_text(error.recovery_dir/'events.jsonl')), log.to_json())
            # Resume the entire completed transaction, not the stale source cp.
            resumed = self.run_story(resume_from=error.recovery_dir/'run.json')
            baseline = self.run_story()
            self.assertEqual(resumed.log.to_json(), baseline.log.to_json())
            self.assertEqual(resumed.world.digest(), baseline.world.digest())
            with patch.dict(os.environ, {'PATH': 'C:/Users/Administrator/.cache/sys_gal-tools'
                                         + os.pathsep + os.environ.get('PATH', '')}):
                unit = pack.units(stories)[('example', error.recovery_dir.name)]
                packed = pack.pack_unit(unit, packs_root=Path(td)/'packs')[0]
                _, unpacked = pack.unpacked(packed)
                self.assertEqual(unpacked, {p.name: p.read_bytes() for p in unit.files})
                self.assertEqual(pack.compare(unit.tag, unit, packed), [])

    def test_non_permission_error_is_not_retried(self):
        with patch('stories.artifact_io.os.replace', side_effect=OSError('disk failure')) as replace, \
                patch('stories.artifact_io.time.sleep') as sleep:
            with self.assertRaisesRegex(OSError, 'disk failure'):
                replace_with_retry('source', 'destination')
            self.assertEqual(replace.call_count, 1)
            sleep.assert_not_called()

    def test_retry_deadline_is_bounded(self):
        clock = [0.0]
        sleeps = []
        def sleep(delay):
            sleeps.append(delay)
            clock[0] += delay
        with patch('stories.artifact_io.os.replace', side_effect=PermissionError('reader')) as replace, \
                patch('stories.artifact_io.time.monotonic', side_effect=lambda: clock[0]), \
                patch('stories.artifact_io.time.sleep', side_effect=sleep), \
                patch('stories.artifact_io.REPLACE_RETRY_SECONDS', 0.06):
            with self.assertRaises(PermissionError):
                replace_with_retry('source', 'destination')
        self.assertEqual(replace.call_count, 3)
        self.assertAlmostEqual(sum(sleeps), 0.06)

    def test_recovery_write_failure_still_retains_both_complete_temporary_payloads(self):
        run = self.run_story()
        real_replace = os.replace
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            write_artifacts(run, out, 'recovery')
            before_world, before_events = run.world.digest(), run.log.to_json()
            def replace(src, dst):
                if Path(dst).name == 'run.json':
                    raise PermissionError('all checkpoint destinations locked')
                return real_replace(src, dst)
            with patch('stories.artifact_io.os.replace', side_effect=replace), \
                    patch('stories.artifact_io.REPLACE_RETRY_SECONDS', 0):
                with self.assertRaises(ArtifactWriteError) as caught:
                    write_artifacts(run, out, 'recovery', refresh=True)
            error = caught.exception
            self.assertIn('recovery write also failed', str(error))
            self.assertEqual((run.world.digest(), run.log.to_json()), (before_world, before_events))
            self.assertTrue(error.retained_tmp.is_file())
            terminal_tmp, = error.recovery_dir.glob('.run.json.*.tmp')
            self.assertEqual(json.loads(read_snapshot_text(terminal_tmp))['status'], 'artifact_failed')
            self.assertIn(str(terminal_tmp.resolve()), str(error))
            self.assertIn(hashlib.sha256(terminal_tmp.read_bytes()).hexdigest(), str(error))

    def test_external_owner_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            first, other = self.run_story(), self.run_story()
            write_artifacts(first, out, 'owner')
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            with self.assertRaises(FileExistsError):
                write_artifacts(other, out, 'owner', refresh=True)
            self.assertEqual(before, {p.name: p.read_bytes() for p in out.iterdir()})

    def test_private_protocol_fields_survive_recovery_verbatim(self):
        run = self.run_story()
        run.history['jia'][1]['reasoning_content'] = 'private-checkpoint-sentinel'
        run.messages.append({'reasoning_content': 'private-session-sentinel'})
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'trace'
            write_artifacts(run, out, 'private')
            real_replace = os.replace
            def replace(src, dst):
                if Path(dst) == out/'run.json':
                    raise PermissionError('reader')
                return real_replace(src, dst)
            with patch('stories.artifact_io.os.replace', side_effect=replace), \
                    patch('stories.artifact_io.REPLACE_RETRY_SECONDS', 0):
                with self.assertRaises(ArtifactWriteError) as caught:
                    write_artifacts(run, out, 'private', refresh=True)
            recovered = json.loads(read_snapshot_text(caught.exception.recovery_dir/'run.json'))
            self.assertEqual(recovered['checkpoint']['history'], run.history)
            self.assertEqual(recovered['sessions'], run.messages)

    @unittest.skipUnless(os.name == 'nt', 'Windows sharing semantics')
    def test_snapshot_allows_share_delete_rename_and_returns_complete_old_file(self):
        with tempfile.TemporaryDirectory() as td:
            source, destination = Path(td)/'new', Path(td)/'current'
            old, new = b'old snapshot' * 100, b'new snapshot' * 100
            source.write_bytes(new)
            destination.write_bytes(old)
            fdopen = os.fdopen
            class ReplacingReader:
                def __init__(self, fd, mode):
                    self.stream = fdopen(fd, mode)
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    self.stream.close()
                def read(self):
                    # This proves FILE_SHARE_DELETE on the live read handle.
                    # MoveFileEx replacement of an existing open destination can
                    # still fail on Windows, even with this sharing flag.
                    os.rename(destination, destination.with_name('old'))
                    os.replace(source, destination)
                    return self.stream.read()
            with patch('stories.artifact_io.os.fdopen', side_effect=ReplacingReader):
                self.assertEqual(read_snapshot_bytes(destination), old)
            self.assertEqual(destination.read_bytes(), new)

    @unittest.skipUnless(os.name == 'nt', 'Windows sharing semantics')
    def test_actual_reader_lock_retries_and_share_delete_snapshot_reads(self):
        with tempfile.TemporaryDirectory() as td:
            source, destination = Path(td)/'new', Path(td)/'current'
            source.write_bytes(b'new')
            destination.write_bytes(b'old')
            code = "import sys;f=open(sys.argv[1],'rb');print('ready',flush=True);sys.stdin.readline();f.close()"
            reader = subprocess.Popen([sys.executable, '-c', code, str(destination)],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(reader.stdout.readline().strip(), 'ready')
                self.assertEqual(read_snapshot_bytes(destination), b'old')
                with self.assertRaises(PermissionError):
                    os.replace(source, destination)
                def unlock():
                    reader.stdin.write('release\n')
                    reader.stdin.flush()
                release = threading.Timer(0.08, unlock)
                release.start()
                replace_with_retry(source, destination)
                release.join()
                self.assertEqual(read_snapshot_bytes(destination), b'new')
            finally:
                reader.kill() if reader.poll() is None else None
                reader.communicate()
