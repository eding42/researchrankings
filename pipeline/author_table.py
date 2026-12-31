"""Build author-info.csv on every core.

The author table is most of a release: millions of rows, far more than the
institution tables. Merging it in one process left the other cores idle, so
workers do it in three steps and the reducing process never holds a row:

1. spool():  each venue's worker splits its rows by author, one file per shard.
2. _merge(): a shard adds up its authors' rows, venue by venue, and stores the
             sums grouped by credit.
3. _write(): each run of credits is sorted and written; the runs are then
             joined in order.

The shard and run counts cannot change the result. An author's rows all meet in
one shard, where venues are added in sorted order, as a single process would.
"""
import collections
import csv
import marshal
import math
import os
import shutil
import tempfile
import zlib
from pathlib import Path

COLUMNS = ['author_id', 'author_name', 'institution_id', 'institution_name', 'area', 'year', 'adjusted_count']
SHARDS = 32
RUNS = 32


def _band(credit):
    """A coarse step of the credit scale: more credit never has a lower band."""
    return math.floor(math.log2(credit) * 64) if credit > 0 else -10**9


def spool(folder, venue, rows, names):
    """Write one venue's {(author, area, year, institution): credit} rows, split by author."""
    shards = [[] for _ in range(SHARDS)]
    for (author, area, year, inst), credit in rows.items():
        shards[zlib.crc32((author or '').encode()) % SHARDS].append(
            (author, area, year, inst, credit, names[author] if author else ''))
    target = Path(folder) / venue
    target.mkdir(parents=True)
    for index, shard in enumerate(shards):
        (target / str(index)).write_bytes(marshal.dumps(shard))


def _merge(folder, venues, index):
    """Sum one shard. Returns where each band's rows are in its file, and how many."""
    totals, names = {}, {}
    for venue in venues:
        for author, area, year, inst, credit, name in marshal.loads((Path(folder) / venue / str(index)).read_bytes()):
            key = (author, area, year, inst)
            totals[key] = totals[key] + credit if key in totals else credit
            names[author] = name  # the last venue's spelling, as in the reducer
    bands = collections.defaultdict(list)
    for (author, area, year, inst), credit in totals.items():
        # Rows without an author ID combine many people, so no one name fits.
        bands[_band(credit)].append((-credit, author or '', area, year, inst, names[author] if author else ''))
    places = {}
    with open(Path(folder) / f'merged-{index}', 'wb') as handle:
        for band, rows in bands.items():
            start = handle.tell()
            handle.write(marshal.dumps(rows))
            places[band] = (start, handle.tell() - start, len(rows))
    return places


def _write(folder, path, pieces, inst_names, header):
    """Sort and write one run of credits."""
    rows = []
    for index, start, length in pieces:
        with open(Path(folder) / f'merged-{index}', 'rb') as handle:
            handle.seek(start)
            rows += marshal.loads(handle.read(length))
    rows.sort()
    with open(path, 'w', newline='') as handle:
        out = csv.writer(handle)
        if header:
            out.writerow(COLUMNS)
        out.writerows([author, name, inst, inst_names[inst], area, year, round(-credit, 5)]
                      for credit, author, area, year, inst, name in rows)


def _runs(places):
    """Cut the bands, from most credit to least, into runs of about equal length."""
    sizes = collections.Counter()
    for shard in places:
        for band, (_, _, count) in shard.items():
            sizes[band] += count
    runs, size = [[]], 0
    for band in sorted(sizes, reverse=True):
        if size >= sum(sizes.values()) / RUNS:
            runs.append([])
            size = 0
        runs[-1] += [(index, *shard[band][:2]) for index, shard in enumerate(places) if band in shard]
        size += sizes[band]
    return runs


class AuthorTable:
    """merge() once every venue is spooled, write() once every institution is named, then finish()."""

    def __init__(self):
        self._temporary = tempfile.TemporaryDirectory(prefix='ecerankings-authors-')
        self.spool = self._temporary.name

    def merge(self, submit, venues):
        self._merging = [submit(_merge, self.spool, sorted(venues), index) for index in range(SHARDS)]

    def write(self, submit, path, inst_names):
        self.path = Path(path)
        runs = _runs([future.result() for future in self._merging])
        self._parts = [self.path.with_name(f'{self.path.name}.part{number}') for number in range(len(runs))]
        self._writing = [submit(_write, self.spool, part, pieces, inst_names, number == 0)
                         for number, (part, pieces) in enumerate(zip(self._parts, runs))]

    def finish(self):
        try:
            for future in self._writing:
                future.result()
            os.replace(self._parts[0], self.path)
            with open(self.path, 'ab') as whole:
                for part in self._parts[1:]:
                    with open(part, 'rb') as handle:
                        shutil.copyfileobj(handle, whole, 1 << 20)
                    part.unlink()
        finally:
            self._temporary.cleanup()
