import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pipeline import harvest_crossref
from pipeline import paper_lists
from pipeline import refresh_conferences as rc


def work(doi=None, ident=None, year=2020, source="crossref"):
    row = {
        "doi": f"https://doi.org/{doi}" if doi else None,
        "title": ident or doi,
        "publication_year": year,
        "source": source,
        "authorships": [],
    }
    if ident:
        row["id"] = ident
    return row


class PaperListTests(unittest.TestCase):
    def write_list(self, root, venue, year, papers, count=None):
        path = Path(root) / "data" / "paper-lists" / f"{venue}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "venue": venue,
            "years": {str(year): {"count": count if count is not None else len(papers), "papers": papers}},
        }))
        return f"data/paper-lists/{venue}.json"

    def write_cache(self, cache, venue, year, works):
        path = Path(cache) / venue / str(year) / "works.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in works))
        return path

    def test_saved_list_is_used_as_is_and_extra_prefix_papers_are_ignored(self):
        papers = ["10.1145/123.1", "10.1145/123.2"]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            relative = self.write_list(root, "test", 2020, papers)
            entry = {
                "source": "crossref",
                "doi_prefix": "10.1145/456, 10.1145/123",
                "container_title": "Test 2020",
                "count": 2,
                "paper_list": relative,
            }
            cache = root / "cache"
            self.write_cache(cache, "test", 2020, [work("10.1145/123.1"), work("10.1145/123.2")])

            def lookup(params, _state):
                filt = params["filter"]
                if filt.startswith("doi:"):
                    doi = filt.removeprefix("doi:")
                    return {"message": {"items": [{"DOI": doi, "title": ["Paper"]}]}}
                return {"message": {"total-results": 3, "items": [
                    {"DOI": "10.1145/123.1", "title": ["Paper"], "type": "proceedings-article",
                     "container-title": ["Test 2020"]},
                    {"DOI": "10.1145/123.2", "title": ["Paper"], "type": "proceedings-article",
                     "container-title": ["Test 2020"]},
                    {"DOI": "10.1145/123.extra", "title": ["Poster"], "type": "proceedings-article",
                     "container-title": ["Test 2020"]},
                ]}}

            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(harvest_crossref, "CACHE_DIR", str(cache)), \
                 patch.object(rc, "crossref_page", side_effect=lookup) as fetch:
                harvest_crossref.harvest_year("test", "Test", 2020, entry, dry_run=True)
                harvest_crossref.harvest_year("test", "Test", 2020, entry)
                self.assertEqual(fetch.call_count, 0)
                works, _ = rc.api_works("test", 2020, entry, {}, None, {"crossref_calls": 0},
                                        membership_cache_root=cache)
            self.assertEqual([rc.norm_doi(row["doi"]) for row in works], papers)
            self.assertEqual(
                [json.loads(line)["doi"] for line in (cache / "test" / "2020" / "works.jsonl").read_text().splitlines()],
                ["https://doi.org/10.1145/123.1", "https://doi.org/10.1145/123.2"],
            )

    def test_no_doi_paper_on_the_saved_list_is_kept(self):
        papers = ["10.1109/mems.1", "id:ieeemems:2019:T-011"]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            relative = self.write_list(root, "ieeemems", 2019, papers)
            entry = {
                "source": "crossref",
                "doi_prefix": "10.1109/mems",
                "count": 2,
                "paper_list": relative,
            }
            cache = root / "cache"
            cached = [
                work("10.1109/mems.1", year=2019),
                work(ident="ieeemems:2019:T-011", year=2019, source="publisher-proceedings"),
            ]
            path = self.write_cache(cache, "ieeemems", 2019, cached)
            published = path.read_text()
            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(harvest_crossref, "CACHE_DIR", str(cache)), \
                 patch.object(rc, "crossref_page") as fetch:
                harvest_crossref.harvest_year("ieeemems", "IEEE MEMS", 2019, entry)
                self.assertEqual(fetch.call_count, 0)
            self.assertEqual(path.read_text(), published)

    def test_missing_or_mismatched_list_stops_without_touching_cache(self):
        papers = ["10.1145/123.1", "10.1145/123.2"]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            path = self.write_cache(cache, "test", 2020, [work("10.1145/123.1"), work("10.1145/123.2")])
            published = path.read_text()
            missing = {
                "source": "crossref",
                "doi_prefix": "10.1145/123",
                "count": 2,
                "paper_list": "data/paper-lists/missing.json",
            }
            relative = self.write_list(root, "test", 2020, papers, count=2)
            mismatched = {
                "source": "crossref",
                "doi_prefix": "10.1145/123",
                "count": 3,
                "paper_list": relative,
            }
            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(harvest_crossref, "CACHE_DIR", str(cache)), \
                 patch.object(rc, "crossref_page") as fetch:
                with self.assertRaises(rc.RefreshError):
                    harvest_crossref.harvest_year("test", "Test", 2020, missing)
                with self.assertRaises(rc.RefreshError):
                    harvest_crossref.harvest_year("test", "Test", 2020, mismatched)
                with self.assertRaises(rc.RefreshError):
                    rc.api_works("test", 2020, missing, {}, None, {"crossref_calls": 0},
                                 membership_cache_root=cache)
                with self.assertRaises(rc.RefreshError):
                    rc.load_cached_edition(path, "test", 2020, mismatched)
                self.assertEqual(fetch.call_count, 0)
            self.assertEqual(path.read_text(), published)

    def test_refresh_ignores_extra_prefix_papers_when_a_list_is_saved(self):
        papers = ["10.1145/123.1"]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            relative = self.write_list(root, "test", 2020, papers)
            entry = {
                "source": "crossref",
                "doi_prefix": "10.1145/123",
                "container_title": "Test 2020",
                "count": 1,
                "paper_list": relative,
            }
            cache = root / "cache"
            self.write_cache(cache, "test", 2020, [work("10.1145/123.1")])

            def lookup(params, _state):
                if params["filter"].startswith("doi:"):
                    return {"message": {"items": [{"DOI": "10.1145/123.1", "title": ["Paper"]}]}}
                raise AssertionError("saved lists must not query the container prefix")

            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(rc, "crossref_page", side_effect=lookup):
                works, meta = rc.api_works("test", 2020, entry, {}, None, {"crossref_calls": 0},
                                           membership_cache_root=cache)
            self.assertEqual([rc.norm_doi(row["doi"]) for row in works], papers)
            self.assertEqual(meta["api_count"], 1)

    def test_out_of_scope_doi_blocks_saved_and_inline_lists(self):
        doi = "10.1145/456.1"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            relative = self.write_list(root, "test", 2020, [doi])
            path = self.write_cache(root / "cache", "test", 2020, [work(doi)])
            entry = {"source": "crossref", "doi_prefix": "10.1145/123", "count": 1}
            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(rc, "crossref_page", return_value={"message": {"items": [{"DOI": doi}]}}) as fetch:
                for list_entry in ({"paper_list": relative}, {"dois": [doi]}):
                    with self.subTest(list_entry=list_entry):
                        registered = {**entry, **list_entry}
                        with self.assertRaisesRegex(rc.RefreshError, "outside the registered DOI prefix"):
                            rc.api_works("test", 2020, registered, {}, None, {"crossref_calls": 0})
                        with self.assertRaisesRegex(rc.RefreshError, "outside the registered DOI prefix"):
                            rc.load_cached_edition(path, "test", 2020, registered)
                fetch.assert_not_called()

    def test_refresh_copies_no_doi_papers_from_cache_and_fails_before_fetching_if_missing(self):
        papers = ["10.1109/mems.1", "id:ieeemems:2019:T-011"]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            relative = self.write_list(root, "ieeemems", 2019, papers)
            entry = {
                "source": "crossref",
                "doi_prefix": "10.1109/mems",
                "count": 2,
                "paper_list": relative,
            }
            cache = root / "cache"
            cached = [
                work("10.1109/mems.1", year=2019),
                work(ident="ieeemems:2019:T-011", year=2019, source="publisher-proceedings"),
            ]
            self.write_cache(cache, "ieeemems", 2019, cached)

            def lookup(params, _state):
                return {"message": {"items": [{"DOI": "10.1109/mems.1", "title": ["Paper"]}]}}

            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(rc, "crossref_page", side_effect=lookup) as fetch:
                works, _ = rc.api_works("ieeemems", 2019, entry, {}, None, {"crossref_calls": 0},
                                        membership_cache_root=cache)
                self.assertEqual(fetch.call_count, 1)
            self.assertEqual(paper_lists.membership_key(works[0]), "10.1109/mems.1")
            self.assertEqual(works[1]["id"], "ieeemems:2019:T-011")

            empty = root / "empty-cache"
            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(rc, "crossref_page") as fetch:
                with self.assertRaises(rc.RefreshError):
                    rc.api_works("ieeemems", 2019, entry, {}, None, {"crossref_calls": 0},
                                 membership_cache_root=empty)
                self.assertEqual(fetch.call_count, 0)

    def test_mismatched_or_missing_cache_does_not_rewrite_or_empty_the_year(self):
        papers = ["10.1145/123.1", "10.1145/123.2"]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            relative = self.write_list(root, "test", 2020, papers)
            entry = {
                "source": "crossref",
                "doi_prefix": "10.1145/123",
                "count": 2,
                "paper_list": relative,
            }
            cache = root / "cache"
            path = self.write_cache(cache, "test", 2020, [work("10.1145/123.1")])
            published = path.read_text()
            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(harvest_crossref, "CACHE_DIR", str(cache)), \
                 patch.object(rc, "crossref_page") as fetch:
                with self.assertRaises(rc.RefreshError):
                    harvest_crossref.harvest_year("test", "Test", 2020, entry, dry_run=True)
                with self.assertRaises(rc.RefreshError):
                    harvest_crossref.harvest_year("test", "Test", 2020, entry)
                self.assertEqual(fetch.call_count, 0)
            self.assertEqual(path.read_text(), published)

            publisher_list = self.write_list(root, "transducers", 2023, ["id:transducers:2023:M1A.P1"])
            publisher = {
                "source": "publisher",
                "count": 1,
                "paper_list": publisher_list,
            }
            missing_path = cache / "transducers" / "2023" / "works.jsonl"
            with patch.object(paper_lists, "ROOT", root), \
                 patch.object(harvest_crossref, "CACHE_DIR", str(cache)):
                with self.assertRaises(rc.RefreshError):
                    harvest_crossref.harvest_year("transducers", "Transducers", 2023, publisher)
            self.assertFalse(missing_path.exists())

    def test_refresh_validates_cached_id_year_before_writing_or_enriching(self):
        doi = "10.1109/mems.1"
        ident = "ieeemems:2019:T-011"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            relative = self.write_list(root, "ieeemems", 2019, [doi, f"id:{ident}"])
            entry = {"source": "crossref", "doi_prefix": "10.1109/mems", "count": 2, "paper_list": relative}
            registry = {"areas": {"test": {"venues": [
                {"key": "ieeemems", "kind": "conference", "years": {"2019": entry}},
            ]}}}
            (root / "data" / "areas.json").write_text(json.dumps(registry))
            baseline = root / "baseline"
            self.write_cache(baseline, "ieeemems", 2019, [work(ident=ident, year=2018, source="publisher")])
            output = root / "staged"
            path = self.write_cache(output, "ieeemems", 2019, [work(doi, year=2019)])
            original = path.read_bytes()
            report = root / "report.json"

            with patch.object(rc, "ROOT", root), patch.object(paper_lists, "ROOT", root), \
                 patch.object(rc, "crossref_page", return_value={"message": {"items": [{"DOI": doi}]}}), \
                 patch.object(rc, "enrich_crossref", side_effect=lambda works, state, key: works) as enrich:
                status = rc.main([
                    "--output", str(output), "--baseline-cache", str(baseline),
                    "--report", str(report), "--venue", "ieeemems", "--years", "2019", "2019",
                ])
            self.assertEqual(status, 1)
            result = json.loads(report.read_text())["results"][0]
            self.assertEqual(result["status"], "blocked")
            self.assertIn("wrong edition year", result["error"])
            self.assertEqual(path.read_bytes(), original)
            enrich.assert_not_called()

    def test_saved_keys_rejects_bad_list_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            relative = self.write_list(root, "test", 2020, ["10.1145/123.1", "10.1145/123.1"])
            with self.assertRaises(paper_lists.PaperListError):
                paper_lists.saved_keys({"paper_list": relative, "count": 2}, "test", 2020, root=root)
            relative = self.write_list(root, "other", 2020, ["10.1145/123.1"])
            with self.assertRaises(paper_lists.PaperListError):
                paper_lists.saved_keys({"paper_list": relative, "count": 1}, "test", 2020, root=root)
            with self.assertRaises(paper_lists.PaperListError):
                paper_lists.saved_keys({"paper_list": "../secret.json", "count": 1}, "test", 2020, root=root)
            with self.assertRaises(paper_lists.PaperListError):
                paper_lists.saved_keys(
                    {"paper_list": "data/paper-lists/test.json", "dois": ["10.1145/123.1"], "count": 1},
                    "test", 2020, root=root,
                )
            path = Path(root) / "data" / "paper-lists" / "test.json"
            path.write_text(json.dumps({
                "venue": "test",
                "years": {"2020": {"count": 2, "papers": ["10.1145/123.1"]}},
            }))
            with self.assertRaises(paper_lists.PaperListError):
                paper_lists.saved_keys({"paper_list": "data/paper-lists/test.json", "count": 1}, "test", 2020, root=root)


if __name__ == "__main__":
    unittest.main()
