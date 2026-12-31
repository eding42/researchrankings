import csv
import random
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import scan_pool
from aggregation_runtime import file_pool
from author_table import COLUMNS, AuthorTable, spool


def reference(venues, inst_names):
    """The table as one process builds it: add in venue order, then sort by credit and identity."""
    totals, names = defaultdict(float), {}
    for venue in sorted(venues):
        rows, venue_names = venues[venue]
        for key, credit in rows.items():
            totals[key] += credit
        names.update(venue_names)
    rows = sorted(totals.items(), key=lambda row: (-row[1], row[0][0] or '', *row[0][1:]))
    return [COLUMNS] + [[author or '', names[author] if author else '', inst, inst_names[inst], area, str(year),
                         str(round(credit, 5))] for (author, area, year, inst), credit in rows]


class AuthorTableTests(unittest.TestCase):
    def test_every_worker_count_gives_the_single_process_table(self):
        pick = random.Random(7)
        inst_names = {f'I{n}': f'Üniversity {n}, "Main"' for n in range(5)}
        venues = {}
        for venue in ('b', 'a', 'c'):
            rows = {(pick.choice([None, *(f'A{n}' for n in range(60))]), pick.choice(['x', 'y']),
                     2020 + pick.randrange(3), f'I{pick.randrange(5)}'): 1 / pick.randrange(1, 9) for _ in range(400)}
            # The same author is spelled differently in each venue; the last venue wins.
            venues[venue] = rows, {key[0]: f'{key[0]} in {venue}' for key in rows}
        for workers in (1, 3):
            with self.subTest(workers=workers), tempfile.TemporaryDirectory() as tmp:
                table = AuthorTable()
                for venue, (rows, names) in venues.items():
                    spool(table.spool, venue, rows, names)
                path = Path(tmp, 'author-info.csv')
                with file_pool(workers) as submit:
                    table.merge(submit, venues)
                    table.write(submit, path, inst_names)
                    table.finish()
                with path.open(newline='') as handle:
                    self.assertEqual(list(csv.reader(handle)), reference(venues, inst_names))
                self.assertEqual([p.name for p in Path(tmp).iterdir()], ['author-info.csv'])

    def test_no_authors_leaves_only_the_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            table, path = AuthorTable(), Path(tmp, 'author-info.csv')
            with file_pool(1) as submit:
                table.merge(submit, [])
                table.write(submit, path, {})
                table.finish()
            self.assertEqual(path.read_text().strip(), ','.join(COLUMNS))


def name_scan(args):
    cache, venue = args
    return Path(cache, venue, '2020', 'works.jsonl').read_text()


def job_scan(args):
    return args[1] * 2


def failing_scan(args):
    raise ValueError('broken venue')


class ScanPoolTests(unittest.TestCase):
    def test_scans_share_a_pool_and_keep_their_own_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            for venue in 'abc':
                folder = Path(tmp, venue, '2020')
                folder.mkdir(parents=True)
                (folder / 'works.jsonl').write_text(venue * 10)
            scans = {'names': (name_scan, None, (), 'cab'), 'jobs': (job_scan, None, (), range(4))}
            for workers in (1, 4):
                found = scan_pool.run_scans(scans, tmp, workers)
                self.assertEqual(found, {'names': {v: v * 10 for v in 'abc'}, 'jobs': {0: 0, 1: 2, 2: 4, 3: 6}})

    def test_a_failed_scan_stops_the_run(self):
        with self.assertRaisesRegex(ValueError, 'broken venue'):
            scan_pool.run_scans({'x': (failing_scan, None, (), 'abcd')}, '.', 2)


if __name__ == '__main__':
    unittest.main()
