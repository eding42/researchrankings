#!/usr/bin/env python3
"""Promote a verified local candidate into its field's site data directory.

Works the same way for every field (--field ece|biology|earth-space). Raw cache
files are also compressed, and Git stores those copies through Git LFS.

Does not stage Git changes, commit, push, or deploy. Writes the release manifest
last, so the site packager rejects an interrupted or mixed publication.
"""
import argparse
import concurrent.futures
import json
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from aggregation_runtime import available_cpus, digest, digest_files  # noqa: E402
from cache_store import ensure_current, pack  # noqa: E402
from fields import add_field_argument, get_field  # noqa: E402
from institution_umbrellas import RELEASE_ARTIFACT  # noqa: E402
from update_readme_stats import render_readme, write_readme  # noqa: E402

INPUTS = {
    'registry': 'data/areas.json',
    'affiliation_map': 'data/affiliation-map.csv',
    'institution_aliases': 'data/institution-aliases.csv',
    'excluded_works': 'data/excluded-works.csv',
    'institution_metadata_overrides': 'data/institution-metadata-overrides.json',
    'institution_metadata_corrections': 'data/institution-metadata-corrections.json',
    'institution_metadata_snapshot': 'data/institutions.json',
    'institution_metadata_refresh': 'data/refresh/institution-records-2026-10-28.json',
}


def check_inputs(manifest, registry='data/areas.json'):
    inputs = {**INPUTS, 'registry': registry}
    hashes = manifest['input_hashes']
    if manifest.get('scenario'):
        raise ValueError('A comparison preview cannot be promoted')
    rules = get_field(manifest.get('field', 'ece')).institution_umbrellas
    if rules:
        inputs['institution_umbrellas'] = rules
        if 'institution_umbrellas' not in hashes:
            raise ValueError('Candidate omits the approved umbrella rules')
        if manifest['artifacts'].get(RELEASE_ARTIFACT, {}).get('sha256') != hashes['institution_umbrellas']:
            raise ValueError('Candidate omits the matching umbrella rules artifact')
    for name, expected in hashes.items():
        if name not in inputs or not (ROOT / inputs[name]).is_file() or digest(ROOT / inputs[name]) != expected:
            raise ValueError(f'Curated input changed since build: {name}')
    for name, expected in manifest.get('code_hashes', {}).items():
        source = (ROOT / name).resolve()
        if not source.is_relative_to(ROOT) or digest(source) != expected:
            raise ValueError(f'Build code changed since build: {name}')


def validate_candidate(cache, release, field=None, workers=None):
    field = field or get_field('ece')
    manifest = json.loads((release / 'manifest.json').read_text())
    if manifest.get('validation', {}).get('status') != 'passed':
        raise ValueError('A passing candidate release is required')
    if manifest.get('field', 'ece') != field.id:
        raise ValueError(f"Candidate was built for {manifest.get('field', 'ece')}, not {field.id}")
    check_inputs(manifest, field.areas_file)
    artifact_paths = []
    for relative, evidence in manifest['artifacts'].items():
        source = (release / relative).resolve()
        if not source.is_relative_to(release):
            raise ValueError(f'Candidate artifact differs: {relative}')
        artifact_paths.append((relative, source, evidence['sha256']))
    worker_count = max(1, workers or available_cpus())
    artifact_hashes = digest_files([s for _, s, _ in artifact_paths], worker_count)
    for relative, source, expected_sha in artifact_paths:
        if artifact_hashes[source] != expected_sha:
            raise ValueError(f'Candidate artifact differs: {relative}')
    inventory = {(r['venue'], str(r['year'])): r for r in manifest['refresh']['files']}
    files = {(p.parts[-3], p.parts[-2]): p for p in cache.glob('*/*/works.jsonl')}
    if not inventory or set(files) != set(inventory):
        raise ValueError('Candidate cache differs from the complete release inventory')
    cache_hashes = digest_files(files.values(), worker_count)
    for key, path in files.items():
        if cache_hashes[path] != inventory[key]['sha256']:
            raise ValueError(f'Candidate cache changed: {key}')
    return manifest, files


def atomic_copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + '.release-tmp')
    shutil.copyfile(source, temporary)
    temporary.replace(destination)


def store(source, destination):
    """Copy one file into place."""
    if source.resolve() != destination.resolve():
        atomic_copy(source, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_field_argument(parser, default='ece')
    parser.add_argument('--cache-dir', required=True, type=pathlib.Path)
    parser.add_argument('--release', required=True, type=pathlib.Path)
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--workers', type=int, default=None)
    parser.add_argument('--sequential', action='store_true')
    args = parser.parse_args()
    field = get_field(args.field)
    workers = 1 if args.sequential else (args.workers or available_cpus())
    cache, release = args.cache_dir.resolve(), args.release.resolve()
    public = (ROOT / field.site_data_dir).resolve()
    if release == public or public in release.parents:
        parser.error(f'Use the separate candidate release, outside {field.site_data_dir}')
    try:
        manifest, files = validate_candidate(cache, release, field, workers=workers)
        if args.check_only:
            print(f'Candidate verified: {len(files)} cache files; no files promoted')
            return
        readme = ROOT / 'README.md'
        readme_stats = render_readme(ROOT, readme.read_text(encoding='utf-8'), (field.id, release))
        if not shutil.which('git-lfs'):
            raise ValueError('Install Git LFS before promoting raw cache data')
        required = subprocess.run(['git', 'config', '--get', 'filter.lfs.required'],
                                  cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        if required != 'true':
            raise ValueError('Git LFS must be configured as a required Git filter before promotion')
        public_cache = ROOT / field.cache_dir
        ensure_current(public_cache)
        cache_tasks = [(source, public_cache / venue / year / 'works.jsonl')
                       for (venue, year), source in sorted(files.items())]
        artifact_tasks = [(release / relative, public / relative) for relative in manifest['artifacts']]
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda task: store(*task), cache_tasks + artifact_tasks))
        # Promotion replaces the public cache with the verified candidate.
        changed = pack(public_cache, force=True, only=[destination for _, destination in cache_tasks],
                       workers=workers)
        # Remove data from venues or areas the release no longer has. Hidden
        # files (the verifier's accepted snapshots) are not release artifacts.
        stale = [path for path in public.rglob('*.json')
                 if path.name != 'manifest.json' and not path.name.startswith('.')
                 and str(path.relative_to(public)) not in manifest['artifacts']]
        for path in stale:
            path.unlink()
        check_inputs(manifest, field.areas_file)
        write_readme(readme, readme_stats)
        atomic_copy(release / 'manifest.json', public / 'manifest.json')
        # The baseline accepted when the candidate was verified takes effect with it.
        baselines = [release / f'.{name}-snapshot.next.json' for name in ('coverage', 'ranking')]
        accepted = all(path.is_file() for path in baselines)
        for path in baselines if accepted else ():
            atomic_copy(path, public / path.name.replace('.next', ''))
        print(f'Promoted {len(files)} cache files ({len(changed)} newly compressed) and '
              f'validated public data into {field.site_data_dir}; removed {len(stale)} stale JSON files; '
              + ('new baselines installed; ' if accepted else 'no accepted baselines in the candidate; ')
              + 'no commit or deployment')
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(2, f'Promotion refused: {error}\n')


if __name__ == '__main__':
    main()
