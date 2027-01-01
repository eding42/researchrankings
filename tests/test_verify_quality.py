import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import verify as V


def native():
    return {"institutions": [{"id": "I1", "country_code": "US", "type": "education", "lineage": ["I1"]}],
            "affiliation_source": "openalex-arxiv-doi"}


def printed(source="publisher-pdf"):
    return {"institutions": [], "raw_affiliations": ["Example University"], "affiliation_source": source}


class PurityScopeTests(unittest.TestCase):
    """Purity is the share of OpenAlex matches, so it can only judge venue-years that rely on them."""

    def scan(self, authorships):
        with tempfile.TemporaryDirectory() as tmp:
            year = Path(tmp, "iclr", "2026")
            year.mkdir(parents=True)
            (year / "works.jsonl").write_text(json.dumps({"id": "w", "authorships": authorships}) + "\n")
            rules = mock.Mock(**{"credited.return_value": ["I1"]})
            with mock.patch.object(V, "_QUALITY_RULES", rules):
                return V._scan_quality_venue((tmp, "iclr"))[0][("iclr", 2026)]

    def test_papers_read_from_the_publisher_are_judged_by_resolution(self):
        s = self.scan([native(), printed(), printed("publisher-pdf-image")])
        self.assertEqual(s["printed"], 2)
        self.assertFalse(V.is_native_capable(s))
        self.assertEqual(V.resolution_pct(s), 100.0)

    def test_openalex_years_keep_the_purity_check(self):
        s = self.scan([native(), native(), printed()])
        self.assertTrue(V.is_native_capable(s))

    def test_addresses_lost_from_openalex_still_count_against_purity(self):
        lost = {"institutions": [], "raw_affiliations": ["Example University"]}
        s = self.scan([native(), lost, lost, lost])
        self.assertTrue(V.is_native_capable(s))
        self.assertEqual(V.purity_pct(s), 25.0)


if __name__ == "__main__":
    unittest.main()
