import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from build_release import validate
from paper_details import validate_papers


class ReleaseValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name)
        self.registry = {'areas': {'a': {'name': 'Area', 'default_on': True,
                                         'venues': [{'key': 'journal'}]}}}

    def candidate(self):
        out = self.path / 'candidate'
        out.mkdir()
        (out / 'institutions.json').write_text(json.dumps({'I1': {'name': 'University', 'country': 'US'}}))
        (out / 'inst-area-year.csv').write_text('institution_id,institution_name,area,year,pub_count,adjusted_count\nI1,University,a,2025,1,0.5\n')
        (out / 'inst-venue-year.csv').write_text('institution_id,institution_name,area,venue,year,pub_count,adjusted_count\nI1,University,a,journal,2025,1,0.5\n')
        (out / 'author-info.csv').write_text('author_id,institution_id,area,year,adjusted_count\nA1,I1,a,2025,0.5\n')
        (out / 'a.json').write_text(json.dumps([{'i': 'I1', 'n': 'University', 'y': 2025, 'p': 1, 'a': .5}]))
        (out / 'a').mkdir()
        (out / 'a/journal.json').write_text((out / 'a.json').read_text())
        return out

    def test_valid_candidate_reconciles(self):
        self.assertEqual(validate(self.candidate(), self.registry)['status'], 'passed')

    def test_a_dead_venue_in_an_otherwise_healthy_area_blocks_release(self):
        self.registry['areas']['a']['venues'].append({'key': 'missing'})
        with self.assertRaisesRegex(ValueError, 'venues with no credit'):
            validate(self.candidate(), self.registry)

    def test_json_paper_count_must_match_csv(self):
        out = self.candidate()
        rows = json.loads((out / 'a.json').read_text())
        rows[0]['p'] = 100
        (out / 'a.json').write_text(json.dumps(rows))
        with self.assertRaisesRegex(ValueError, 'JSON differs'):
            validate(out, self.registry)

    def test_paper_evidence_reconciles_by_venue_and_area(self):
        out = self.candidate()
        path = out / 'papers/a/2025.json'
        path.parent.mkdir(parents=True)
        payload = {'p': [['doi:10.1000/example', 'Example', 'journal', ['Author'], None]],
                   'i': {'I1': [[0, .5, [0]]]}}
        path.write_text(json.dumps(payload))
        self.assertEqual(validate_papers(out, self.registry), 1)

        venue = out / 'inst-venue-year.csv'
        venue.write_text(venue.read_text().replace(',0.5', ',0.4'))
        with self.assertRaisesRegex(ValueError, 'credit disagree'):
            validate_papers(out, self.registry)
        venue.write_text(venue.read_text().replace(',0.4', ',0.5'))

        payload['i']['I1'][0][1] = .4
        path.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, 'credit disagree'):
            validate_papers(out, self.registry)

        path.unlink()
        with self.assertRaisesRegex(ValueError, 'does not cover'):
            validate_papers(out, self.registry)

    def test_parallel_paper_validation_reports_a_bad_file(self):
        out = self.path / 'papers-only'
        rows = {2024: .5, 2025: .5}
        (out / 'papers/a').mkdir(parents=True)
        (out / 'inst-area-year.csv').write_text('institution_id,area,year,pub_count,adjusted_count\n' + ''.join(
            f'I1,a,{year},1,{credit}\n' for year, credit in rows.items()))
        (out / 'inst-venue-year.csv').write_text('institution_id,area,venue,year,pub_count,adjusted_count\n' + ''.join(
            f'I1,a,journal,{year},1,{credit}\n' for year, credit in rows.items()))
        for year, credit in rows.items():
            (out / f'papers/a/{year}.json').write_text(json.dumps(
                {'p': [['doi:10.1000/example', 'Example', 'journal', ['Author'], None]], 'i': {'I1': [[0, credit, [0]]]}}))
        self.assertEqual(validate_papers(out, self.registry, workers=2), 2)
        bad = out / 'papers/a/2025.json'
        bad.write_text(bad.read_text().replace('0.5', '0.4'))
        with self.assertRaisesRegex(ValueError, 'credit disagree.*2025'):
            validate_papers(out, self.registry, workers=2)

    def test_author_credit_must_reconcile(self):
        out = self.candidate()
        (out / 'author-info.csv').write_text('author_id,institution_id,area,year,adjusted_count\nA1,I1,a,2025,0.9\n')
        with self.assertRaisesRegex(ValueError, 'Author and area credit'):
            validate(out, self.registry)

    def test_venue_json_must_match_csv(self):
        out = self.candidate()
        (out / 'a/journal.json').write_text('[]')
        with self.assertRaisesRegex(ValueError, 'Venue JSON is incomplete'):
            validate(out, self.registry)

    def test_duplicate_venue_credit_fails(self):
        out = self.candidate()
        path = out / 'inst-venue-year.csv'
        path.write_text(path.read_text() + path.read_text().splitlines()[-1] + '\n')
        with self.assertRaisesRegex(ValueError, 'Duplicate or invalid venue'):
            validate(out, self.registry)


if __name__ == '__main__':
    unittest.main()
