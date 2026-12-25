import unittest

from pipeline.front_matter import is_journal_business, is_notice, is_research, length_fields


class FrontMatterTest(unittest.TestCase):
    def test_notices_comments_and_replies_are_recognised_by_title(self):
        for title in ('Corrigendum: Chromatin structure influences rate', 'Erratum', 'Author Correction: A paper',
                      'Errata to “A 19-dBm CMOS Power Amplifier”', 'Correction to: A paper', 'Corrections to "A paper"',
                      'Comment on “Plasma Modulation”', 'Response to Comments on “The global tree restoration potential”',
                      'Comments on <i>“A paper”</i>', 'Zhou et al.Reply:', 'Observation of twisted light in vacuum: reply',
                      'Glacial cirques and mountain range height: COMMENT', 'Sleep in dolphins (Reply)'):
            self.assertTrue(is_notice(title), title)
        for title in ('Correction of aberrations in electron optics', 'Quantum error correction', 'Retraction dynamics of fibres',
                      'Response to oxidative stress in yeast', 'Replying to comments with language models',
                      'On the immune response to amyloid', 'Corrections to scaling in the Ising model'):
            self.assertFalse(is_notice(title), title)

    def test_journal_business_is_recognised_by_title(self):
        for title in ('New Associate Editor', 'Kudos to Our Reviewers', 'Thank You to Our 2021 Peer Reviewers', 'Foreword',
                      'Preface to special section on Atmospheric Radiation', 'RFIC 2020 Guest Editorial',
                      'Advances in Peer-to-Peer Streaming Systems [Guest Editorial]', 'Transition in an editorship',
                      'Introduction to the Special Section on the 2017 RFIC Symposium', 'Editor-In-Chief\'s Message',
                      'What is in a page charge?', '2024 Reviewers List', 'In this issue - Technically'):
            self.assertTrue(is_journal_business(title), title)
            self.assertFalse(is_research({'type': 'article', 'title': title}, 'jssc'), title)
        for title in ('Index Modulation for Spectral Efficiency', 'Welcome to the Twilight Zone: The Mid-infrared Properties',
                      'Prosody in public speech: analyses of a news announcement', 'Newly edited genomes', 'Message passing networks',
                      'Special functions on curved spaces', 'Editorial bias in newspapers: a language model study of news'[10:]):
            self.assertFalse(is_journal_business(title), title)

    def test_nature_and_science_news_is_told_apart_by_doi(self):
        for venue, doi, expected in (
                ('nature', '10.1038/s41586-020-1234-5', True), ('nature', '10.1038/nature16187', True),
                ('nature', '10.1038/d41586-024-00001-1', False), ('nature', '10.1038/530148a', False),
                ('nature', '10.1038/nature.2016.20220', False), ('nature', None, False),
                ('science', '10.1126/science.aap9559', True), ('science', '10.1126/science.1105718', True),
                ('science', '10.1126/science.367.6484.1287', False), ('science-astro', '10.1126/science.365.6457.996-f', False),
                ('nat-comms', None, True)):
            self.assertEqual(is_research({'doi': doi and f'https://doi.org/{doi}', 'title': 'A study'}, venue), expected, doi)

    def test_short_items_in_the_research_series_are_told_apart_by_length(self):
        letter = {'doi': '10.1126/science.abb6463', 'title': 'Wildlife consumption ban is insufficient',
                  'referenced_works_count': 4, 'biblio': {'first_page': '1435', 'last_page': '1435'}, 'volume': '1'}
        self.assertFalse(is_research(letter, 'science'))
        self.assertTrue(is_research({**letter, 'referenced_works_count': 30}, 'science'))
        self.assertTrue(is_research({**letter, 'referenced_works_count': None}, 'science'))
        self.assertFalse(is_research({'doi': '10.1016/j.cell.2019.01.047', 'title': 'A', 'referenced_works_count': 0}, 'cell'))
        self.assertEqual(set(length_fields(letter)), {'biblio', 'referenced_works_count'})
        self.assertEqual(length_fields({'doi': '10.1109/tpel.2020.1'}), {})

    def test_translated_copies_do_not_count(self):
        self.assertFalse(is_research({'title': 'コンバータの制御方式【Powered by NICT】'}, 'tpel'))
        self.assertTrue(is_research({'title': 'コンバータ', 'doi': '10.1109/tpel.2020.1'}, 'tpel'))


if __name__ == '__main__':
    unittest.main()
