#!/usr/bin/env python3
"""Package author-info.csv for each field as a GitHub Release.

  plan    print the fields whose published data is newer than the last release
  build   rebuild those fields, check each file against the hash recorded in its
          release manifest, and carry the other fields' files forward

release.json in each release records the dataset behind every file. Nothing is
uploaded here; .github/workflows/author-data.yml publishes the output directory.
"""
import argparse
import gzip
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from aggregation_runtime import digest  # noqa: E402
from fields import get_field  # noqa: E402
from institution_umbrellas import BIOLOGY_RULES  # noqa: E402

FIELDS = ('ece', 'biology', 'earth-space')
NAME = 'author-info.csv'
INDEX = 'release.json'


def asset(field):
    return f'{field}-{NAME}.gz'


def dataset(field):
    """The published dataset's build time and the author file hash it was approved with."""
    manifest = json.loads((ROOT / get_field(field).site_data_dir / 'manifest.json').read_text())
    return {'dataset_generated_at': manifest['generated_at'],
            'approved_sha256': manifest['artifacts'].get(NAME, {}).get('sha256')}


def read_index(previous):
    path = previous / INDEX if previous else None
    return json.loads(path.read_text())['fields'] if path and path.is_file() else {}


def outdated(index):
    return [field for field in FIELDS
            if index.get(field, {}).get('dataset_generated_at') != dataset(field)['dataset_generated_at']]


def rebuild(field, out):
    command = [sys.executable, str(ROOT / 'pipeline/aggregate.py'), '--field', field, '--all-cached',
               '--out', str(out), '--no-aggregation-cache']
    if field == 'biology' and (ROOT / BIOLOGY_RULES).is_file():
        command += ['--institution-umbrellas', str(ROOT / BIOLOGY_RULES)]
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    return out / NAME


def compress(source, target):
    # No filename or timestamp in the header, so equal content gives equal bytes.
    with source.open('rb') as handle, target.open('wb') as raw:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=9, mtime=0) as out:
            shutil.copyfileobj(handle, out, 1 << 20)


def content_digest(path):
    with gzip.open(path, 'rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def notes(index):
    lines = ['Per-author publication credit behind the rankings, by institution, area and year.', '']
    for field in FIELDS:
        if field in index:
            built = index[field]['dataset_generated_at'][:10]
            lines.append(f'- `{asset(field)}`: {get_field(field).name}, from the {built} build')
    lines += ['- `SHA256SUMS`: checksums', f'- `{INDEX}`: the dataset behind each file', '',
              'Columns: `author_id` (OpenAlex), `author_name`, `institution_id`, `institution_name`, `area`, `year`, '
              '`adjusted_count`. Each paper gives each of its N authors 1/N credit, split across that author\'s '
              'credited institutions.', '',
              'Rows with a blank `author_id` combine every author at that institution whose source record has no ID, '
              'so they have no name.', '',
              'The files follow each site\'s own rules. Biology credits educational institutions only, files some '
              'units, such as medical schools, under their university, and counts a paper once in every area its '
              'journal belongs to.', '']
    return '\n'.join(lines)


def build(previous, out, verify=()):
    """Write the complete next release to out. Returns the fields rebuilt.

    Fields in verify are rebuilt and compared with the last release instead.
    """
    if out.exists():
        raise ValueError(f'Use a new output directory: {out}')
    index = read_index(previous)
    stale = outdated(index)
    for field in stale:
        if not dataset(field)['approved_sha256']:
            raise ValueError(f'{field}: the published dataset has no approved {NAME} hash')
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temporary:
        for field in FIELDS:
            target = out / asset(field)
            if field in stale or field in verify:
                source = rebuild(field, pathlib.Path(temporary) / field)
                found = digest(source)
                expected = dataset(field)['approved_sha256'] if field in stale else index[field]['csv_sha256']
                if found != expected:
                    raise ValueError(f'{field}: rebuilt {NAME} is {found[:12]}, expected {expected[:12]}')
                print(f'{field}: rebuilt and matches', flush=True)
            if field in stale:
                compress(source, target)
                index[field] = {**dataset(field), 'csv_sha256': found}
            else:
                shutil.copyfile(previous / asset(field), target)
                if content_digest(target) != index[field]['csv_sha256']:
                    raise ValueError(f'{field}: the previous release file is damaged')
    (out / INDEX).write_text(json.dumps({'schema_version': 1, 'fields': index}, indent=2, sort_keys=True) + '\n')
    files = sorted(path for path in out.iterdir())
    (out / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.name}\n' for path in files))
    return stale


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=('plan', 'build'))
    parser.add_argument('--previous', type=pathlib.Path, help='Directory holding the last release\'s files')
    parser.add_argument('--out', type=pathlib.Path)
    parser.add_argument('--notes', type=pathlib.Path, help='Also write release notes here')
    parser.add_argument('--verify', action='append', default=[], choices=FIELDS,
                        help='Rebuild a current field and compare it with the last release')
    args = parser.parse_args()
    if args.action == 'plan':
        print(' '.join(outdated(read_index(args.previous))))
        return
    if not args.out:
        parser.error('build requires --out')
    try:
        changed = build(args.previous, args.out.resolve(), args.verify)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(2, f'Author release refused: {error}\n')
    if args.notes:
        args.notes.write_text(notes(read_index(args.out)))
    print('New data: ' + (', '.join(changed) or 'none'))


if __name__ == '__main__':
    main()
