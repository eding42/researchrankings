import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))

import adjudication  # noqa: E402
import verify  # noqa: E402
import verify_global  # noqa: E402
from credit_rules import CreditRules, load_rules  # noqa: E402
from fields import get_field, list_field_ids  # noqa: E402

LINCOLN, MIT = 'https://openalex.org/I4210122954', 'https://openalex.org/I63966007'


class CreditRulesTest(unittest.TestCase):
    def test_audits_follow_each_fields_own_rules(self):
        author = {'institutions': [{'id': LINCOLN, 'display_name': 'MIT Lincoln Laboratory', 'type': 'facility'}]}
        credited = {f: list(load_rules(get_field(f)).credited(author, 2020)) for f in list_field_ids()}
        self.assertEqual(credited, {'ece': [MIT], 'biology': [MIT], 'earth-space': [LINCOLN]})

    def test_biology_address_text_reaches_every_audit(self):
        # Biology caches keep OpenAlex's field name, raw_affiliation_strings.
        rules = CreditRules({'Uni A': ('https://openalex.org/I1', 'Uni A', 'education')})
        work = {'id': 'https://openalex.org/W1', 'doi': '10.1/a', 'title': 'A paper', 'type': 'article',
                'authorships': [{'author_name': 'Ada Lovelace', 'institutions': [], 'raw_affiliation_strings': ['Uni A']}]}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, 'neuron', '2020')
            folder.mkdir(parents=True)
            (folder / 'works.jsonl').write_text(json.dumps(work) + '\n')
            stats, usage = verify_global.scan_cache(tmp, ['neuron'], rules, set())
            self.assertEqual((stats['neuron', 2020]['credit'], usage['Uni A']), (1.0, 1.0))
            verify._init_quality_worker(rules)
            self.assertEqual(verify._scan_quality_venue((tmp, 'neuron'))[0]['neuron', 2020]['raw_resolved'], 1)
            self.assertEqual(adjudication.string_weights([tmp])[1]['Uni A'], 1.0)
            self.assertEqual(adjudication.string_weights([tmp], {'cell'})[1], {})

    def test_only_the_string_that_earned_credit_is_weighed(self):
        # A unit's own row type is not credited in ECE; the company beside it earned nothing.
        amap = {'Lincoln Laboratory, USA': (LINCOLN, 'MIT Lincoln Laboratory', 'facility'),
                'Sony Corp., Japan': ('https://openalex.org/I9', 'Sony', 'company')}
        rules = CreditRules(amap, umbrellas=load_rules(get_field('ece')).umbrellas)
        work = {'doi': '10.1/a', 'title': 'A paper', 'type': 'article',
                'authorships': [{'author_name': 'Ada Lovelace', 'institutions': [], 'raw_affiliations': list(amap)}]}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, 'icra', '2020')
            folder.mkdir(parents=True)
            (folder / 'works.jsonl').write_text(json.dumps(work) + '\n')
            _, usage = verify_global.scan_cache(tmp, ['icra'], rules, set())
        self.assertEqual(usage, {'Lincoln Laboratory, USA': 1.0})
        flags = verify_global.empty_flags()
        row = {'status': 'manual', 'institution_id': LINCOLN, 'institution_name': 'MIT Lincoln Laboratory',
               'institution_type': 'facility', 'country_code': 'GB'}
        verify_global.check_mismapped(flags, {'Lincoln Laboratory, USA': row}, {'Lincoln Laboratory, USA': 9.0})
        self.assertIn('[map/country] MIT Lincoln Laboratory', flags['high'][0])

    def test_sister_fields_have_reference_schools_in_every_area(self):
        known = json.loads(Path(verify_global.KNOWN_JSON).read_text())
        for field in ('biology', 'earth-space'):
            for area in json.loads(Path(get_field(field).areas_path).read_text())['areas']:
                self.assertGreaterEqual(len(set(known.get(area, ()))), 3, area)


if __name__ == '__main__':
    unittest.main()
