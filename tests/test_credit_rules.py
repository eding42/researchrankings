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
            self.assertEqual(verify._scan_quality_venue(('neuron', tmp))[0]['neuron', 2020]['raw_resolved'], 1)
            self.assertEqual(adjudication.string_weights([tmp])[1]['Uni A'], 1.0)
            self.assertEqual(adjudication.string_weights([tmp], {'cell'})[1], {})


if __name__ == '__main__':
    unittest.main()
