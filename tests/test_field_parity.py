"""The three fields must stay level.

A field may differ from the others only where data/field-differences.json gives
the reason. An entry that no longer describes a difference also fails, so the
list stays true.
"""

import json
import re
import unittest
from pathlib import Path

from pipeline.fields import DEFAULT_FIELDS_DATA, load_fields

ROOT = Path(__file__).resolve().parents[1]
DIFFERENCES = json.loads((ROOT / 'data/field-differences.json').read_text(encoding='utf-8'))
SETTINGS = json.loads((ROOT / 'data/fields.json').read_text(encoding='utf-8'))['fields']
FIELDS = load_fields()

# What a field is called and where its files live, which differ by definition.
IDENTITY = {'id', 'name', 'short_name', 'description', 'site_dir', 'site_data_dir', 'areas_file', 'aliases'}
PAGE_IDENTITY = {'fieldId', 'exportPrefix', 'dataPath', 'bootstrapPath', 'methodologyHref'}
# Files in the ECE folder that serve all three sites.
SITE_WIDE = {'404.html', '_headers', 'robots.txt', 'sitemap.xml', 'llms.txt', 'core', 'locales'}
MISSING = object()


def site_dir(field):
    return ROOT / FIELDS[field].site_dir


def manifest(field):
    return json.loads((ROOT / FIELDS[field].site_data_dir / 'manifest.json').read_text(encoding='utf-8'))


def differing(values):
    """Keys whose value is not the same in every field."""
    keys = set().union(*values.values())
    return {key for key in keys
            if any(value.get(key, MISSING) != next(iter(values.values())).get(key, MISSING)
                   for value in values.values())}


def page_options(field):
    source = (site_dir(field) / 'main.js').read_text(encoding='utf-8')
    body = source.split('initRankingsApp({', 1)[1].rsplit('})', 1)[0]
    return dict(re.findall(r'^  (\w+): (.+),$', body, re.MULTILINE))


class TestFieldParity(unittest.TestCase):
    maxDiff = None

    def assertRecorded(self, found, section, advice):
        recorded = set(DIFFERENCES[section])
        self.assertEqual(
            sorted(found - recorded), [],
            f'The fields differ here without a recorded reason. {advice} '
            f'If the difference is intended, record why in data/field-differences.json under "{section}".')
        self.assertEqual(
            sorted(recorded - found), [],
            f'The fields no longer differ here. Remove the entry from data/field-differences.json under "{section}".')

    def test_every_recorded_difference_has_a_reason(self):
        for section, entries in DIFFERENCES.items():
            if section != 'description':
                for key, reason in entries.items():
                    self.assertTrue(reason.strip(), f'{section}.{key}')

    def test_settings(self):
        values = {field: {k: v for k, v in config.items() if k not in IDENTITY}
                  for field, config in SETTINGS.items()}
        self.assertRecorded(differing(values), 'settings', 'Give every field the same setting in data/fields.json.')

    def test_built_in_settings_match_the_file(self):
        self.assertEqual(DEFAULT_FIELDS_DATA, SETTINGS)

    def test_releases_share_code_and_inputs(self):
        manifests = {field: manifest(field) for field in FIELDS}
        advice = 'Rebuild and release every field, not only the one that was changed.'
        self.assertEqual(differing({f: m['code_hashes'] for f, m in manifests.items()}), set(),
                         f'The published fields were built with different code. {advice}')
        self.assertRecorded(differing({f: m['input_hashes'] for f, m in manifests.items()}),
                            'release_inputs', advice)
        for key in ('latest_complete_year', 'default_start_year', 'default_end_year'):
            self.assertEqual(len({m[key] for m in manifests.values()}), 1, key)

    def test_sites_have_the_same_files(self):
        other_sites = {site_dir(field) for field in FIELDS}
        files = {}
        for field in FIELDS:
            root, areas = site_dir(field), manifest_areas(field)
            names = {path.name for path in root.iterdir()
                     if path not in other_sites and not path.name.startswith('.')}
            names |= {f'data/{path.name}' for path in (root / 'data').iterdir()
                      if path.stem not in areas and not path.name.startswith('.')
                      and path.name != 'author-info.csv'}
            files[field] = dict.fromkeys(names, True)
        found = differing(files)
        self.assertEqual({name for name in found & SITE_WIDE if name not in files['ece']}, set())
        if found & SITE_WIDE:
            found = (found - SITE_WIDE) | {'site-wide'}
        self.assertRecorded(found, 'site_files', 'Add the missing page or data file to the other fields.')

    def test_every_area_has_scores_and_paper_lists(self):
        for field in FIELDS:
            data = ROOT / FIELDS[field].site_data_dir
            for area in manifest_areas(field):
                with self.subTest(field=field, area=area):
                    self.assertTrue((data / f'{area}.json').is_file(), 'no scores')
                    self.assertTrue(any((data / 'papers' / area).glob('*.json')), 'no paper lists')

    def test_every_field_has_school_pages(self):
        # A field may have more pages than the list shows: schools that left the top 100 keep theirs.
        recorded = json.loads((ROOT / 'data/institution-pages.json').read_text(encoding='utf-8'))
        listed = {}
        for field in FIELDS:
            folder = site_dir(field) / 'institution'
            self.assertEqual({page.parent.name for page in folder.glob('*/index.html')}, set(recorded[field].values()))
            listed[field] = (folder / 'index.html').read_text(encoding='utf-8').count('<li><span class="n">')
        self.assertEqual(set(listed.values()), {100}, listed)

    def test_page_options(self):
        options = {field: page_options(field) for field in FIELDS}
        for field, values in options.items():
            self.assertLessEqual(PAGE_IDENTITY, set(values), field)
            ranks_several_types = len(FIELDS[field].default_credit_types) > 1
            self.assertEqual(values['hasSectorFilter'], str(ranks_several_types).lower(), field)
        shared = {field: {k: v if v in ('true', 'false') else 'set'
                          for k, v in values.items() if k not in PAGE_IDENTITY}
                  for field, values in options.items()}
        self.assertRecorded(differing(shared), 'page_options', "Set the option in every field's main.js.")

    def test_page_elements(self):
        found = set()
        for page in ('index.html', 'methodology.html', 'coverage.html'):
            found |= differing({field: dict.fromkeys(
                re.findall(r'\sid="([^"]+)"', (site_dir(field) / page).read_text(encoding='utf-8')), True)
                for field in FIELDS})
        self.assertRecorded(found, 'page_elements', 'Add the control to the same page of every field.')


def manifest_areas(field):
    return set(json.loads((ROOT / FIELDS[field].areas_file).read_text(encoding='utf-8'))['areas'])


if __name__ == '__main__':
    unittest.main()
