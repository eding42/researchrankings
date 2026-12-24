#!/usr/bin/env python3
"""Keep raw works files compressed in Git.

Git tracks <cache>/<venue>/<year>/works.jsonl.gz through Git LFS. The pipeline
reads and writes the works.jsonl beside it, which Git ignores.

  unpack   write works.jsonl from the committed files (after a clone or pull)
  pack     write the compressed files from works.jsonl (before committing)
  check    exit 1 if any pair is out of step (--edits: only for unpacked edits)
  install-hook   run check --edits before every commit in this clone

<cache>/.sync.json records the two hashes of each pair when they last matched,
which tells a local edit apart from an update pulled from Git.
"""
import argparse
import concurrent.futures
import gzip
import json
import pathlib
import shlex
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from aggregation_runtime import available_cpus, digest  # noqa: E402

CACHE_DIRS = ('cache', 'cache_biosciences')
NAME = 'works.jsonl'
STATE = '.sync.json'
HOOK_MARK = '# Installed by pipeline/cache_store.py'
POINTER = b'version https://git-lfs.github.com/spec/v1'


def packed_path(raw):
    return raw.with_name(raw.name + '.gz')


def _read_state(cache):
    path = cache / STATE
    return json.loads(path.read_text()) if path.is_file() else {}


def _write_state(cache, state):
    temporary = cache / (STATE + '.tmp')
    temporary.write_text(json.dumps(state, indent=0, sort_keys=True) + '\n')
    temporary.replace(cache / STATE)


def _pairs(cache):
    """Every works.jsonl path that exists raw, packed, or both."""
    found = set(cache.glob(f'*/*/{NAME}'))
    found |= {path.with_name(NAME) for path in cache.glob(f'*/*/{NAME}.gz')}
    return sorted(found)


def _same_content(raw, packed):
    with raw.open('rb') as left, gzip.open(packed, 'rb') as right:
        while True:
            a, b = left.read(1 << 20), right.read(1 << 20)
            if a != b:
                return False
            if not a:
                return True


def _inspect(raw, previous):
    """Return (status, hashes) for one pair.

    clean: the two match. modified: works.jsonl has local changes. outdated: Git
    brought a change that works.jsonl does not have. conflict: both changed.
    pointer: the compressed file has not been downloaded from Git LFS.
    """
    packed = packed_path(raw)
    hashes = {'raw': digest(raw) if raw.is_file() else None,
              'gz': digest(packed) if packed.is_file() else None}
    if hashes['gz']:
        with packed.open('rb') as handle:
            if handle.read(len(POINTER)) == POINTER:
                return 'pointer', hashes
    if previous == hashes:
        return 'clean', hashes
    if not hashes['gz']:
        # Removed upstream if untouched since the last sync; otherwise a new file.
        return ('outdated' if previous and previous['raw'] == hashes['raw'] else 'modified'), hashes
    if not hashes['raw']:
        return 'outdated', hashes
    if _same_content(raw, packed):
        return 'clean', hashes
    if previous and previous['gz'] == hashes['gz']:
        return 'modified', hashes
    if previous and previous['raw'] == hashes['raw']:
        return 'outdated', hashes
    return 'conflict', hashes


def _map(function, items, workers):
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers or available_cpus())) as pool:
        return list(pool.map(function, items))


def scan(cache, workers=None):
    """Status and hashes of every pair, keyed by the path relative to the cache."""
    state = _read_state(cache)
    paths = _pairs(cache)
    results = _map(lambda raw: _inspect(raw, state.get(raw.relative_to(cache).as_posix())), paths, workers)
    return {raw.relative_to(cache).as_posix(): result for raw, result in zip(paths, results)}


def _compress(raw):
    packed = packed_path(raw)
    temporary = packed.with_name(packed.name + '.tmp')
    # No filename or timestamp in the header, so equal content gives equal bytes.
    with raw.open('rb') as source, temporary.open('wb') as target:
        with gzip.GzipFile(filename='', mode='wb', fileobj=target, compresslevel=6, mtime=0) as out:
            shutil.copyfileobj(source, out, 1 << 20)
    temporary.replace(packed)


def _decompress(raw):
    temporary = raw.with_name(raw.name + '.tmp')
    with gzip.open(packed_path(raw), 'rb') as source, temporary.open('wb') as target:
        shutil.copyfileobj(source, target, 1 << 20)
    temporary.replace(raw)


def _sync(cache, action, force, only, workers):
    """Pack or unpack a cache; returns the files changed."""
    cache = pathlib.Path(cache)
    wanted = None if only is None else {pathlib.Path(p).relative_to(cache).as_posix() for p in only}
    found = {key: value for key, value in scan(cache, workers).items() if wanted is None or key in wanted}
    pointers = [key for key, (status, _) in found.items() if status == 'pointer']
    if pointers:
        raise ValueError(f'Run git lfs pull first; {len(pointers)} files are LFS pointers, such as {pointers[0]}')
    conflicts = [key for key, (status, _) in found.items() if status == 'conflict']
    if conflicts and not force:
        side = 'works.jsonl' if action == 'pack' else 'the committed file'
        raise ValueError(f'{len(conflicts)} files changed both locally and in Git, such as {conflicts[0]}. '
                         f'Reconcile them, or use --force to keep {side}')
    target_status = 'modified' if action == 'pack' else 'outdated'
    changed = [key for key, (status, _) in found.items() if status in (target_status, 'conflict')]

    def apply(key):
        raw = cache / key
        if action == 'pack':
            _compress(raw)
        elif packed_path(raw).is_file():
            _decompress(raw)
        else:
            raw.unlink()

    _map(apply, changed, workers)
    state = _read_state(cache)
    for key, (status, hashes) in found.items():
        raw = cache / key
        if key in changed:
            hashes = {'raw': digest(raw) if raw.is_file() else None,
                      'gz': digest(packed_path(raw)) if packed_path(raw).is_file() else None}
        elif status != 'clean':
            continue
        if hashes['raw'] or hashes['gz']:
            state[key] = hashes
        else:
            state.pop(key, None)
    if found:
        _write_state(cache, state)
    return changed


def pack(cache, force=False, only=None, workers=None):
    return _sync(cache, 'pack', force, only, workers)


def unpack(cache, force=False, only=None, workers=None):
    return _sync(cache, 'unpack', force, only, workers)


def ensure_current(cache, workers=None):
    """Refuse to read a cache whose works.jsonl files are missing or behind Git.

    Local edits are allowed, and directories without compressed files (staged
    candidates, test fixtures) pass untouched.
    """
    cache = pathlib.Path(cache)
    state = _read_state(cache)
    packed = sorted(cache.glob(f'*/*/{NAME}.gz'))

    def stale(path):
        raw = path.with_name(NAME)
        previous = state.get(raw.relative_to(cache).as_posix())
        if raw.is_file() and previous and previous['gz'] == digest(path):
            return False
        return _inspect(raw, previous)[0] in ('outdated', 'conflict', 'pointer')

    behind = [path for path, is_stale in zip(packed, _map(stale, packed, workers)) if is_stale]
    removed = [key for key, previous in state.items()
               if previous['gz'] and (cache / key).is_file() and not packed_path(cache / key).is_file()]
    if behind or removed:
        example = behind[0].relative_to(cache) if behind else removed[0]
        raise ValueError(f'{len(behind) + len(removed)} files in {cache.name}/ are behind Git, such as {example}. '
                         'Run: python3 pipeline/cache_store.py unpack')


def require_current(*caches):
    """Exit with the command to run when a script would read stale raw data."""
    try:
        for cache in caches:
            ensure_current(cache)
    except ValueError as error:
        print(f'error: {error}', file=sys.stderr)
        raise SystemExit(2)


def install_hook(root=ROOT):
    """Add a pre-commit hook. All worktrees of a clone share it, so it does
    nothing on branches that do not have this script."""
    hooks = pathlib.Path(subprocess.run(['git', 'rev-parse', '--git-path', 'hooks'], cwd=root,
                                        capture_output=True, text=True, check=True).stdout.strip())
    path = root / hooks / 'pre-commit'
    if path.exists() and HOOK_MARK not in path.read_text():
        raise ValueError(f'{path} already exists; add this to it: python3 pipeline/cache_store.py check --edits')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'''#!/bin/sh
{HOOK_MARK}
script="$(git rev-parse --show-toplevel)/pipeline/cache_store.py"
[ -f "$script" ] || exit 0
python={shlex.quote(sys.executable)}
[ -x "$python" ] || python=python3
exec "$python" "$script" check --edits
''')
    path.chmod(0o755)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=('pack', 'unpack', 'check', 'install-hook'))
    parser.add_argument('--edits', action='store_true', help='With check: report only edits that need packing')
    parser.add_argument('--cache-dir', type=pathlib.Path, action='append',
                        help='Cache to process (default: cache/ and cache_biosciences/)')
    parser.add_argument('--force', action='store_true', help='Overwrite files that changed on both sides')
    parser.add_argument('--workers', type=int)
    args = parser.parse_args()
    caches = [path.resolve() for path in args.cache_dir or (ROOT / name for name in CACHE_DIRS)]
    try:
        if args.action == 'install-hook':
            print(f'Installed {install_hook()}')
            return
        for cache in caches:
            if not cache.is_dir():
                continue
            if args.action == 'check':
                bad = {key: status for key, (status, _) in scan(cache, args.workers).items()
                       if (status in ('modified', 'conflict') if args.edits else status != 'clean')}
                for key, status in list(bad.items())[:10]:
                    print(f'{status}: {cache.name}/{key}')
                if bad and args.edits:
                    parser.exit(1, f'{len(bad)} edited files in {cache.name}/ are not packed. Run: '
                                   'python3 pipeline/cache_store.py pack, then stage the .gz files\n')
                if not args.edits:
                    print(f'{cache.name}: {len(bad)} files out of step')
                if bad:
                    parser.exit(1)
            else:
                changed = _sync(cache, args.action, args.force, None, args.workers)
                print(f'{cache.name}: {args.action}ed {len(changed)} files')
    except (ValueError, OSError) as error:
        parser.exit(2, f'{args.action} refused: {error}\n')


if __name__ == '__main__':
    main()
