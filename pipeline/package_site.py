#!/usr/bin/env python3
"""Package the public static site; exclude raw data, CSVs and development files."""
import argparse
import hashlib
import json
import pathlib
import re
import shutil
import tempfile
import datetime
import subprocess
import sys
import zoneinfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from fields import add_field_argument, get_field  # noqa: E402
from llms_txt import llms_text  # noqa: E402
from localize_site import install_localizations  # noqa: E402
from paper_details import MAX_ASSET_BYTES as MAX_ASSET, PAPER_PATH  # noqa: E402
from split_sites import SISTERS as SISTER_SITES, split_sites  # noqa: E402
PACKAGE_MARKER = '.ecerankings-package'
SISTER_SUFFIXES = {'.html', '.css', '.js', '.json', '.svg', '.png'}


def data_files(site):
    """The published data files of one field's site, in the same layout for every field."""
    registry = json.loads((site / 'data/areas.json').read_text())
    public = ['data/areas.json', 'data/institutions.json', 'data/manifest.json']
    if (site / 'data/institution-umbrellas.json').is_file():
        public.append('data/institution-umbrellas.json')
    public += [f'data/{area}.json' for area in registry['areas']]
    for area, a_data in registry['areas'].items():
        for venue in a_data.get('venues', []):
            vpath = f"data/{area}/{venue.get('key')}.json"
            if (site / vpath).is_file():
                public.append(vpath)
    manifest = json.loads((site / 'data/manifest.json').read_text())
    paper_artifacts = {key for key in manifest.get('artifacts', {}) if key.startswith('papers/')}
    paper_files = {path.relative_to(site / 'data').as_posix()
                   for path in (site / 'data/papers').rglob('*') if path.is_file() or path.is_symlink()}
    if paper_artifacts != paper_files or len(paper_files) != manifest.get('validation', {}).get('paper_files', 0):
        raise ValueError(f'Paper evidence files differ from the validated release: {site}')
    for name in sorted(paper_files):
        match = PAPER_PATH.fullmatch(name)
        if not match or match[1] not in registry['areas'] or (site / 'data' / name).is_symlink():
            raise ValueError(f'Invalid paper evidence asset: {name}')
        public.append(f'data/{name}')
    return registry, public


def check_bootstrap(site, registry, institutions, manifest, manifest_bytes):
    """Require a fresh bootstrap.json matching the field's validated release manifest."""
    source = site / 'bootstrap.json'
    if source.is_symlink() or not source.is_file():
        raise ValueError(f'{site.name}/bootstrap.json is missing; run: node pipeline/prerender_site.mjs')
    check_asset(source, f'{site.name}/bootstrap.json')
    payload = json.loads(source.read_text(encoding='utf-8'))
    expected_sha = hashlib.sha256(manifest_bytes).hexdigest()
    if payload.get('v') != 1 or payload.get('manifest_sha256') != expected_sha:
        raise ValueError(f'{site.name}/bootstrap.json is out of date; run: node pipeline/prerender_site.mjs')
    lcy = manifest.get('latest_complete_year')
    if payload.get('lcy') != lcy or payload.get('region') != 'US':
        raise ValueError(f'{site.name}/bootstrap.json metadata mismatches manifest')
    if isinstance(lcy, int) and (payload.get('from') != lcy - 9 or payload.get('to') != lcy):
        raise ValueError(f'{site.name}/bootstrap.json year window mismatches manifest')
    areas_payload = payload.get('areas')
    if not isinstance(areas_payload, dict) or list(areas_payload.keys()) != list(registry['areas'].keys()):
        raise ValueError(f'{site.name}/bootstrap.json areas mismatch registry')
    default_areas = [aid for aid, a in registry['areas'].items() if a.get('default_on') is True]
    data_payload = payload.get('data')
    if not isinstance(data_payload, dict) or set(data_payload.keys()) != set(default_areas):
        raise ValueError(f'{site.name}/bootstrap.json default areas mismatch registry')
    inst_list = payload.get('inst')
    if not isinstance(inst_list, list):
        raise ValueError(f'{site.name}/bootstrap.json institutions list is invalid')
    for entry in inst_list:
        if not isinstance(entry, list) or len(entry) not in (2, 3):
            raise ValueError(f'{site.name}/bootstrap.json institution entry is invalid')
        iid = entry[0] if entry[0].startswith('http') else f'https://openalex.org/{entry[0]}'
        meta = institutions.get(iid)
        if not meta or meta.get('country') != 'US':
            raise ValueError(f'{site.name}/bootstrap.json references unknown or non-US institution: {iid}')
    for area, cols in data_payload.items():
        if not isinstance(cols, list) or len(cols) != 4 or not all(isinstance(c, list) for c in cols):
            raise ValueError(f'{site.name}/bootstrap.json data columns invalid for {area}')
        n = len(cols[0])
        if any(len(c) != n for c in cols[1:]):
            raise ValueError(f'{site.name}/bootstrap.json column length mismatch for {area}')
        idx = 0
        for delta in cols[0]:
            idx += delta
            if idx < 0 or idx >= len(inst_list):
                raise ValueError(f'{site.name}/bootstrap.json institution index out of range in {area}')
    return payload


def check_data(site, registry, public):
    """Require a passing release manifest whose hashes match every published data file."""
    manifest_bytes = (site / 'data/manifest.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get('validation', {}).get('status') != 'passed':
        raise ValueError(f'A validated release manifest is required before packaging: {site}')
    artifacts = manifest.get('artifacts', {})
    for relative in public:
        if relative.startswith('data/') and relative != 'data/manifest.json':
            expected = artifacts.get(relative.removeprefix('data/'), {}).get('sha256')
            actual = hashlib.sha256((site / relative).read_bytes()).hexdigest()
            if not expected or expected != actual:
                raise ValueError(f'Release manifest hash mismatch: {site.name}/{relative}')
    institutions = json.loads((site / 'data/institutions.json').read_text())
    for area in registry['areas']:
        rows = json.loads((site / f'data/{area}.json').read_text())
        if not isinstance(rows, list):
            raise ValueError(f'Area {area} is not an array')
        absent = {row['i'] for row in rows} - institutions.keys()
        if absent:
            raise ValueError(f'Area {area} has {len(absent)} institutions without metadata')
    check_bootstrap(site, registry, institutions, manifest, manifest_bytes)
    return manifest


def check_asset(source, relative):
    if not source.is_file():
        raise ValueError(f'Missing required public asset: {relative}')
    if source.stat().st_size > MAX_ASSET:
        raise ValueError(f'Asset exceeds Cloudflare 25 MiB limit: {relative}')
    if source.read_bytes()[:50].startswith(b'version https://git-lfs.github.com/spec/v1'):
        raise ValueError(f'Unmaterialized Git LFS pointer: {relative}')


def site_files(root, label):
    """Every file of a sister site: its pages and assets, plus its release data files."""
    if not (root / 'index.html').is_file() or not (root / 'data/manifest.json').is_file():
        raise ValueError(f'Missing sister site: {label}')
    registry, public = data_files(root)
    for source in sorted(root.rglob('*')):
        if source.is_symlink():
            raise ValueError(f'Symlink in sister site: {label}/{source.relative_to(root)}')
        relative = source.relative_to(root).as_posix()
        if not source.is_file() or relative.startswith('data/'):
            continue
        if source.suffix not in SISTER_SUFFIXES:
            raise ValueError(f'Unexpected file in sister site: {label}/{relative}')
        public.append(relative)
    for relative in public:
        check_asset(root / relative, f'{label}/{relative}')
    institution_pages(root)
    check_prerendered(root)
    check_data(root, registry, public)
    return public


def institution_pages(root):
    """The pages prerender_site.mjs writes, together with the ranking in index.html."""
    pages = sorted(p.relative_to(root).as_posix() for p in (root / 'institution').rglob('*') if p.is_file())
    if 'institution/index.html' not in pages or any(not p.endswith('/index.html') for p in pages):
        raise ValueError(f'{root.name}/institution/ is missing or holds unexpected files; run: node pipeline/prerender_site.mjs')
    return pages


def check_prerendered(root):
    prerendered = re.search(r'<tbody id="ranking-body" data-prerender="([0-9a-f]{64})">', (root / 'index.html').read_text())
    if not prerendered or prerendered.group(1) != hashlib.sha256((root / 'data/manifest.json').read_bytes()).hexdigest():
        raise ValueError(f'{root.name}/index.html ranking is out of date; run: node pipeline/prerender_site.mjs')


def sister_files(site):
    return [f'{name}/{relative}' for name in SISTER_SITES for relative in site_files(site / name, name)]


CORE_FILES = [
    'core/engine.js', 'core/rank.js', 'core/rank-history.js', 'core/rank-history.css',
    'core/comparison.js', 'core/comparison.css', 'core/year-strip.js', 'core/year-strip.css',
    'core/theme.js', 'core/coverage.js', 'core/faculty.js', 'core/styles.css',
    'core/state.js', 'core/data.js', 'core/controls.js', 'core/table.js', 'core/trends.js',
    'core/paper-details.js', 'core/details.js', 'core/compare-view.js', 'core/tooltips.js', 'core/localization.js',
]


def faculty_files(site):
    """Validate the optional faculty enrichment under its own artifact manifest."""
    root = site / 'faculty'
    if not root.exists():
        return []
    if root.is_symlink() or {p.name for p in root.iterdir()} != {'current.json', 'manifest.json'}:
        raise ValueError('Unexpected or incomplete faculty enrichment bundle')
    if any(p.is_symlink() or not p.is_file() for p in root.iterdir()):
        raise ValueError('Faculty bundle must contain regular files')
    manifest = json.loads((root / 'manifest.json').read_text())
    payload = json.loads((root / 'current.json').read_text())
    expected = manifest.get('artifacts', {}).get('current.json', {}).get('sha256')
    if expected != hashlib.sha256((root / 'current.json').read_bytes()).hexdigest():
        raise ValueError('Faculty manifest hash mismatch')
    if manifest.get('validation', {}).get('status') != 'passed':
        raise ValueError('Validated faculty evidence is required')
    if manifest.get('field') != 'ece' or payload.get('field') != 'ece' or payload.get('schema_version') != 1:
        raise ValueError('Invalid faculty field/schema')
    if not manifest.get('policy_id') or payload.get('policy_id') != manifest['policy_id']:
        raise ValueError('Faculty policy mismatch')
    metrics = {'us-ece-current-v3': 'ece_regular_faculty', 'us-ece-affiliated-v4': 'ece_affiliated_faculty', 'us-ece-affiliated-v5': 'ece_affiliated_faculty'}
    policy_id = manifest['policy_id']
    metric = payload.get('metric_id', 'ece_regular_faculty' if policy_id == 'us-ece-current-v3' else None)
    if policy_id not in metrics or metric != metrics[policy_id] or manifest.get('metric_id', metric) != metric:
        raise ValueError('Faculty metric/policy mismatch')
    seen = set()
    for school in payload.get('schools', []):
        iid = school.get('institution_id')
        if iid in seen or not re.fullmatch(r'https://openalex.org/I\d+', iid or ''):
            raise ValueError('Invalid or duplicate faculty institution')
        seen.add(iid)
        if type(school.get('headcount')) is not int or school['headcount'] < 0:
            raise ValueError('Unresolved faculty count in public bundle')
        incoming = school.get('incoming_headcount', 0)
        current = school.get('current_headcount', school['headcount'] - incoming) if type(incoming) is int else None
        if type(incoming) is not int or incoming < 0 or type(current) is not int or current < 0 or current + incoming != school['headcount']:
            raise ValueError('Invalid current/incoming faculty count breakdown')
        if school.get('policy_id') != manifest['policy_id']:
            raise ValueError('Faculty record policy mismatch')
        datetime.date.fromisoformat(school['observed_on'])
        if not school.get('roster_url', '').startswith('https://'):
            raise ValueError('Faculty count requires official source link')
    return ['faculty/current.json', 'faculty/manifest.json']


def release_record(field, site, revision, dirty, built):
    manifest_bytes = (site / 'data/manifest.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    return {'schema_version': 1, 'project': 'ecerankings' if field == 'ece' else f'ecerankings-{field}',
            'build_time': built.isoformat(), 'source_revision': revision, 'source_tree_dirty': dirty,
            'dataset_generated_at': manifest.get('generated_at'),
            'dataset_manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
            'latest_complete_calendar_year': manifest.get('latest_complete_year')}


def package(site, output, preview_locales=(), field=None):
    """Build every field's site into output/<field>/, or only `field`'s site into output."""
    if output.is_symlink() or (output.exists() and (
            not output.is_dir() or (any(output.iterdir()) and not (output / PACKAGE_MARKER).is_file()))):
        raise ValueError('Refusing to replace an existing directory not generated by this packager')
    public = ['index.html', '404.html', 'methodology.html', 'coverage.html', 'styles.css', 'main.js', 'unit-names.json',
              'coverage-data.json', 'bootstrap.json', 'favicon.svg', 'apple-touch-icon.png', '_headers', 'robots.txt', 'sitemap.xml']
    public += CORE_FILES
    registry, data = data_files(site)
    public += data
    public += faculty_files(site)
    public += sister_files(site)
    public += institution_pages(site)
    for relative in public:
        if relative.split('/')[0] not in SISTER_SITES:
            check_asset(site / relative, relative)
    check_data(site, registry, data)
    check_prerendered(site)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ecerankings-package-', dir=output.parent) as tmp:
        stage, sites = pathlib.Path(tmp) / 'public', pathlib.Path(tmp) / 'sites'
        for relative in public:
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(site / relative, destination)
        try:
            revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError):
            revision = None
        try:
            dirty = bool(subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=normal'], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip())
        except (OSError, subprocess.CalledProcessError):
            dirty = None
        built = datetime.datetime.now(datetime.timezone.utc)
        codes = set()
        if (site / 'locales').is_dir():
            html_files = [relative for relative in public if relative.endswith('.html')]
            localized = install_localizations(site, stage, built.isoformat(), preview_locales, html_files=html_files)
            for relative in ['index.html', 'sitemap.xml', *localized]:
                check_asset(stage / relative, relative)
            codes = {relative.split('/')[0] for relative in localized}
        elif preview_locales:
            raise ValueError('The source site has no locale catalogs')
        stamp_pages(stage, built)
        split_sites(stage, sites, codes)
        for name in ('ece', *SISTER_SITES):
            source = site if name == 'ece' else site / name
            (sites / name / 'llms.txt').write_text(llms_text(name, source), encoding='utf-8')
            release = release_record(name, source, revision, dirty, built)
            (sites / name / 'version.json').write_text(json.dumps(release, indent=2) + '\n')
            (sites / name / PACKAGE_MARKER).write_text('Generated by pipeline/package_site.py\n')
        (sites / PACKAGE_MARKER).write_text('Generated by pipeline/package_site.py\n')
        install_package_atomic(sites / field if field else sites, output)
    files = [path for path in output.rglob('*') if path.is_file() and path.name != PACKAGE_MARKER]
    return len(files), sum(path.stat().st_size for path in files)


STAMP = re.compile(r'<p class="stamp"( id="data-stamp")?>(?:Updated [^<·]*?)?(?=(?: ·|</p>))')


def stamp_pages(stage, deployed):
    """Date the packaged pages with this deployment; the sources keep the data date."""
    local = deployed.astimezone(zoneinfo.ZoneInfo('America/Los_Angeles'))
    text = f'Updated {local:%B} {local.day}, {local.year} at {local.hour % 12 or 12}:{local:%M %p} {local.tzname()}'

    def replacement(match):
        # data-deployed stops engine.js from putting the data date back.
        marker = f'{match[1]} data-deployed' if match[1] else ''
        return f'<p class="stamp"{marker}>{text}'

    for page in stage.rglob('*.html'):
        html = page.read_text(encoding='utf-8')
        stamped = STAMP.sub(replacement, html)
        if stamped != html:
            page.write_text(stamped, encoding='utf-8')


def install_package_atomic(stage, output):
    """Atomically install a staged package into output, preserving rollback state."""
    backup = None
    if output.exists():
        backup = output.parent / f"{output.name}-backup-{datetime.datetime.now().strftime('%Y%m%d%H%M%S%f')}"
        output.rename(backup)
    try:
        stage.rename(output)
    except Exception:
        if backup and backup.exists() and not output.exists():
            backup.rename(output)
        raise
    else:
        if backup and backup.exists():
            shutil.rmtree(backup)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_field_argument(parser, default="ece")
    parser.add_argument('--all-fields', action='store_true',
                        help="Write every field's site, each into its own directory under --out")
    parser.add_argument('--site', type=pathlib.Path, default=ROOT / 'site',
                        help='Root directory of the static source site (default: site)')
    parser.add_argument('--out', type=pathlib.Path, default=ROOT / 'dist',
                        help='Directory to write packaged site distribution (default: dist)')
    parser.add_argument('--preview-locale', action='append', default=[],
                        help='Include a pilot locale in a local package (repeatable)')
    args = parser.parse_args()
    site_path, output = args.site.resolve(), args.out.resolve()

    if output == site_path or output in site_path.parents or site_path in output.parents:
        parser.error('Output must be separate from the source site')

    files, size = package(site_path, output, args.preview_locale, None if args.all_fields else get_field(args.field).id)
    print(f'Packaged {files} validated public files ({size / 1024 / 1024:.1f} MiB) into {output}')


if __name__ == '__main__':
    main()
