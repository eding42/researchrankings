import csv
import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
import aggregate_biosciences as bio  # noqa: E402
import author_release  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


class AuthorReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sets = {}
        for field in author_release.FIELDS:
            self.publish(field, 'v1', f'{field} one\n'.encode())
        for name, value in (('dataset', lambda field: self.sets[field][0]), ('rebuild', self.rebuild)):
            patcher = patch.object(author_release, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.first = self.root / 'first'
        author_release.build(None, self.first)
        self.rebuilt = []

    def publish(self, field, version, content, approved=None):
        self.sets[field] = ({'dataset_generated_at': version, 'approved_sha256': approved or sha(content)}, content)

    def rebuild(self, field, out):
        getattr(self, 'rebuilt', []).append(field)
        out.mkdir(parents=True)
        path = out / author_release.NAME
        path.write_bytes(self.sets[field][1])
        return path

    def read(self, release, field):
        return gzip.decompress((release / author_release.asset(field)).read_bytes())

    def test_only_changed_fields_are_rebuilt_and_the_rest_carried_forward(self):
        self.publish('biology', 'v2', b'biology two\n')
        self.assertEqual(author_release.outdated(author_release.read_index(self.first)), ['biology'])
        out = self.root / 'second'
        self.assertEqual(author_release.build(self.first, out), ['biology'])
        self.assertEqual(self.rebuilt, ['biology'])
        self.assertEqual(self.read(out, 'biology'), b'biology two\n')
        self.assertEqual(self.read(out, 'ece'), b'ece one\n')
        for line in (out / 'SHA256SUMS').read_text().splitlines():
            digest, name = line.split('  ')
            self.assertEqual(sha((out / name).read_bytes()), digest)
        self.assertEqual(author_release.outdated(author_release.read_index(out)), [])

    def test_a_rebuild_that_differs_from_the_approved_hash_is_refused(self):
        self.publish('ece', 'v2', b'unexpected\n', approved=sha(b'approved\n'))
        with self.assertRaisesRegex(ValueError, 'expected'):
            author_release.build(self.first, self.root / 'second')

    def test_new_data_without_an_approved_hash_is_refused(self):
        self.publish('biology', 'v2', b'x\n')
        self.sets['biology'][0]['approved_sha256'] = None
        with self.assertRaisesRegex(ValueError, 'no approved'):
            author_release.build(self.first, self.root / 'second')

    def test_verify_compares_a_current_field_with_the_last_release(self):
        self.assertEqual(author_release.build(self.first, self.root / 'same', verify=['ece']), [])
        self.assertEqual(self.rebuilt, ['ece'])
        self.sets['ece'] = (self.sets['ece'][0], b'drifted\n')
        with self.assertRaisesRegex(ValueError, 'ece'):
            author_release.build(self.first, self.root / 'drift', verify=['ece'])

    def test_damaged_previous_file_is_refused(self):
        (self.first / author_release.asset('ece')).write_bytes(gzip.compress(b'damaged\n'))
        with self.assertRaisesRegex(ValueError, 'damaged'):
            author_release.build(self.first, self.root / 'second')

    def test_biology_author_credit_adds_up_and_unidentified_rows_have_no_name(self):
        school = [{'id': 'https://openalex.org/I136199984', 'display_name': 'Harvard University',
                   'type': 'education', 'country_code': 'US'}]
        work = {'id': 'W1', 'doi': '10.1/a', 'title': 'A study of cells', 'publication_year': 2024, 'type': 'article',
                'authorships': [{'author_id': 'A1', 'author_name': 'Ada', 'institutions': school},
                                {'author_id': None, 'author_name': 'Someone', 'institutions': school}]}
        path = self.root / 'cache/venue/2024/works.jsonl'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(work) + '\n')
        areas = self.root / 'areas.json'
        areas.write_text(json.dumps({'areas': {k: {'name': k, 'venues': [{'key': 'venue'}]} for k in ('x', 'y')}}))
        out = self.root / 'bio'
        for everything in (False, True):
            bio.run_aggregation(str(self.root / 'cache'), str(areas), str(out), include_non_education=everything)
        with (out / 'author-info.csv').open(newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual({(r['author_id'], r['author_name'], r['area'], r['adjusted_count']) for r in rows},
                         {('A1', 'Ada', 'x', '0.5'), ('', '', 'x', '0.5'), ('A1', 'Ada', 'y', '0.5'), ('', '', 'y', '0.5')})
        self.assertEqual(len(rows), 4)


if __name__ == '__main__':
    unittest.main()
