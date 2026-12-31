import datetime
import json
import pathlib
import sys
import tempfile
import unittest
import hashlib
from types import SimpleNamespace
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from build_release import latest_complete_year
from fields import load_fields
from package_site import package, stamp_pages, PACKAGE_MARKER, CORE_FILES
from prepare_refresh import preserve_paper_evidence, collection_evidence
import promote_release as promotion
import aggregate


class DefaultWindowTests(unittest.TestCase):
    def test_a_new_calendar_year_does_not_move_the_default_window(self):
        for field in load_fields().values():
            for day in (datetime.date(2026, 12, 31), datetime.date(2027, 1, 1), datetime.date(2030, 6, 1)):
                self.assertEqual(latest_complete_year(field, day), min(day.year - 1, field.default_end_year))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name)
        self.registry = {'areas': {'a': {'name': 'Area', 'default_on': True,
                                         'venues': [{'key': 'journal'}]}}}

    def write_bootstrap(self, site_dir, manifest_path):
        digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        manifest = json.loads(manifest_path.read_text())
        lcy = manifest.get('latest_complete_year')
        payload = {
            'v': 1,
            'manifest_sha256': digest,
            'lcy': lcy,
            'gen': '2026-12-24T00:00:00+00:00',
            'region': 'US',
            'from': lcy - 9 if isinstance(lcy, int) else None,
            'to': lcy,
            'countries': [],
            'areas': {'a': {'n': 'Area', 'c': 'Other', 'd': 1, 'e': None, 'v': [['journal', 'journal']]}},
            'paperYears': {},
            'inst': [],
            'ys': {'a': []},
            'data': {'a': [[], [], [], []]},
        }
        (site_dir / 'bootstrap.json').write_text(json.dumps(payload))

    def add_sister_sites(self, site):
        for name in ('biology', 'earth-space'):
            (site / name / 'data').mkdir(parents=True)
            files = {'areas.json': json.dumps(self.registry), 'institutions.json': '{}', 'a.json': '[]'}
            for file, text in files.items():
                (site / name / 'data' / file).write_text(text)
            manifest = site / name / 'data/manifest.json'
            manifest.write_text(json.dumps({
                'latest_complete_year': 2025,
                'validation': {'status': 'passed'},
                'artifacts': {file: {'sha256': hashlib.sha256(text.encode()).hexdigest()}
                              for file, text in files.items()}}))
            self.write_bootstrap(site / name, manifest)
            digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
            (site / name / 'index.html').write_text(f'<tbody id="ranking-body" data-prerender="{digest}">')
        for name in CORE_FILES:
            target = site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('fixture')
        for root in (site, site / 'biology', site / 'earth-space'):
            (root / 'institution/example').mkdir(parents=True)
            (root / 'institution/index.html').write_text('fixture')
            (root / 'institution/example/index.html').write_text('fixture')

    def test_packager_preserves_unrelated_existing_directory(self):
        out = self.path / 'unrelated'
        out.mkdir()
        sentinel = out / 'keep.txt'
        sentinel.write_text('preserve')
        with self.assertRaisesRegex(ValueError, 'Refusing to replace'):
            package(self.path / 'not-read', out)
        self.assertEqual(sentinel.read_text(), 'preserve')

    def test_package_hash_failure_preserves_previous_package(self):
        site, out = self.path / 'site', self.path / 'public'
        (site / 'data').mkdir(parents=True)
        (site / 'data/areas.json').write_text(json.dumps(self.registry))
        (site / 'data/institutions.json').write_text('{}')
        (site / 'data/a.json').write_text('[]')
        for name in ['index.html', '404.html', 'methodology.html', 'coverage.html', 'styles.css', 'main.js', 'unit-names.json',
                     'coverage-data.json', 'bootstrap.json', 'favicon.svg', 'apple-touch-icon.png', '_headers', 'robots.txt', 'sitemap.xml']:
            (site / name).write_text('fixture')
        self.add_sister_sites(site)
        (site / 'data/manifest.json').write_text(json.dumps({'latest_complete_year': 2025, 'validation': {'status': 'passed'}, 'artifacts': {}}))
        out.mkdir()
        (out / PACKAGE_MARKER).write_text('generated')
        (out / 'index.html').write_text('previous release')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            package(site, out)
        self.assertEqual((out / 'index.html').read_text(), 'previous release')

    def test_packager_refuses_a_ranking_prerendered_from_other_data(self):
        site, out = self.path / 'site', self.path / 'public'
        (site / 'data').mkdir(parents=True)
        files = {'areas.json': json.dumps(self.registry), 'institutions.json': '{}', 'a.json': '[]', 'a/journal.json': '[]'}
        (site / 'data/a').mkdir()
        for name, text in files.items():
            (site / 'data' / name).write_text(text)
        for name in ['index.html', '404.html', 'methodology.html', 'coverage.html', 'styles.css', 'main.js', 'unit-names.json',
                     'coverage-data.json', 'favicon.svg', 'apple-touch-icon.png', '_headers', 'robots.txt', 'sitemap.xml']:
            (site / name).write_text('fixture')
        self.add_sister_sites(site)
        manifest = site / 'data/manifest.json'
        manifest.write_text(json.dumps({'latest_complete_year': 2025, 'validation': {'status': 'passed'}, 'artifacts': {
            name: {'sha256': hashlib.sha256(text.encode()).hexdigest()} for name, text in files.items()}}))
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        (site / 'index.html').write_text(f'<tbody id="ranking-body" data-prerender="{digest}">')
        with self.assertRaisesRegex(ValueError, 'Missing required public asset: bootstrap.json'):
            package(site, out)
        (site / 'bootstrap.json').write_text(json.dumps({'v': 1, 'manifest_sha256': '0' * 64}))
        with self.assertRaisesRegex(ValueError, 'bootstrap.json is out of date'):
            package(site, out)
        self.write_bootstrap(site, manifest)
        (site / 'index.html').write_text(f'<tbody id="ranking-body" data-prerender="{"0" * 64}">')
        with self.assertRaisesRegex(ValueError, 'out of date'):
            package(site, out)
        (site / 'index.html').write_text(f'<tbody id="ranking-body" data-prerender="{digest}">')
        package(site, out)
        self.assertTrue((out / 'ece/index.html').is_file())
        self.assertTrue((out / 'ece/bootstrap.json').is_file())
        self.assertFalse((out / 'ece/biology').exists())
        self.assertTrue((out / 'biology/bootstrap.json').is_file())
        self.assertTrue((out / 'earth-space/bootstrap.json').is_file())
        self.assertTrue((out / 'biology/index.html').is_file())
        self.assertTrue((out / 'ece/institution/example/index.html').is_file())
        self.assertTrue((out / 'earth-space/data/manifest.json').is_file())
        # Stale sister bootstrap is also rejected.
        (site / 'biology/bootstrap.json').write_text(json.dumps({'v': 1, 'manifest_sha256': '0' * 64}))
        with self.assertRaisesRegex(ValueError, 'bootstrap.json is out of date'):
            package(site, out)
        self.write_bootstrap(site / 'biology', site / 'biology/data/manifest.json')
        # Every field's ranking must match its own data.
        page = (site / 'biology/index.html').read_text()
        (site / 'biology/index.html').write_text(f'<tbody id="ranking-body" data-prerender="{"0" * 64}">')
        with self.assertRaisesRegex(ValueError, 'biology/index.html ranking is out of date'):
            package(site, out)
        (site / 'biology/index.html').write_text(page)
        # Release CSVs sit beside the data but are never published.
        (site / 'biology/data/inst-area-year.csv').write_text('x')
        package(site, out)
        self.assertFalse((out / 'biology/data/inst-area-year.csv').exists())
        (site / 'biology/notes.txt').write_text('x')
        with self.assertRaisesRegex(ValueError, 'Unexpected file in sister site'):
            package(site, out)
        (site / 'biology/notes.txt').unlink()
        (site / 'earth-space/data/a.json').write_text('[{"i": "x"}]')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            package(site, out)

    def test_packaged_pages_are_dated_with_the_deployment(self):
        pages = {
            'index.html': '<p class="stamp" id="data-stamp">Updated December 6, 2026 at 1:00 PM PST</p>',
            'sister.html': '<p class="stamp" id="data-stamp"></p>',
            'school.html': '<p class="stamp">Updated December 6, 2026 at 1:00 PM PST · <a href="#">Report</a></p>',
        }
        for name, html in pages.items():
            (self.path / name).write_text(html, encoding='utf-8')
        stamp_pages(self.path, datetime.datetime(2026, 7, 5, 7, 5, tzinfo=datetime.timezone.utc))
        got = {name: (self.path / name).read_text(encoding='utf-8') for name in pages}
        text = 'Updated July 5, 2026 at 12:05 AM PDT'
        marked = f'<p class="stamp" id="data-stamp" data-deployed>{text}</p>'
        self.assertEqual(got['index.html'], marked)
        self.assertEqual(got['sister.html'], marked)
        self.assertEqual(got['school.html'], f'<p class="stamp">{text} · <a href="#">Report</a></p>')

    def test_biology_promotion_requires_the_approved_rules_and_matching_artifact(self):
        rules = self.path / promotion.get_field('biology').institution_umbrellas
        rules.parent.mkdir()
        rules.write_text('approved rules')
        digest = promotion.digest(rules)
        manifest = {
            'field': 'biology',
            'input_hashes': {'institution_umbrellas': digest},
            'artifacts': {promotion.RELEASE_ARTIFACT: {'sha256': digest}},
        }
        with patch.object(promotion, 'ROOT', self.path):
            promotion.check_inputs(manifest)
            with self.assertRaisesRegex(ValueError, 'preview cannot be promoted'):
                promotion.check_inputs({**manifest, 'scenario': 'preview'})
            with self.assertRaisesRegex(ValueError, 'omits the approved'):
                promotion.check_inputs({**manifest, 'input_hashes': {}})
            with self.assertRaisesRegex(ValueError, 'matching umbrella rules artifact'):
                promotion.check_inputs({**manifest, 'artifacts': {}})
            with self.assertRaisesRegex(ValueError, 'Curated input changed'):
                promotion.check_inputs({**manifest, 'field': 'earth-space'})
            rules.write_text('changed rules')
            with self.assertRaisesRegex(ValueError, 'Curated input changed'):
                promotion.check_inputs(manifest)

    def test_profile_affiliations_cannot_be_carried_into_historical_evidence(self):
        old = {'source': 'semanticscholar', 'authorships': [{'author_name': 'Author', 'raw_affiliations': ['Current University']}]}
        fresh = {'authorships': [{'author_name': 'Author', 'raw_affiliations': [], 'institutions': []}]}
        result, retained = preserve_paper_evidence(fresh, old)
        self.assertEqual(result, fresh)
        self.assertEqual(retained, 0)

    def test_initials_and_diacritics_retain_verified_paper_affiliations(self):
        old = {'doi': '10.1/example', 'title': 'A research paper',
               'authorships': [{'author_name': 'Sun-Yuan Kung', 'institutions': [{'id': 'I1'}]},
                              {'author_name': 'Daniel Ménard', 'institutions': [{'id': 'I2'}]}]}
        fresh = {'doi': 'https://doi.org/10.1/example', 'title': 'A research paper',
                 'authorships': [{'author_name': 'S. Y. Kung', 'institutions': [], 'raw_affiliations': []},
                                {'author_name': 'D. Menard', 'institutions': [], 'raw_affiliations': []}]}
        result, retained = preserve_paper_evidence(fresh, old)
        self.assertEqual(retained, 2)
        self.assertEqual([a['institutions'][0]['id'] for a in result['authorships']], ['I1', 'I2'])
        self.assertFalse(fresh['authorships'][0]['institutions'])

    def test_ambiguous_initials_do_not_assign_an_affiliation(self):
        old = {'doi': '10.1/example', 'title': 'A research paper',
               'authorships': [{'author_name': 'John Smith', 'institutions': [{'id': 'I1'}]},
                              {'author_name': 'Jane Smith', 'institutions': [{'id': 'I2'}]}]}
        fresh = {'doi': '10.1/example', 'title': 'A research paper',
                 'authorships': [{'author_name': 'J. Smith', 'institutions': [], 'raw_affiliations': []}]}
        result, retained = preserve_paper_evidence(fresh, old)
        self.assertEqual(result, fresh)
        self.assertEqual(retained, 0)

    def test_reconciled_affiliations_keep_the_new_complete_byline(self):
        old = {'doi': '10.1/example', 'title': 'A research paper',
               'authorships': [{'author_name': 'Alice Jones', 'institutions': [{'id': 'I1'}]}]}
        fresh = {'doi': '10.1/example', 'title': 'A research paper',
                 'authorships': [{'author_name': 'Alice Jones', 'institutions': [], 'raw_affiliations': []},
                                {'author_name': 'Bob Green', 'institutions': [], 'raw_affiliations': []}]}
        result, retained = preserve_paper_evidence(fresh, old)
        self.assertEqual(retained, 1)
        self.assertEqual(len(result['authorships']), 2)
        self.assertEqual(result['authorships'][0]['institutions'], [{'id': 'I1'}])
        self.assertFalse(result['authorships'][1]['institutions'])

    def test_prior_affiliations_require_paper_identity_and_matching_middle_names(self):
        old = {'doi': '10.1/example', 'title': 'A research paper',
               'authorships': [{'author_name': 'John Michael Smith', 'institutions': [{'id': 'I1'}]}]}
        fresh = {'doi': '10.1/example', 'title': 'A research paper',
                 'authorships': [{'author_name': 'John Robert Smith', 'institutions': [], 'raw_affiliations': []}]}
        self.assertEqual(preserve_paper_evidence(fresh, old)[1], 0)
        fresh['authorships'][0]['author_name'] = 'John Michael Smith'
        fresh['doi'] = '10.1/different'
        self.assertEqual(preserve_paper_evidence(fresh, old)[1], 0)
        fresh['doi'] = old['doi']
        fresh['title'] = 'An unrelated publication'
        self.assertEqual(preserve_paper_evidence(fresh, old)[1], 0)

    def test_current_explicit_raw_affiliation_is_not_overridden_by_prior_resolution(self):
        old = {'doi': '10.1/example', 'title': 'A research paper',
               'authorships': [{'author_name': 'Alice Jones', 'institutions': [{'id': 'I1'}]}]}
        fresh = {'doi': '10.1/example', 'title': 'A research paper',
                 'authorships': [{'author_name': 'A. Jones', 'institutions': [],
                                  'raw_affiliations': ['Current provider affiliation']}]}
        result, retained = preserve_paper_evidence(fresh, old)
        self.assertEqual(retained, 0)
        self.assertEqual(result, fresh)

    def test_repaired_collection_errors_are_not_final_gaps(self):
        path = self.path / 'collection.json'
        manifest = {'years': {'journal': {'2025': {'status': 'complete'}}},
                    'errors': [{'venue': 'journal', 'year': 2025, 'error': 'old failure'},
                               {'venue': 'journal', 'year': 2026, 'error': 'still incomplete'}]}
        path.write_text(json.dumps(manifest))
        result = collection_evidence('journals', path, manifest)
        self.assertEqual(result['status_counts'], {'complete': 1, 'blocked': 1})
        self.assertEqual([(r['year'], r['reason']) for r in result['unresolved_scopes']],
                         [(2026, 'still incomplete')])


if __name__ == '__main__':
    unittest.main()
