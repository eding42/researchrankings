"""A newer OpenAlex match is accepted only where the printed address supports it."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))

import refresh_matches as rm  # noqa: E402


def inst(iid):
    record = rm.index()[iid]
    return {key: record.get(key) for key in ('id', 'display_name', 'country_code', 'type', 'lineage')}


CAMBRIDGE, MIT = 'I241749', 'I63966007'
HARVARD, STANFORD, JPL, CALTECH = 'I136199984', 'I97018004', rm.JPL, rm.CALTECH
TOULOUSE_SYSTEM, SORBONNE = 'I17866349', 'I39804081'


def ids(institutions):
    return [rm.short_id(i['id']) for i in institutions]


class MergeTest(unittest.TestCase):
    def merge(self, stored, fresh, *addresses):
        return ids(rm.merge([inst(i) for i in stored], [inst(i) for i in fresh], list(addresses)))

    def test_a_school_the_address_does_not_name_is_replaced(self):
        self.assertEqual(self.merge([CAMBRIDGE], [MIT], 'Department of Physics, Massachusetts Institute of '
                                    'Technology, Cambridge, MA, USA'), [MIT])

    def test_a_missing_second_school_is_added(self):
        self.assertEqual(self.merge([MIT], [MIT, STANFORD], 'MIT, Cambridge, MA', 'Stanford University, CA'),
                         [MIT, STANFORD])

    def test_nothing_is_added_without_support_in_the_address(self):
        self.assertEqual(self.merge([MIT], [MIT, STANFORD], 'Massachusetts Institute of Technology'), [MIT])

    def test_no_author_loses_the_only_match(self):
        self.assertEqual(self.merge([CAMBRIDGE], [], 'Cavendish Laboratory, JJ Thomson Avenue, Cambridge, UK'),
                         [CAMBRIDGE])
        self.assertEqual(self.merge([MIT], [STANFORD]), [MIT])  # no printed address at all

    def test_a_school_named_through_a_part_or_a_former_name_is_kept(self):
        self.assertEqual(self.merge([HARVARD, STANFORD], [STANFORD], 'Harvard Medical School, Boston',
                                    'Stanford University'), [HARVARD, STANFORD])
        self.assertEqual(self.merge([SORBONNE, MIT], [MIT], 'Université Pierre et Marie Curie, Paris',
                                    'Massachusetts Institute of Technology'), [SORBONNE, MIT])
        self.assertEqual(self.merge([CAMBRIDGE, MIT], [MIT], 'Broad Institute, Cambridge, MA',
                                    'Massachusetts Institute of Technology'), [MIT])

    def test_french_apostrophes_do_not_hide_a_name(self):
        self.assertIn(' ecole normale superieure ', rm.plain('Laboratoire de Physique de l’École Normale Supérieure'))

    def test_federations_are_kept_but_never_added(self):
        text = 'LAAS-CNRS, Université de Toulouse, Toulouse, France'
        self.assertEqual(self.merge([TOULOUSE_SYSTEM], [], text), [TOULOUSE_SYSTEM])
        self.assertEqual(self.merge([MIT], [MIT, TOULOUSE_SYSTEM], text, 'MIT, Cambridge'), [MIT])

    def test_a_second_record_of_one_institution_is_not_added(self):
        twin = {**inst(STANFORD), 'id': 'https://openalex.org/I4999999999', 'lineage': []}
        stored = [inst(STANFORD)]
        self.assertEqual(ids(rm.merge(stored, [*stored, twin], ['Stanford University'])), [STANFORD])
        # Alone, the new record is credited under the indexed id.
        self.assertEqual(ids(rm.merge([], [twin], ['Stanford University'])), [STANFORD])

    def test_the_jet_propulsion_laboratory_stands_alone(self):
        own = 'Jet Propulsion Laboratory, California Institute of Technology, Pasadena, CA, USA'
        self.assertEqual(self.merge([JPL], [JPL, CALTECH], own), [JPL])
        self.assertEqual(self.merge([JPL, CALTECH], [JPL, CALTECH], own), [JPL])
        self.assertEqual(self.merge([JPL], [JPL, CALTECH], own, 'California Institute of Technology, Pasadena'),
                         [JPL, CALTECH])


class WorkTest(unittest.TestCase):
    def work(self, **author):
        return {'id': 'https://openalex.org/W1', 'authorships': [
            {'author_name': 'Ada Lovelace', 'institutions': [inst(CAMBRIDGE)], **author}]}

    snapshot = {'id': 'W1', 'a': [{'n': 'Ada Lovelace', 'r': ['Stanford University'], 'i': [inst(STANFORD)]}]}

    def test_reviewed_papers_and_other_author_lists_stay(self):
        self.assertEqual(rm.refresh_work(self.work(affiliation_correction={'decision': 1}), self.snapshot)[0],
                         'checked against the paper')
        self.assertEqual(rm.refresh_work(self.work(author_name='Grace Hopper'), self.snapshot)[0],
                         'different author list')

    def test_only_apply_writes_the_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'works.jsonl')
            path.write_text(json.dumps(self.work()) + '\n')
            before, snapshot = path.read_text(), {'W1': json.dumps(self.snapshot)}
            self.assertEqual(len(rm.refresh_file(path, snapshot, False)[1]), 1)
            self.assertEqual(path.read_text(), before)
            rm.refresh_file(path, snapshot, True)
            work = json.loads(path.read_text())
            self.assertEqual(ids(work['authorships'][0]['institutions']), [STANFORD])
            self.assertEqual(work['matches_refreshed_from'], 'openalex')


if __name__ == '__main__':
    unittest.main()
