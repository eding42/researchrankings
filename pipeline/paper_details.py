"""Export and reconcile the paper evidence collected by the ranking kernel."""
import collections
import concurrent.futures
import csv
import html
import json
import math
import multiprocessing
from pathlib import Path
import re
import tempfile

MAX_ASSET_BYTES = 25 * 1024 * 1024
PAPER_PATH = re.compile(r'papers/([a-zA-Z0-9_-]+)/(\d{4})\.json')
_TAG = re.compile(r'</?[a-zA-Z][^>]*>')


class PaperCollector:
    def __init__(self):
        self.years = collections.defaultdict(list)

    def __call__(self, year, work, identity, credits):
        title = html.unescape(_TAG.sub('', work.get('title') or '')).strip()
        # Indices preserve byline order even when two authors share a name.
        names = [html.unescape(a.get('author_name') or '').strip() for a in work['authorships']]
        source = None
        if not identity.startswith('doi:'):
            membership = work.get('membership') or {}
            evidence = work.get('evidence') or {}
            url = membership.get('membership_url') or evidence.get('openalex_id')
            if isinstance(url, str) and url.startswith('https://'):
                source = url
        self.years[str(year)].append((identity, title, names, credits, source))


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n',
                    encoding='utf-8')


def spool_papers(spool, venue, years):
    """Write one venue's evidence where the export can read it; return its years."""
    for year, records in years.items():
        _write(Path(spool) / venue / f'{year}.json', records)
    return list(years)


def _export_file(path, sources):
    papers = []
    institutions = collections.defaultdict(list)
    for venue, chunk in sources:
        for identity, title, names, credits, source in json.loads(chunk.read_text(encoding='utf-8')):
            index = len(papers)
            papers.append([identity, title, venue, names, source])
            for iid, (share, positions) in credits.items():
                institutions[iid].append([index, round(share, 10), positions])
    for entries in institutions.values():
        entries.sort(key=lambda entry: (-entry[1], entry[0]))
    _write(path, {'p': papers, 'i': dict(sorted(institutions.items()))})
    if path.stat().st_size > MAX_ASSET_BYTES:
        raise ValueError(f'Paper evidence exceeds the public asset limit: {path}')


def _run(workers, function, tasks):
    """Submit independent file tasks to spawned processes; None when run here instead."""
    if workers < 2 or len(tasks) < 2:
        for task in tasks:
            function(*task)
        return None, []
    pool = concurrent.futures.ProcessPoolExecutor(max_workers=min(workers, len(tasks)),
                                                  mp_context=multiprocessing.get_context('spawn'))
    return pool, [pool.submit(function, *task) for task in tasks]


def _wait(pool, futures):
    if pool is None:
        return
    try:
        for future in futures:
            future.result()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


class PaperExport:
    """Write the evidence files in the background while the caller writes its tables.

    Workers spool each venue's evidence to disk, so the reducing process never
    holds it. Call finish() before using the release.
    """
    def __init__(self, output, venue_areas, workers=1):
        self.output = Path(output)
        self.venue_areas = venue_areas
        self.workers = workers
        self._temporary = tempfile.TemporaryDirectory(prefix='ecerankings-papers-')
        self.spool = self._temporary.name
        self._pool, self._futures = None, []

    def collect(self, results):
        """Yield the credit tables, then start the export once every venue is in."""
        chunks = collections.defaultdict(list)
        for result in results:
            venue, years = result[-2:]
            for year in years:
                chunks[self.venue_areas[venue][0], year].append((venue, Path(self.spool) / venue / f'{year}.json'))
            yield result[:-2]
        self._pool, self._futures = _run(self.workers, _export_file, [
            (self.output / 'papers' / area / f'{year}.json', sources)
            for (area, year), sources in sorted(chunks.items())])

    def finish(self):
        try:
            _wait(self._pool, self._futures)
        finally:
            self._temporary.cleanup()


def _expected(path, by_venue):
    groups = collections.defaultdict(dict)
    with path.open(newline='', encoding='utf-8') as handle:
        for row in csv.DictReader(handle):
            key = (row['institution_id'], row['venue']) if by_venue else row['institution_id']
            groups[row['area'], int(row['year'])][key] = (int(row['pub_count']), float(row['adjusted_count']))
    return groups


def _reconcile(actual, expected, label):
    if actual.keys() != expected.keys():
        raise ValueError(f'Paper evidence has different institution or venue keys: {label}')
    for key, (count, score) in expected.items():
        shares = actual[key]
        # The aggregate CSV rounds to five places and individual shares to ten.
        if len(shares) != count or abs(math.fsum(shares) - score) > 5e-6 + count * 5e-11 + 1e-9:
            raise ValueError(f'Paper counts or credit disagree with aggregate: {label}, {key}')


def _validate_file(path, venues, expected_area, expected_venue):
    payload = json.loads(path.read_text(encoding='utf-8'))
    papers = payload['p']
    identities = set()
    for identity, title, venue, names, source in papers:
        key = (venue, identity)
        if (venue not in venues or key in identities or not identity or not isinstance(title, str)
                or not isinstance(names, list) or not all(isinstance(name, str) for name in names)
                or (source is not None and (not isinstance(source, str) or not source.startswith('https://')))):
            raise ValueError(f'Invalid or duplicate paper in {path}')
        identities.add(key)
    area_shares = collections.defaultdict(list)
    venue_shares = collections.defaultdict(list)
    paper_totals = collections.Counter()
    for iid, entries in payload['i'].items():
        seen = set()
        for index, share, positions in entries:
            if (type(index) is not int or not 0 <= index < len(papers) or index in seen
                    or type(share) not in (float, int) or not 0 < share <= 1
                    or not positions or positions != sorted(set(positions))
                    or any(type(pos) is not int or not 0 <= pos < len(papers[index][3]) for pos in positions)):
                raise ValueError(f'Invalid institutional paper credit in {path}: {iid}')
            seen.add(index)
            area_shares[iid].append(share)
            venue_shares[iid, papers[index][2]].append(share)
            paper_totals[index] += share
    if len(paper_totals) != len(papers) or any(total > 1 + 1e-7 for total in paper_totals.values()):
        raise ValueError(f'Invalid total paper credit in {path}')
    _reconcile(area_shares, expected_area, path)
    _reconcile(venue_shares, expected_venue, path)


def validate_papers(output, registry, workers=1):
    """Require complete evidence with the same counts and credit by area and venue."""
    expected_area = _expected(output / 'inst-area-year.csv', False)
    expected_venue = _expected(output / 'inst-venue-year.csv', True)
    files = {}
    for path in (output / 'papers').rglob('*.json'):
        match = PAPER_PATH.fullmatch(path.relative_to(output).as_posix())
        if not match:
            raise ValueError(f'Invalid paper evidence path: {path}')
        files[match[1], int(match[2])] = path
    if not files or files.keys() != expected_area.keys() or files.keys() != expected_venue.keys():
        raise ValueError('Paper evidence does not cover the aggregate area-years')
    _wait(*_run(workers, _validate_file, [
        (path, {venue['key'] for venue in registry['areas'][area]['venues']},
         expected_area[area, year], expected_venue[area, year])
        for (area, year), path in sorted(files.items())]))
    return len(files)
