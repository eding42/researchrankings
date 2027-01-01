"""Partial-author refreshes add addresses only where the printed string supports them."""
import unittest

from pipeline import refresh_openalex_affiliations as refresh


MIT = {
    "id": "https://openalex.org/I63966007",
    "display_name": "Massachusetts Institute of Technology",
    "type": "education",
    "country_code": "US",
}
STANFORD = {
    "id": "https://openalex.org/I97018004",
    "display_name": "Stanford University",
    "type": "education",
    "country_code": "US",
}


class PartialRefreshTests(unittest.TestCase):
    def cached(self):
        return {
            "id": "https://openalex.org/W1",
            "authorships": [
                {"author_name": "Ada Lovelace", "institutions": [MIT],
                 "raw_affiliations": ["Massachusetts Institute of Technology"]},
                {"author_name": "Alan Turing", "institutions": []},
            ],
        }

    def fresh(self, raw, institutions):
        return {
            "id": "https://openalex.org/W1",
            "authorships": [
                {"author": {"display_name": "Ada Lovelace"},
                 "institutions": [MIT],
                 "raw_affiliation_strings": ["Massachusetts Institute of Technology"]},
                {"author": {"display_name": "Alan Turing"},
                 "institutions": institutions,
                 "raw_affiliation_strings": raw},
            ],
        }

    def test_partial_candidate_when_one_author_is_empty(self):
        work = self.cached()
        self.assertFalse(refresh.is_candidate(work, "j"))
        self.assertTrue(refresh.is_candidate(work, "j", include_partial=True))

    def test_fills_only_the_empty_author_when_the_address_names_the_school(self):
        merged = refresh.fill_missing_authors(
            self.cached(),
            self.fresh(["Stanford University, Stanford, CA"], [STANFORD]),
        )
        self.assertEqual(merged["authorships"][0]["institutions"], [MIT])
        self.assertEqual(merged["authorships"][1]["institutions"][0]["id"], STANFORD["id"])
        self.assertEqual(merged["authorships"][1]["raw_affiliations"],
                         ["Stanford University, Stanford, CA"])

    def test_does_not_accept_an_institution_the_address_does_not_name(self):
        merged = refresh.fill_missing_authors(
            self.cached(),
            self.fresh(["A company in Cambridge"], [STANFORD]),
        )
        self.assertEqual(merged["authorships"][1].get("institutions") or [], [])
        self.assertEqual(merged["authorships"][1]["raw_affiliations"], ["A company in Cambridge"])

    def test_does_not_accept_a_same_named_school_in_another_country(self):
        pacific = {"id": "https://openalex.org/I1", "display_name": "Pacific University",
                   "type": "education", "country_code": "US"}
        merged = refresh.fill_missing_authors(
            self.cached(),
            self.fresh(["Pacific University, Udaipur, India"], [pacific]),
        )
        self.assertEqual(merged["authorships"][1].get("institutions") or [], [])

    def test_does_not_credit_a_university_system(self):
        system = {"id": "https://openalex.org/I2", "display_name": "University of California System",
                  "type": "education", "country_code": "US"}
        merged = refresh.fill_missing_authors(
            self.cached(),
            self.fresh(["Department of Physics, University of California, USA"], [system]),
        )
        self.assertEqual(merged["authorships"][1].get("institutions") or [], [])

    def test_does_not_store_an_institution_the_index_lacks(self):
        school = {"id": "https://openalex.org/I1", "display_name": "Ward Nowhere High School",
                  "type": "education", "country_code": "US"}
        merged = refresh.fill_missing_authors(
            self.cached(), self.fresh(["Ward Nowhere High School, NY"], [school]))
        self.assertNotIn(school, merged["authorships"][1]["institutions"])

    def test_does_not_credit_a_system_named_without_the_word(self):
        suny = {"id": "https://openalex.org/I1327163397", "display_name": "State University of New York",
                "type": "education", "country_code": "US"}
        merged = refresh.fill_missing_authors(
            self.cached(), self.fresh(["State University of New York, Buffalo, NY"], [suny]))
        self.assertEqual(merged["authorships"][1].get("institutions") or [], [])

    def test_does_not_fill_an_author_taken_from_another_source(self):
        cached = self.cached()
        cached["authorships"][1]["affiliation_source"] = "pdf"
        self.assertIsNone(refresh.fill_missing_authors(cached, self.fresh(["Stanford University"], [STANFORD])))

    def test_does_not_match_people_who_share_only_a_family_name(self):
        self.assertFalse(refresh.same_person("Hai Zhang", "Weiwei Zhang"))
        self.assertTrue(refresh.same_person("H. Zhang", "Hai Zhang"))
        self.assertFalse(refresh.same_person("\u0418\u0432\u0430\u043d \u041f\u0435\u0442\u0440\u043e\u0432", "\u041f\u0451\u0442\u0440 \u0418\u0432\u0430\u043d\u043e\u0432"))

    def test_leaves_one_author_alone_when_only_the_given_name_differs(self):
        fresh = self.fresh(["Stanford University"], [STANFORD])
        fresh["authorships"][1]["author"]["display_name"] = "Grace Turing"
        self.assertIsNone(refresh.fill_missing_authors(self.cached(), fresh))

    def test_leaves_the_work_alone_when_the_byline_changed(self):
        fresh = self.fresh(["Stanford University"], [STANFORD])
        fresh["authorships"][1]["author"]["display_name"] = "Grace Hopper"
        self.assertIsNone(refresh.fill_missing_authors(self.cached(), fresh))

    def test_snapshot_form_is_accepted(self):
        slim = {"id": "https://openalex.org/W1", "a": [
            {"n": "Ada Lovelace", "r": ["MIT"], "i": [MIT]},
            {"n": "Alan Turing", "r": ["Stanford University"], "i": [STANFORD]},
        ]}
        work = refresh.as_openalex_work(slim)
        self.assertEqual(work["authorships"][1]["raw_affiliation_strings"], ["Stanford University"])

    def test_does_not_refill_an_author_corrected_against_the_paper(self):
        cached = self.cached()
        cached["authorships"][1]["affiliation_correction"] = {"decision_sha256": "x"}
        self.assertIsNone(refresh.fill_missing_authors(cached, self.fresh(["Stanford University"], [STANFORD])))


class SecondAddressTests(unittest.TestCase):
    stored = "Department of Physics, Stanford University, Stanford, CA, USA"

    def author(self):
        return {"author_name": "Ada Lovelace", "institutions": [], "raw_affiliations": [self.stored]}

    def fresh(self, raw, institutions):
        return {"authorships": [{"author": {"display_name": "Ada Lovelace"},
                                 "institutions": institutions, "raw_affiliation_strings": raw}]}

    def test_adds_the_address_that_names_another_university(self):
        second = "Massachusetts Institute of Technology, Cambridge, MA"
        work = refresh.add_second_addresses(
            {"authorships": [self.author()]},
            self.fresh([self.stored, second], [STANFORD, MIT]))
        self.assertEqual(work["authorships"][0]["raw_affiliations"], [self.stored, second])

    def test_needs_the_stored_address_in_the_newer_list(self):
        fresh = self.fresh(["Massachusetts Institute of Technology, Cambridge, MA"], [MIT])
        self.assertIsNone(refresh.add_second_addresses({"authorships": [self.author()]}, fresh))

    def test_ignores_another_wording_of_the_same_school(self):
        fresh = self.fresh([self.stored, "Stanford University, Department of Applied Physics"], [STANFORD])
        self.assertIsNone(refresh.add_second_addresses({"authorships": [self.author()]}, fresh))

    def test_ignores_an_address_that_names_no_university(self):
        fresh = self.fresh([self.stored, "Google Research, Mountain View"], [STANFORD, MIT])
        self.assertIsNone(refresh.add_second_addresses({"authorships": [self.author()]}, fresh))

    def test_a_placeholder_or_one_word_does_not_repeat_the_stored_address(self):
        for stored in ("NA", "DIMES"):
            author = {**self.author(), "raw_affiliations": [stored]}
            fresh = self.fresh([f"{stored}, Stanford University", "Massachusetts Institute of Technology"],
                               [STANFORD, MIT])
            self.assertEqual(refresh.second_addresses(author, fresh["authorships"][0]),
                             [] , stored)

    def test_a_one_word_address_repeated_exactly_corroborates(self):
        author = {**self.author(), "raw_affiliations": ["NVIDIA"]}
        second = "Massachusetts Institute of Technology"
        fresh = self.fresh(["NVIDIA", second], [MIT])
        self.assertEqual(refresh.second_addresses(author, fresh["authorships"][0]), [second])


if __name__ == "__main__":
    unittest.main()
