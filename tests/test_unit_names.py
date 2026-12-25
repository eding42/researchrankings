import json
import unittest

from pipeline.unit_names import SITES, unit_names


class UnitNamesTest(unittest.TestCase):
    def test_published_names_match_reviewed_units(self):
        self.assertEqual([site.name for site in SITES], ['biology', 'site'])
        for site in SITES:
            with self.subTest(site.name):
                self.assertEqual(json.loads((site / 'unit-names.json').read_text()), unit_names(site),
                                 'Regenerate the display names with python3 pipeline/unit_names.py')


if __name__ == '__main__':
    unittest.main()
