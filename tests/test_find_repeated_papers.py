import unittest

from pipeline.find_repeated_papers import repeat_of, resolve


def record(doi='', year=2015, pages=('100', '112'), references=40, affiliated=True, venue='nar', volume='43', key=None, authors=5):
    return {'key': key or f'doi:{doi}', 'doi': doi, 'venue': venue, 'year': year, 'references': references, 'authors': authors,
            'affiliated': affiliated, 'biblio': {'volume': volume, 'first_page': pages[0], 'last_page': pages[1]}}


class RepeatedPapersTest(unittest.TestCase):
    def copies(self, *group):
        return [r['doi'] or r['key'] for r, _, _ in resolve(list(group))[0]]

    def test_a_short_correction_repeats_the_full_paper(self):
        paper = record('10.1093/nar/1')
        self.assertEqual(self.copies(paper, record('10.1093/nar/2', 2016, ('500', '500'))), ['10.1093/nar/2'])
        self.assertEqual(self.copies(paper, record('10.1093/nar/1e', 2015, (None, None))), ['10.1093/nar/1e'])

    def test_updates_and_series_with_the_same_title_stay(self):
        self.assertEqual(self.copies(record('10.1093/nar/1'), record('10.1093/nar/2', 2016, ('9', '17'), 55)), [])
        # e150 is an article number, not a one-page item.
        self.assertEqual(self.copies(record('10.1093/nar/1'), record('10.1093/nar/2', 2016, ('e150', 'e150'))), [])

    def test_an_index_copy_goes_and_the_published_record_stays(self):
        paper = record('10.1109/cvpr.2015.1', venue='cvpr')
        for copy in (record('10.48550/arxiv.1', venue='cvpr'), record('', venue='cvpr', key='vt:cvpr|2015|a')):
            self.assertEqual(self.copies(copy, paper), [copy['doi'] or copy['key']])

    def test_a_reprint_needs_the_same_length_and_references(self):
        first = record('10.1016/j.icarus.1', 2006, ('208', '219'), 28, venue='icarus', volume='187')
        self.assertEqual(self.copies(first, record('10.1016/j.icarus.2', 2007, ('412', '423'), 28, venue='icarus', volume='191')),
                         ['10.1016/j.icarus.2'])
        self.assertEqual(self.copies(first, record('10.1016/j.icarus.2', 2007, ('412', '423'), 31, venue='icarus', volume='191')), [])
        # Conference papers have no volume, and sessions reuse titles.
        self.assertIsNone(repeat_of(record('10.1109/iccad.2', volume=None), record('10.1109/iccad.1', pages=('300', '312'), volume=None)))

    def test_one_record_of_every_group_is_kept(self):
        twins = [record(f'10.1016/j.x.{n}', pages=('1', '9')) for n in range(3)]
        copies, rest = resolve(twins)
        self.assertEqual((len(copies), len(rest)), (2, 1))


if __name__ == '__main__':
    unittest.main()
