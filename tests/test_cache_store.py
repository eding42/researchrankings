import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
import cache_store  # noqa: E402
import promote_release  # noqa: E402


class CacheStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / 'cache'
        self.raw = self.cache / 'jssc/2025/works.jsonl'
        self.packed = self.raw.with_name('works.jsonl.gz')
        self.write('{"id": "W1"}\n')

    def write(self, text):
        self.raw.parent.mkdir(parents=True, exist_ok=True)
        self.raw.write_text(text)

    def pull(self, text):
        """Replace the committed file, as a git pull would."""
        self.packed.write_bytes(gzip.compress(text.encode(), mtime=0))

    def test_pack_is_deterministic_and_unpack_restores_the_bytes(self):
        self.assertEqual(cache_store.pack(self.cache), ['jssc/2025/works.jsonl'])
        first = self.packed.read_bytes()
        self.raw.unlink()
        self.assertEqual(cache_store.unpack(self.cache), ['jssc/2025/works.jsonl'])
        self.assertEqual(self.raw.read_text(), '{"id": "W1"}\n')
        self.packed.unlink()
        (self.cache / cache_store.STATE).unlink()
        cache_store.pack(self.cache)
        self.assertEqual(self.packed.read_bytes(), first)
        self.assertEqual(cache_store.pack(self.cache), [])

    def test_pulled_change_blocks_readers_until_unpacked(self):
        cache_store.pack(self.cache)
        cache_store.ensure_current(self.cache)
        self.pull('{"id": "W2"}\n')
        with self.assertRaisesRegex(ValueError, 'behind Git'):
            cache_store.ensure_current(self.cache)
        self.assertEqual(cache_store.pack(self.cache), [])
        cache_store.unpack(self.cache)
        self.assertEqual(self.raw.read_text(), '{"id": "W2"}\n')
        cache_store.ensure_current(self.cache)

    def test_fresh_clone_blocks_readers_until_unpacked(self):
        self.raw.unlink()
        self.pull('{"id": "W2"}\n')
        with self.assertRaisesRegex(ValueError, 'unpack'):
            cache_store.ensure_current(self.cache)
        cache_store.unpack(self.cache)
        cache_store.ensure_current(self.cache)

    def test_local_edit_is_readable_and_survives_unpack(self):
        cache_store.pack(self.cache)
        self.write('{"id": "local"}\n')
        cache_store.ensure_current(self.cache)
        self.assertEqual(cache_store.unpack(self.cache), [])
        self.assertEqual(self.raw.read_text(), '{"id": "local"}\n')
        self.assertEqual(len(cache_store.pack(self.cache)), 1)
        self.assertEqual(gzip.decompress(self.packed.read_bytes()), b'{"id": "local"}\n')

    def test_change_on_both_sides_is_refused_without_force(self):
        cache_store.pack(self.cache)
        self.write('{"id": "local"}\n')
        self.pull('{"id": "upstream"}\n')
        for action in (cache_store.pack, cache_store.unpack):
            with self.assertRaisesRegex(ValueError, 'both'):
                action(self.cache)
        with self.assertRaisesRegex(ValueError, 'behind Git'):
            cache_store.ensure_current(self.cache)
        cache_store.unpack(self.cache, force=True)
        self.assertEqual(self.raw.read_text(), '{"id": "upstream"}\n')

    def test_file_removed_upstream_is_removed_on_unpack(self):
        cache_store.pack(self.cache)
        self.packed.unlink()
        with self.assertRaisesRegex(ValueError, 'behind Git'):
            cache_store.ensure_current(self.cache)
        cache_store.unpack(self.cache)
        self.assertFalse(self.raw.exists())
        cache_store.ensure_current(self.cache)

    def test_lfs_pointer_is_not_unpacked(self):
        self.packed.write_bytes(cache_store.POINTER + b'\noid sha256:abc\nsize 1\n')
        self.raw.unlink()
        with self.assertRaisesRegex(ValueError, 'git lfs pull'):
            cache_store.unpack(self.cache)

    def test_directory_without_compressed_files_passes(self):
        cache_store.ensure_current(self.cache)
        cache_store.ensure_current(self.root / 'missing')

    def test_promotion_writes_the_compressed_copy(self):
        cache_store.pack(self.cache)
        candidate = self.root / 'candidate/jssc/2025/works.jsonl'
        candidate.parent.mkdir(parents=True)
        candidate.write_text('{"id": "promoted"}\n')
        release = self.root / 'release'
        release.mkdir()
        (release / 'jssc.json').write_text('[]')
        for name in ('coverage', 'ranking'):
            (release / f'.{name}-snapshot.next.json').write_text(f'"{name}"')
        rules = hashlib.sha256(b'{}').hexdigest()
        (self.root / 'data').mkdir(exist_ok=True)
        for folder in (self.root / 'data', release):
            (folder / 'institution-umbrellas.json').write_text('{}')
        (self.root / 'site/data').mkdir(parents=True)
        (self.root / 'README.md').write_text('readme')
        (release / 'manifest.json').write_text(json.dumps({
            'field': 'ece', 'validation': {'status': 'passed'},
            'input_hashes': {'institution_umbrellas': rules},
            'artifacts': {'jssc.json': {'sha256': hashlib.sha256(b'[]').hexdigest()},
                          'institution-umbrellas.json': {'sha256': rules}},
            'refresh': {'files': [{'venue': 'jssc', 'year': 2025,
                                   'sha256': hashlib.sha256(candidate.read_bytes()).hexdigest()}]}}))
        argv = ['promote_release.py', '--cache-dir', str(self.root / 'candidate'), '--release', str(release)]
        with patch.object(promote_release, 'ROOT', self.root), patch.object(sys, 'argv', argv), \
             patch.object(promote_release, 'render_readme', return_value=None), \
             patch.object(promote_release, 'write_readme'), \
             patch.object(promote_release.shutil, 'which', return_value='git-lfs'), \
             patch.object(promote_release.subprocess, 'run', return_value=SimpleNamespace(stdout='true\n')):
            promote_release.main()
        self.assertEqual(self.raw.read_text(), '{"id": "promoted"}\n')
        self.assertEqual(gzip.decompress(self.packed.read_bytes()), candidate.read_bytes())
        self.assertEqual((self.root / 'site/data/jssc.json').read_text(), '[]')
        # The baseline accepted for the candidate replaces the published one.
        self.assertEqual((self.root / 'site/data/.ranking-snapshot.json').read_text(), '"ranking"')
        cache_store.ensure_current(self.cache)

    def test_every_script_that_reads_raw_files_checks_them(self):
        # refresh_openalex.py only writes works files, into a staged directory.
        exempt = {'refresh_openalex.py', 'cache_store.py'}
        missing = [path.name for path in sorted((ROOT / 'pipeline').glob('*.py'))
                   if path.name not in exempt and 'works.jsonl' in path.read_text() and '__main__' in path.read_text()
                   and not any(name in path.read_text() for name in ('require_current(', 'ensure_current('))]
        self.assertEqual(missing, [])

    def test_script_exits_with_the_command_to_run(self):
        cache_store.pack(self.cache)
        self.pull('{"id": "W2"}\n')
        result = subprocess.run([sys.executable, str(ROOT / 'pipeline/refresh_manifest.py'),
                                 '--cache-dir', str(self.cache), '--out', str(self.root / 'out.json')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('cache_store.py unpack', result.stderr)

    def test_hook_blocks_a_commit_until_edits_are_packed(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')

        def git(*args):
            return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@localhost', *args],
                                  cwd=self.root, env=env, capture_output=True, text=True)

        git('init', '-q')
        (self.root / 'pipeline').mkdir()
        for name in ('cache_store.py', 'aggregation_runtime.py', 'workkey.py', 'fields.py', 'aggregate.py', 'paper_details.py'):
            (self.root / 'pipeline' / name).write_bytes((ROOT / 'pipeline' / name).read_bytes())
        with patch.dict(os.environ, env, clear=True):
            hook = cache_store.install_hook(self.root)
            cache_store.install_hook(self.root)
        blocked = git('commit', '--allow-empty', '-m', 'edit')
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn('not packed', blocked.stderr)
        cache_store.pack(self.cache)
        allowed = git('commit', '--allow-empty', '-m', 'packed')
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.write('{"id": "edited"}\n')
        (self.root / 'pipeline/cache_store.py').unlink()
        self.assertEqual(git('commit', '--allow-empty', '-m', 'old branch').returncode, 0)
        hook.write_text('#!/bin/sh\necho mine\n')
        with patch.dict(os.environ, env, clear=True), self.assertRaisesRegex(ValueError, 'already exists'):
            cache_store.install_hook(self.root)
        self.assertIn('mine', hook.read_text())


if __name__ == '__main__':
    unittest.main()
