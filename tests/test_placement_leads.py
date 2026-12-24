"""Tests for pipeline/placement_leads.py."""
from collections import Counter
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'pipeline') not in sys.path:
    sys.path.insert(0, str(ROOT / 'pipeline'))

import placement_leads as pl


class PlacementLeadsTest(unittest.TestCase):
    def test_clean_name_strips_credentials_and_inverts_last_first(self):
        self.assertEqual(pl.clean_name('Afshari, Ehsan'), 'Ehsan Afshari')
        self.assertEqual(pl.clean_name('Li, Shuang'), 'Shuang Li')
        self.assertEqual(pl.clean_name('Gerard L. Cot&eacute;'), 'Gerard L. Coté')
        self.assertEqual(pl.clean_name('Saroj Chand , PhD'), 'Saroj Chand')
        self.assertEqual(pl.clean_name('Dr. Ji Chen, Fellow IEEE, Fellow AIMBE'), 'Ji Chen')
        self.assertEqual(pl.clean_name('Dr. Aaron Becker, Senior Member IEEE'), 'Aaron Becker')
        self.assertEqual(pl.clean_name('Arash Kheradvar, M.D., Ph.D.'), 'Arash Kheradvar')
        self.assertEqual(pl.clean_name('Robert W. Heath Jr.'), 'Robert W. Heath Jr.')
        self.assertEqual(pl.clean_name('Blaauw, David T.'), 'David T. Blaauw')
        self.assertEqual(pl.clean_name('Seyed Hossein Miri Lavasani, PhD, MS, BS'), 'Seyed Hossein Miri Lavasani')
        self.assertEqual(pl.clean_name('Dr. Wei-Chuan Shih, Fellow SPIE, Senior Member NAI, OSA, IEEE'), 'Wei-Chuan Shih')
        self.assertEqual(pl.clean_name('Antonsen, Jr., Thomas M.'), 'Thomas M. Antonsen, Jr.')
        self.assertEqual(pl.clean_name('Dr. Weidong Zhou, SPIE Fellow, OSA Fellow, Distinguished University Professor'), 'Weidong Zhou')
        self.assertEqual(pl.search_name('Frank J. "Fritz" Claydon'), 'Frank J. Claydon')
        self.assertEqual(pl.search_name('Yu [Kevin] Cao'), 'Yu Cao')

    def test_repair_recovered_url(self):
        urls, note = pl.repair_recovered_url(
            'binghamton',
            'https://www.binghamton.edu/electrical-computer-engineering/profile.html?id=eakyol',
        )
        self.assertEqual(note, 'insert_people_segment')
        self.assertEqual(urls[0], 'https://www.binghamton.edu/electrical-computer-engineering/people/profile.html?id=eakyol')
        urls, note = pl.repair_recovered_url('fiu', 'https://cec.fiu.edu/about/profiles/elias-alwan.html')
        self.assertEqual(note, 'insert_directory_segment')
        self.assertEqual(urls[0], 'https://cec.fiu.edu/about/directory/profiles/elias-alwan.html')
        urls, note = pl.repair_recovered_url('lsu', 'https://www.ece.lsu.edu/fac/ding.php')
        self.assertEqual(note, 'php_to_html_primary')
        self.assertEqual(urls, ['https://www.ece.lsu.edu/fac/ding.html', 'https://www.ece.lsu.edu/fac/ding.php'])

    def test_extract_lead_emits_school_name_bare_orcid_and_handles_empty_lists(self):
        p = {
            'id': 'p_orcid',
            'display_name': 'Jane Doe',
            'profile_urls': ['https://www.binghamton.edu/electrical-computer-engineering/profile.html?id=jdoe'],
            'appointments': [{'institution_id': 'I1', 'category': 'regular', 'current_state': 'current', 'decision': {'status': 'included'}}],
            'claims': [{'property': 'directory_title', 'value': 'Assistant Professor'}],
            'identifiers': [
                {'namespace': 'orcid', 'value': 'https://orcid.org/0000-0002-1825-0097'},
                {'namespace': 'openalex', 'value': 'https://openalex.org/A123'},
            ],
        }
        cu = pl.canonical_url(p['profile_urls'][0])
        lead = pl.extract_lead(p, 'binghamton', 'Binghamton University', {'lists': []}, Counter({cu: 1}), set(), set())
        self.assertEqual(lead['school_name'], 'Binghamton University')
        self.assertEqual(lead['orcid'], '0000-0002-1825-0097')
        self.assertIsNone(lead['referer'])
        self.assertEqual(lead['url_fixes_applied'], ['insert_people_segment'])
        self.assertIn('/people/profile.html', lead['candidates'][0]['url'])

    def test_extract_lead_routes_and_filters(self):
        # 1. Michigan portrait jpg rejected
        p_mich = {
            'id': 'p1', 'display_name': 'Afshari, Ehsan',
            'profile_urls': ['https://ece.engin.umich.edu/people/directory/faculty'],
            'directory_entry_ids': ['umich-ece-directory:https://eecs.engin.umich.edu/wp-content/uploads/portraits/afshari.jpg#name=Afshari, Ehsan'],
            'appointments': [{'institution_id': 'I1', 'category': 'regular', 'current_state': 'current', 'decision': {'status': 'included'}}],
            'claims': [{'property': 'directory_title', 'value': 'Associate Professor'}],
            'identifiers': [],
        }
        cu = pl.canonical_url(p_mich['profile_urls'][0])
        lead = pl.extract_lead(p_mich, 'michigan', 'University of Michigan', {}, Counter({cu: 10}), set(), {'michigan'})
        self.assertEqual(lead['clean_name'], 'Ehsan Afshari')
        self.assertEqual(lead['first_step'], 'search')
        self.assertEqual(lead['candidates'], [])
        self.assertIsNone(lead['api'])

        # 2. Princeton browser-DOM school retains recovered URL
        p_prin = {
            'id': 'p2', 'display_name': 'Maria Apostolaki',
            'profile_urls': ['https://ece.princeton.edu/people-list/faculty'],
            'directory_entry_ids': ['princeton-ece:/people/maria-apostolaki'],
            'appointments': [{'institution_id': 'I2', 'category': 'regular', 'current_state': 'current', 'decision': {'status': 'included'}}],
            'claims': [{'property': 'directory_title', 'value': 'Assistant Professor'}],
            'identifiers': [],
        }
        cu = pl.canonical_url(p_prin['profile_urls'][0])
        lead = pl.extract_lead(p_prin, 'princeton', 'Princeton University', {}, Counter({cu: 5}), set(), {'princeton'})
        self.assertEqual(lead['candidates'][0]['url'], 'https://ece.princeton.edu/people/maria-apostolaki')
        self.assertEqual(lead['first_step'], 'search')

        # 3. ASU API-backed
        p_asu = {
            'id': 'p3', 'display_name': 'Martin Reisslein',
            'profile_urls': ['https://search.asu.edu/api/v1/webdir-profiles/faculty-staff/filtered?dept_ids=1663&size=200'],
            'directory_entry_ids': ['asu-ecee-api:mreissl'],
            'appointments': [{'institution_id': 'I3', 'category': 'regular', 'current_state': 'current', 'decision': {'status': 'included'}}],
            'claims': [{'property': 'directory_title', 'value': 'Professor'}],
            'identifiers': [],
        }
        cu = pl.canonical_url(p_asu['profile_urls'][0])
        lead = pl.extract_lead(p_asu, 'asu', 'Arizona State University', {}, Counter({cu: 84}), set(), set())
        self.assertEqual(lead['first_step'], 'api')
        self.assertEqual(lead['api'], {'source': 'asu-ecee-api', 'profile_id': 'mreissl'})


if __name__ == '__main__':
    unittest.main()
