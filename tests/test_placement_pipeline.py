"""Comprehensive offline tests for the PhD origins pipeline."""
import csv
import http.client
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'pipeline') not in sys.path:
    sys.path.insert(0, str(ROOT / 'pipeline'))

import placement_collect as pc
import placement_extract as px
import placement_http as phttp
import placement_review as pr
import placement_store as ps


class FakeFetcher:
    def __init__(self, responses: dict[str, phttp.FetchResult]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def fetch(self, url: str, **kwargs) -> phttp.FetchResult:
        self.calls.append(url)
        if url in self.responses:
            return self.responses[url]
        return phttp.FetchResult(
            url=url, final_url=url, status=404, content_type='', body=b'',
            observed_at='2026-12-18T00:00:00Z', response_sha256=None,
            error='HTTP 404: Not Found', blocked_reason='http_4xx',
        )


def _ok(url: str, body: str | bytes, content_type: str = 'text/html') -> phttp.FetchResult:
    b = body.encode('utf8') if isinstance(body, str) else body
    return phttp.FetchResult(
        url=url, final_url=url, status=200, content_type=content_type, body=b,
        observed_at='2026-12-18T00:00:00Z', response_sha256=phttp.sha256_bytes(b),
    )


class ContactRedactionTests(unittest.TestCase):
    def test_claims_are_stored_without_contact_details(self):
        quote = ('Tel: 864-555-0100 Cell +1 201 555 0101 (617) 555-0102 a.b@x.edu '
                 'orcid.org/0000-0003-1234-5678 Ph.D., MIT, 1998-2004')
        claim = {'person_id': 'p1', 'kind': 'doctorate', 'url': 'https://x.edu/a', 'verbatim_quote': quote}
        with tempfile.TemporaryDirectory() as tmp:
            ps.append_claims(Path(tmp), 'x', [claim])
            stored = ps.load_claims(Path(tmp))['p1'][0]
        self.assertEqual(stored['verbatim_quote'],
                         'Tel: [phone removed] Cell [phone removed] [phone removed] [email removed] '
                         'orcid.org/0000-0003-1234-5678 Ph.D., MIT, 1998-2004')


class HttpHelpersTests(unittest.TestCase):
    def test_interleave_by_host(self):
        items = [('a', 'https://a.edu/1'), ('a2', 'https://a.edu/2'), ('b', 'https://b.edu/1'), ('c', 'https://c.edu/1')]
        out = phttp.interleave_by_host(items, lambda x: x[1])
        self.assertEqual([x[0] for x in out], ['a', 'b', 'c', 'a2'])

    def test_robots_transient_errors_not_cached_permanently(self):
        rc = phttp.RobotsCache()
        with patch.object(phttp.urllib.request, 'urlopen', side_effect=urllib.error.HTTPError('https://x.edu/robots.txt', 503, 'Service Unavailable', {}, None)):
            ok, reason = rc.check('https://x.edu/page')
            self.assertFalse(ok)
            self.assertEqual(reason, 'robots_transient')
            self.assertNotIn('https://x.edu', rc._cache)

    def test_fetcher_catches_http_exception(self):
        f = phttp.PoliteFetcher(min_delay=0.0, respect_robots=False)
        with patch.object(phttp.urllib.request, 'urlopen', side_effect=http.client.IncompleteRead(b'abc')):
            res = f.fetch('https://x.edu/page')
        self.assertFalse(res.ok)
        self.assertTrue(res.retryable)
        self.assertEqual(res.blocked_reason, 'http_protocol')


class ExtractTests(unittest.TestCase):
    def test_commaless_phd_and_prose_in_year_and_parens(self):
        docs = px.extract_doctorates_from_text('Ph.D. Stanford University, 2015')
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]['raw_institution'], 'Stanford University')
        self.assertEqual(docs[0]['year'], 2015)

        docs2 = px.extract_doctorates_from_text('Education\nPh.D. Massachusetts Institute of Technology (MIT), 2012')
        self.assertEqual(docs2[0]['raw_institution'], 'Massachusetts Institute of Technology (MIT)')
        self.assertEqual(docs2[0]['year'], 2012)

        docs3 = px.extract_doctorates_from_text('Received his Ph.D. from MIT in 2012.')
        self.assertEqual(docs3[0]['raw_institution'], 'MIT')
        self.assertEqual(docs3[0]['year'], 2012)

        # Single-campus city must NOT glue ", Cambridge" or ", Pittsburgh"
        docs4 = px.extract_doctorates_from_text('Ph.D., Massachusetts Institute of Technology, Cambridge, 2014')
        self.assertEqual(docs4[0]['raw_institution'], 'Massachusetts Institute of Technology')
        docs5 = px.extract_doctorates_from_text('Ph.D., Carnegie Mellon University, Pittsburgh, 2016')
        self.assertEqual(docs5[0]['raw_institution'], 'Carnegie Mellon University')

        # Multi-campus system SHOULD retain campus qualifier
        docs6 = px.extract_doctorates_from_text('Ph.D., University of California, Berkeley, 2018')
        self.assertEqual(docs6[0]['raw_institution'], 'University of California, Berkeley')

        # Bare "School of Electrical Engineering" must NOT match as university
        self.assertEqual(px.extract_doctorates_from_text('Ph.D., School of Electrical Engineering, 2015'), [])

        # Stage 1 real-world cleanups: [year], (UK), in May, Ph.D. Forum
        self.assertEqual(px.clean_raw_institution('The University of Texas at Austin [2015]'), 'The University of Texas at Austin')
        self.assertEqual(px.clean_raw_institution('Aberystwyth University (UK)'), 'Aberystwyth University')
        self.assertEqual(px.clean_raw_institution('Syracuse University in May'), 'Syracuse University')
        self.assertEqual(px.clean_raw_institution('Indian Institute of Technology Bombay'), 'Indian Institute of Technology Bombay')
        self.assertEqual(px.extract_doctorates_from_text('08/2020: Became an alumnus of NYU\n07/2020: Presented at DAC Ph.D. Forum.', structured_field=True), [])
        # Advisor student-list "(now at ...)" and news "welcomes" guards
        self.assertEqual(px.extract_doctorates_from_text('Tzu-Bin Yan, Ph.D. (now at National Tsing Hua University)', person_name='Kirill Levchenko'), [])
        self.assertEqual(px.extract_doctorates_from_text('MIT welcomes David Siegel SM ’86, PhD ’91 as its next Innovation Fellow'), [])

    def test_html_table_single_pass_and_on_domain_personal_site(self):
        html = (
            '<html><body><h1>Jane Doe</h1><h2>Education</h2>'
            '<table><tr><td>Ph.D.</td><td>Stanford University</td><td>2017</td></tr></table>'
            '<a href="https://ece.illinois.edu/~jdoe">Personal Website</a>'
            '<a href="https://opus.ece.ucsb.edu/">OPUS Lab</a>'
            '<a href="https://me.ucsb.edu/people/jane-doe">Doe&#x27;s ME Profile</a>'
            '<a href="https://ece.illinois.edu/about/lab-facilities">Lab Facilities</a>'
            '<a href="https://ece.illinois.edu/people/jdoe">Self Lab</a>'
            '<a href="https://orcid.org/0000-0002-1825-0097">ORCID</a>'
            '<a href="https://orcid.org/0000-0000-0000-0000">BadChecksum</a>'
            '<p>Looking for PhD students in photonics.</p>'
            '</body></html>'
        )
        text, side = px.parse_html(html, 'https://ece.illinois.edu/people/jdoe')
        docs = px.extract_doctorates_from_text(text, employer_name='Illinois Urbana-Champaign')
        self.assertEqual(docs[0]['raw_institution'], 'Stanford University')
        self.assertEqual(docs[0]['year'], 2017)
        self.assertEqual(side['orcids'], ['0000-0002-1825-0097'])
        self.assertEqual(
            side['personal_site_urls'],
            ['https://ece.illinois.edu/~jdoe', 'https://opus.ece.ucsb.edu/', 'https://me.ucsb.edu/people/jane-doe'],
        )
        # "Looking for PhD students" must NEVER trigger in_progress!
        self.assertFalse(px.detect_in_progress(text))

    def test_caltech_semicolon_and_suffix_guard(self):
        caltech = 'B.S., UC Berkeley, 1954; M.S., 1956; Ph.D., 1958.'
        docs = px.extract_doctorates_from_text(caltech, structured_field=True)
        self.assertEqual((docs[0]['raw_institution'], docs[0]['year']), ('UC Berkeley', 1958))
        self.assertEqual(px.extract_doctorates_from_text('Prakash Ishwar, PhD Professor, Boston University', employer_name='Boston University'), [])


class StoreAndReducerTests(unittest.TestCase):
    def test_normalizer_quarantines_multi_id_manual_keys_and_is_lazy(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            affil = t / 'affiliation-map.csv'
            with affil.open('w', newline='', encoding='utf8') as f:
                w = csv.writer(f)
                w.writerow(['raw_affiliation', 'institution_id', 'institution_name', 'country_code', 'status'])
                w.writerow(['Northeastern University', 'https://openalex.org/I12912129', 'Northeastern University', 'US', 'manual'])
                w.writerow(['Northeastern University', 'https://openalex.org/I9224756', 'Northeastern University', 'CN', 'manual'])
                w.writerow(['MIT', 'I63966007', 'Massachusetts Institute of Technology', 'US', 'manual'])
                w.writerow(['Bad Auto', 'https://openalex.org/I999', 'Wrong', 'US', 'auto'])

            norm = ps.InstitutionNormalizer(affil, t / 'missing.csv')
            self.assertFalse(norm._loaded)  # lazy!
            self.assertIsNone(norm.resolve('Northeastern University'))  # quarantined!
            self.assertTrue(norm._loaded)
            self.assertEqual(norm.ambiguous_collisions, 1)
            self.assertEqual(norm.resolve('MIT')['institution_id'], 'https://openalex.org/I63966007')  # canonicalized
            self.assertIsNone(norm.resolve('Bad Auto'))

    def test_reducer_conflicts_supersede_retryable_and_new_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            aliases = t / 'aliases.csv'
            with aliases.open('w', newline='', encoding='utf8') as f:
                w = csv.writer(f)
                w.writerow(['raw_name', 'institution_id', 'institution_name', 'country_code', 'status'])
                for nm, iid in [('MIT', 'I63966007'), ('Stanford', 'I97018004'), ('Caltech', 'I122411786')]:
                    w.writerow([nm, f'https://openalex.org/{iid}', nm, 'US', 'verified'])
            norm = ps.InstitutionNormalizer(t / 'none.csv', aliases)
            lead = {
                'person_id': 'p1', 'school': 'x', 'school_name': 'X University', 'institution_id': 'I1',
                'clean_name': 'A B', 'appointment_category': 'regular', 'current_state': 'current',
                'rank_observed': 'full', 'browser_dom_school': False, 'first_step': 'profile',
                'api': None, 'candidates': [{'url': 'https://x.edu/ab', 'origin': 'unique_profile_url'}], 'orcid': None,
            }

            # 1. All-pairs 3-claim year conflict (2000, 2005, 2005 -> conflict!)
            c1 = ps.doctorate_claim(person_id='p1', step='profile', source_type='official_profile', url='https://x.edu/1', observed_at='2026-12-18T00:00:00Z', degree_type='PhD', raw_institution='MIT', year=2000, field=None, verbatim_quote='q1', extraction_method='r')
            c2 = ps.doctorate_claim(person_id='p1', step='profile', source_type='official_profile', url='https://x.edu/2', observed_at='2026-12-18T00:00:00Z', degree_type='PhD', raw_institution='Stanford', year=2005, field=None, verbatim_quote='q2', extraction_method='r')
            c3 = ps.doctorate_claim(person_id='p1', step='links', source_type='pdf_cv', url='https://x.edu/3', observed_at='2026-12-18T00:00:00Z', degree_type='PhD', raw_institution='Caltech', year=2005, field=None, verbatim_quote='q3', extraction_method='r')
            self.assertEqual(ps.reduce_person(lead, [c1, c2, c3], norm)['state'], 'conflict')

            # 2. Superseding manual_verified resolves conflict cleanly
            c_fix = ps.doctorate_claim(person_id='p1', step='search', source_type='manual_verified', url='https://x.edu/fix', observed_at='2026-12-18T00:00:00Z', degree_type='PhD', raw_institution='Stanford', year=2005, field=None, verbatim_quote='qfix', extraction_method='manual', supersedes=[c1['claim_id'], c3['claim_id']])
            res = ps.reduce_person(lead, [c1, c2, c3, c_fix], norm)
            self.assertEqual(res['state'], 'resolved')
            self.assertEqual(res['next_step'], 'done')

            # 3. A retryable timeout keeps lead in profile
            c_to = ps.status_claim(person_id='p1', step='profile', kind='source_blocked', source_type='official_profile', url='https://x.edu/ab', observed_at='2026-12-18T00:00:00Z', reason='timeout', retryable=True)
            res_to = ps.reduce_person(lead, [c_to], norm)
            self.assertEqual(res_to['next_step'], 'profile')

            # 4. Newly discovered CV link is still scheduled after the other links are exhausted
            c_perm = ps.status_claim(person_id='p1', step='profile', kind='not_stated', source_type='official_profile', url='https://x.edu/ab', observed_at='2026-12-18T00:00:00Z', reason='no_doc', attempted_urls=['https://x.edu/ab'])
            c_site = ps.status_claim(person_id='p1', step='links', kind='not_stated', source_type='personal_site', url='https://x.edu/site', observed_at='2026-12-18T00:00:00Z', reason='no_doc', attempted_urls=['https://x.edu/site'])
            res_new = ps.reduce_person(lead, [c_perm, c_site], norm, {'orcids': [], 'cv_urls': ['https://x.edu/new-cv.pdf'], 'personal_site_urls': ['https://x.edu/site']})
            self.assertEqual(res_new['next_step'], 'links')
            self.assertEqual(res_new['pending_side_links']['cv_urls'], ['https://x.edu/new-cv.pdf'])


class DoctorateRecordTests(unittest.TestCase):
    LEAD = {'person_id': 'p1', 'school': 'x', 'institution_id': 'I1', 'clean_name': 'A B',
            'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'full'}

    def claim(self, degree, institution, year, source='web_search'):
        return ps.doctorate_claim(
            person_id='p1', step='search', source_type=source, url='https://x.edu', observed_at='2026-12-18T00:00:00Z',
            degree_type=degree, raw_institution=institution, year=year, field=None, verbatim_quote='q', extraction_method='r')

    def reduce(self, claims, verdicts=None):
        with tempfile.TemporaryDirectory() as tmp:
            aliases = Path(tmp) / 'aliases.csv'
            aliases.write_text('raw_name,institution_id,institution_name,country_code,status\n'
                               'MIT,I1,MIT,US,verified\nCaltech,I2,Caltech,US,verified\n', encoding='utf8')
            normalizer = ps.InstitutionNormalizer(Path(tmp) / 'none.csv', aliases)
            return ps.reduce_person(self.LEAD, claims, normalizer, verifications=verdicts)

    def test_spelling_of_the_degree_cannot_hide_a_conflict(self):
        result = self.reduce([self.claim('PhD', 'MIT', 2000), self.claim('Ph.D.', 'Caltech', 2000)])
        self.assertEqual(result['state'], 'conflict')

    def test_undated_copy_is_dropped_and_reviewed_record_wins(self):
        undated = self.claim('PhD', 'MIT', None, 'official_profile')
        correction = self.claim('PhD', 'MIT', 2000, 'llm_audit')
        reviewed = self.claim('Ph.D.', 'MIT', 2000)
        result = self.reduce([undated, correction, reviewed], {reviewed['claim_id']: {'verdict': 'correct'}})
        self.assertEqual([d['claim_id'] for d in result['doctorates']], [reviewed['claim_id']])

    def test_degrees_from_different_years_are_both_kept(self):
        result = self.reduce([self.claim('PhD', 'MIT', 1995), self.claim('PhD', 'Caltech', 2005)])
        self.assertEqual(len(result['doctorates']), 2)

    def test_stored_claims_reject_unknown_fields(self):
        with self.assertRaisesRegex(ValueError, 'campaign'):
            ps.stored_claim({**self.claim('PhD', 'MIT', 2000), 'campaign': 'x'})


class EndToEndRunnerTests(unittest.TestCase):
    def test_collectors_fall_through_and_wikidata_is_strict(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'placement'
            out.mkdir()
            schools_json = Path(tmp) / 'schools.json'
            schools_json.write_text(json.dumps({'schools': {'iowa-state': {'lists': [{'url': 'https://www.engineering.iastate.edu/people/wp-json/wp/v2/profile?per_page=100&department=1121'}]}}}), encoding='utf8')

            leads = [
                # Riverside: an API miss falls back to the profile page
                {'person_id': 'p_ucr', 'school': 'riverside', 'school_name': 'University of California, Riverside', 'institution_id': 'I103635307', 'display_name': 'Mia Lin', 'clean_name': 'Mia Lin', 'search_name': 'Mia Lin', 'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'assistant', 'browser_dom_school': False, 'first_step': 'api', 'api': {'source': 'riverside-ece-api', 'profile_id': 'mlin'}, 'candidates': [{'url': 'https://ece.ucr.edu/mlin', 'origin': 'unique_profile_url'}], 'orcid': None, 'scholar_url': None, 'referer': None},
                # Iowa State: missing WP ID must NOT fabricate HTTP 200
                {'person_id': 'p_isu', 'school': 'iowa-state', 'school_name': 'Iowa State University', 'institution_id': 'I173911158', 'display_name': 'Noam Paz', 'clean_name': 'Noam Paz', 'search_name': 'Noam Paz', 'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'associate', 'browser_dom_school': False, 'first_step': 'api', 'api': {'source': 'isu-ecpe-wp', 'profile_id': '999'}, 'candidates': [], 'orcid': None, 'scholar_url': None, 'referer': None},
                # Wikidata employer mismatch check (UCSD must NOT match UCSF)
                {'person_id': 'p_wd', 'school': 'ucsd', 'school_name': 'University of California San Diego', 'institution_id': 'I36258959', 'display_name': 'Sam Ray', 'clean_name': 'Sam Ray', 'search_name': 'Sam Ray', 'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'full_or_unspecified_prof', 'browser_dom_school': False, 'first_step': 'search', 'api': None, 'candidates': [], 'orcid': None, 'scholar_url': None, 'referer': None},
                # import-html surname guard
                {'person_id': 'p_cap', 'school': 'princeton', 'school_name': 'Princeton University', 'institution_id': 'I20089843', 'display_name': 'Eve Cho', 'clean_name': 'Eve Cho', 'search_name': 'Eve Cho', 'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'associate', 'browser_dom_school': True, 'first_step': 'search', 'api': None, 'candidates': [{'url': 'https://ece.princeton.edu/people/eve-cho', 'origin': 'princeton_entry_id'}], 'orcid': None, 'scholar_url': None, 'referer': None},
            ]
            ps.atomic_write_jsonl(out / 'leads.jsonl', leads)

            wd_url_prefix = f'{pc.WIKIDATA_SPARQL}?'
            class WDFetcher(FakeFetcher):
                def fetch(self, url, **kwargs):
                    if url.startswith(wd_url_prefix):
                        return _ok(url, json.dumps({'results': {'bindings': [
                            {'item': {'value': 'https://www.wikidata.org/entity/Q1'}, 'emps': {'value': 'University of California San Francisco'}, 'eduLabel': {'value': 'MIT'}, 'degLabel': {'value': 'Ph.D.'}, 'endTime': {'value': '2010-01-01T00:00:00Z'}}
                        ]}}), 'application/sparql-results+json')
                    return super().fetch(url, **kwargs)

            fetcher = WDFetcher({
                'https://profiles.ucr.edu/api/profile/mlin': _ok('https://profiles.ucr.edu/api/profile/mlin', json.dumps({'bio': 'Assistant Professor'}), 'application/json'),
                'https://ece.ucr.edu/mlin': _ok('https://ece.ucr.edu/mlin', '<h1>Mia Lin</h1><h2>Education</h2><p>Ph.D. Stanford University, 2021</p>'),
                'https://www.engineering.iastate.edu/people/wp-json/wp/v2/profile?per_page=100&department=1121': _ok('https://www.engineering.iastate.edu/people/wp-json/wp/v2/profile?per_page=100&department=1121', '[]', 'application/json'),
            })

            pc.collect_apis(out_dir=out, fetcher=fetcher, schools_json=schools_json)
            isu_claims = ps.load_claims(out)['p_isu']
            self.assertNotIn('http_status', isu_claims[0])  # no fake HTTP 200!

            # Riverside missed in the API is picked up from its profile
            r2 = pc.collect_profiles(out_dir=out, workers=1, fetcher=fetcher)
            self.assertEqual(r2['processed'], 1)
            self.assertEqual(r2['claims_by_kind'], {'doctorate': 1})

            # Strict employer matching rejects UCSF for UCSD lead AND records miss so re-run won't loop!
            self.assertFalse(pc.employer_matches({'University of California San Francisco'}, 'University of California San Diego'))
            self.assertFalse(pc.employer_matches({'Smithsonian Institution'}, 'MIT'))
            rw1 = pc.search_wikidata(out_dir=out, fetcher=fetcher)
            self.assertEqual(rw1['claims_by_kind'], {'not_stated': 3})
            rw2 = pc.search_wikidata(out_dir=out, fetcher=fetcher)
            self.assertEqual(rw2['processed'], 0)

            # import-html rejects Cloudflare page missing surname
            hdir = Path(tmp) / 'captures'
            hdir.mkdir()
            (hdir / 'p_cap.html').write_text('<html><body>Just a moment... Verify you are human</body></html>', encoding='utf8')
            ri = pr.import_html(hdir, out)
            self.assertEqual(ri['skipped_surname_mismatch'], 1)

    def test_review_export_and_import_supersedes_false_positives(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'placement'
            out.mkdir()
            aliases = out / 'phd-institution-aliases.csv'
            with aliases.open('w', newline='', encoding='utf8') as f:
                w = csv.writer(f)
                w.writerow(['raw_name', 'institution_id', 'institution_name', 'country_code', 'status'])
                w.writerow(['MIT', 'https://openalex.org/I63966007', 'MIT', 'US', 'verified'])
                w.writerow(['Stanford University', 'https://openalex.org/I97018004', 'Stanford University', 'US', 'verified'])

            leads = [
                {'person_id': 'p_bad', 'school': 'mit', 'school_name': 'MIT', 'institution_id': 'I63966007', 'display_name': 'Alice Smith', 'clean_name': 'Alice Smith', 'search_name': 'Alice Smith', 'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'full', 'browser_dom_school': False, 'first_step': 'profile', 'api': None, 'candidates': [{'url': 'https://mit.edu/alice', 'origin': 'unique_profile_url'}], 'orcid': None},
                {'person_id': 'p_fix', 'school': 'mit', 'school_name': 'MIT', 'institution_id': 'I63966007', 'display_name': 'Bob Jones', 'clean_name': 'Bob Jones', 'search_name': 'Bob Jones', 'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'assistant', 'browser_dom_school': False, 'first_step': 'profile', 'api': None, 'candidates': [{'url': 'https://mit.edu/bob', 'origin': 'unique_profile_url'}], 'orcid': None},
            ]
            ps.atomic_write_jsonl(out / 'leads.jsonl', leads)
            c_bad = ps.doctorate_claim(person_id='p_bad', step='profile', source_type='official_profile', url='https://mit.edu/alice', observed_at='2026-12-18T00:00:00Z', degree_type='PhD', raw_institution='MIT', year=None, field=None, verbatim_quote='Student X PhD (now at MIT)', extraction_method='rule')
            c_bad2 = ps.doctorate_claim(person_id='p_bad', step='profile', source_type='official_profile', url='https://mit.edu/alice', observed_at='2026-12-18T00:00:00Z', degree_type='PhD', raw_institution='Stanford University', year=2020, field=None, verbatim_quote='Student Y PhD (now at Stanford)', extraction_method='rule')
            c_fix = ps.doctorate_claim(person_id='p_fix', step='profile', source_type='official_profile', url='https://mit.edu/bob', observed_at='2026-12-18T00:00:00Z', degree_type='PhD', raw_institution='MIT', year=2018, field=None, verbatim_quote='PhD Stanford University 2018 (faculty at MIT)', extraction_method='rule')
            ps.append_claims(out, 'mit', [c_bad, c_bad2, c_fix])

            pkt = pr.export_review(out, Path(tmp) / 'work')
            self.assertEqual(pkt['total_claims'], 3)

            verdicts_path = Path(tmp) / 'verdicts.jsonl'
            verdicts = [
                {'claim_id': c_bad['claim_id'], 'verdict': 'wrong_person', 'note': 'Former student X listed on page', 'reviewer': 'llm-test'},
                {'claim_id': c_bad2['claim_id'], 'verdict': 'wrong_person', 'note': 'Former student Y listed on page', 'reviewer': 'llm-test'},
                {'claim_id': c_fix['claim_id'], 'verdict': 'wrong_institution', 'note': 'Actual PhD is Stanford', 'reviewer': 'llm-test', 'corrected': {'raw_institution': 'Stanford University', 'year': 2018, 'verbatim_quote': 'PhD Stanford University 2018 (faculty at MIT)'}},
            ]
            ps.atomic_write_jsonl(verdicts_path, verdicts)
            res = pr.import_review(verdicts_path, out)
            self.assertEqual(res['verifications_written'], 3)
            self.assertEqual(res['superseding_claims_written'], 3)

            summary = ps.build_state(out_dir=out, affil_map_path=Path(tmp) / 'none.csv', aliases_path=aliases)
            by_id = {r['person_id']: r for r in summary['reduced']}
            self.assertEqual(by_id['p_bad']['doctorates'], [])
            self.assertEqual(by_id['p_fix']['state'], 'resolved')
            self.assertEqual(by_id['p_fix']['doctorates'][0]['raw_institution'], 'Stanford University')
            # Second prepare skips already-verified + superseded claims!
            self.assertEqual(pr.export_review(out, Path(tmp) / 'work')['total_claims'], 1)

    def test_orcid_search_unique_hit_and_ambiguous_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'placement'
            out.mkdir()
            leads = [
                {'person_id': 'p_ok', 'school': 'wisconsin', 'school_name': 'University of Wisconsin–Madison', 'institution_id': 'I135310074', 'display_name': 'Alan McMillan', 'clean_name': 'Alan McMillan', 'search_name': 'Alan McMillan', 'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'associate', 'browser_dom_school': False, 'first_step': 'search', 'api': None, 'candidates': [], 'orcid': None},
                {'person_id': 'p_amb', 'school': 'mit', 'school_name': 'Massachusetts Institute of Technology', 'institution_id': 'I63966007', 'display_name': 'Jun Wang', 'clean_name': 'Jun Wang', 'search_name': 'Jun Wang', 'appointment_category': 'regular', 'current_state': 'current', 'rank_observed': 'full', 'browser_dom_school': False, 'first_step': 'search', 'api': None, 'candidates': [], 'orcid': None},
            ]
            ps.atomic_write_jsonl(out / 'leads.jsonl', leads)

            class OrcidFetcher(FakeFetcher):
                def fetch(self, url, **kwargs):
                    if '/search/?q=' in url and 'McMillan' in url:
                        return _ok(url, json.dumps({'result': [{'orcid-identifier': {'path': '0000-0003-4502-6522'}}]}), 'application/json')
                    if '/search/?q=' in url and 'Wang' in url:
                        return _ok(url, json.dumps({'result': [{'orcid-identifier': {'path': '0000-0001-1111-1111'}}, {'orcid-identifier': {'path': '0000-0002-2222-2222'}}]}), 'application/json')
                    if '/0000-0003-4502-6522/educations' in url:
                        return _ok(url, json.dumps({'affiliation-group': [{'summaries': [{'education-summary': {'role-title': 'PhD', 'department-name': 'BME', 'organization': {'name': 'University of Wisconsin–Madison'}, 'end-date': {'year': {'value': '2007'}}}}]}]}), 'application/json')
                    if '/0000-0003-4502-6522/employments' in url:
                        return _ok(url, json.dumps({'affiliation-group': []}), 'application/json')
                    return super().fetch(url, **kwargs)

            r1 = pc.search_orcid(out_dir=out, workers=1, delay=0.0, fetcher=OrcidFetcher({}))
            self.assertEqual(r1['processed'], 2)
            self.assertEqual(r1['claims_by_kind'], {'doctorate': 1, 'not_stated': 1})
            c_ok = ps.load_claims(out)['p_ok'][0]
            self.assertEqual(c_ok['extraction_method'], 'orcid_search')
            self.assertEqual(c_ok['year'], 2007)
            self.assertIn('University of Wisconsin', pc.orcid_org_queries('University of Wisconsin–Madison'))
            # Re-run skips both (idempotent)
            r2 = pc.search_orcid(out_dir=out, workers=1, delay=0.0, fetcher=OrcidFetcher({}))
            self.assertEqual(r2['processed'], 0)


if __name__ == '__main__':
    unittest.main()
