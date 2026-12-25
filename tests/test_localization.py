"""Exercise locale generation, the preview boundary, and catalog validation."""
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))

from localize_site import FIELDS, STATIC_PAGES, install_localizations, load_locales


class LocalizationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        directory = Path(directory.name)
        self.site = directory / 'site'
        self.site.mkdir()
        source = ROOT / 'site'
        for part in ('core', 'locales'):
            shutil.copytree(source / part, self.site / part)
        inputs = [*STATIC_PAGES, *(prefix + name for prefix in FIELDS for name in
                                   ('data/areas.json', 'data/institutions.json', 'coverage-data.json'))]
        for part in inputs:
            destination = self.site / part
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / part, destination)
        for prefix in FIELDS:
            shutil.copytree(source / prefix / 'institution', self.site / prefix / 'institution')
        self.page_count = len(STATIC_PAGES) + len(list(self.site.rglob('institution/**/index.html')))
        self.stage = directory / 'public'
        self.stage.mkdir()
        shutil.copyfile(source / 'sitemap.xml', self.stage / 'sitemap.xml')
        self.catalog = self.site / 'locales/zh-hans.json'
        # Each test chooses what is published, whatever the live catalogs say.
        for path in (self.site / 'locales').glob('*.json'):
            if path.name != 'institutions.json':
                entry = json.loads(path.read_text(encoding='utf-8'))
                path.write_text(json.dumps({**entry, 'status': 'pilot'}), encoding='utf-8')

    def install(self, *pilots):
        return install_localizations(self.site, self.stage, '2026-12-23T00:00:00+00:00', pilots)

    def update_catalog(self, update):
        entry = json.loads(self.catalog.read_text(encoding='utf-8'))
        update(entry)
        self.catalog.write_text(json.dumps(entry), encoding='utf-8')

    def test_pilot_only_in_preview_and_unindexed(self):
        self.assertEqual(self.install(), [])
        self.assertFalse((self.stage / 'zh-hans').exists())
        localized = self.install('zh-Hans')
        self.assertEqual(len(localized), self.page_count)
        page = (self.stage / 'zh-hans/index.html').read_text(encoding='utf-8')
        self.assertIn('<html lang="zh-Hans">', page)
        self.assertIn('href="/styles.css', page)
        self.assertIn('href="/zh-hans/coverage"', page)
        self.assertIn('href="/zh-hans/biology/"', page)
        self.assertIn('<meta name="robots" content="noindex">', page)
        self.assertIn('<a href="#rankings">', page.replace('class="skip" ', ''))
        self.assertNotIn('/zh-hans/', (self.stage / 'sitemap.xml').read_text())

    def test_language_menu_orders_editions_and_marks_the_current_one(self):
        self.update_catalog(lambda entry: entry.update(status='published'))
        self.install('vi', 'id', 'bn', 'ar', 'es', 'hi', 'zh-Hant', 'ko')
        for path, current in (('index.html', 'English'), ('hi/methodology.html', 'हिंदी'),
                              ('zh-hans/biology/index.html', '简体中文')):
            page = (self.stage / path).read_text(encoding='utf-8')
            header = page[page.index('<header'):page.index('</header>')]
            self.assertEqual(header.count('class="language-menu"'), 1)
            menu = header[header.index('class="language-menu"'):]
            self.assertIn(f'{current}</summary>', menu)
            self.assertEqual(re.findall(r'hreflang="([^"]+)"', menu),
                             ['en', 'zh-Hans', 'zh-Hant', 'hi', 'es', 'ar', 'ko', 'bn', 'vi', 'id'])
            self.assertRegex(menu, f'aria-current="page">{current}</a>')

    def test_published_alternates_are_reciprocal_and_share_data(self):
        self.update_catalog(lambda entry: entry.update(status='published'))
        self.assertIn('zh-hans/index.html', self.install())
        for page in (self.stage / 'index.html', self.stage / 'zh-hans/index.html'):
            content = page.read_text(encoding='utf-8')
            self.assertIn('rel="alternate" hreflang="x-default"', content)
            self.assertIn('rel="alternate" hreflang="zh-Hans"', content)
        self.assertFalse((self.stage / 'zh-hans/data').exists())
        sitemap = (self.stage / 'sitemap.xml').read_text()
        for route in ('', 'methodology', 'coverage', 'institution/', 'biology/', 'earth-space/methodology'):
            self.assertIn(f'<loc>https://ecerankings.eding.dev/zh-hans/{route}</loc>', sitemap)
        self.assertNotIn('/zh-hans/404', sitemap)
        biology = (self.stage / 'zh-hans/biology/index.html').read_text(encoding='utf-8')
        self.assertIn('rel="canonical" href="https://ecerankings.eding.dev/zh-hans/biology/"', biology)
        self.assertNotIn('content="noindex"', biology)
        for prefix in ('', 'zh-hans/'):
            method = (self.stage / prefix / 'methodology.html').read_text(encoding='utf-8')
            self.assertIn('hreflang="zh-Hans" href="https://ecerankings.eding.dev/zh-hans/methodology"', method)
            self.assertIn('hreflang="en" href="https://ecerankings.eding.dev/methodology"', method)

    def test_japanese_german_and_portuguese_publication_metadata(self):
        codes = ('ja', 'de', 'pt-BR')
        for code in codes:
            path = self.site / f'locales/{code.lower()}.json'
            catalog = json.loads(path.read_text(encoding='utf-8'))
            catalog['status'] = 'published'
            path.write_text(json.dumps(catalog), encoding='utf-8')
        self.install()
        sitemap = (self.stage / 'sitemap.xml').read_text(encoding='utf-8')
        page_count = self.page_count
        for code in codes:
            prefix = code.lower()
            with self.subTest(code=code):
                pages = list((self.stage / prefix).rglob('*.html'))
                self.assertEqual(len(pages), page_count)
                self.assertEqual(sitemap.count(f'<loc>https://ecerankings.eding.dev/{prefix}/'), page_count - 1)
                for relative in ('index.html', 'biology/index.html', 'earth-space/index.html'):
                    page = (self.stage / prefix / relative).read_text(encoding='utf-8')
                    self.assertIn(f'<html lang="{code}">', page)
                    self.assertNotIn('content="noindex"', page)
                    for alternate in ('en', *codes):
                        self.assertIn(f'rel="alternate" hreflang="{alternate}"', page)
                not_found = (self.stage / prefix / '404.html').read_text(encoding='utf-8')
                self.assertIn('content="noindex"', not_found)

    def test_english_source_formula_shared_assets_and_static_links(self):
        self.install('zh-Hans')
        method = (self.stage / 'zh-hans/methodology.html').read_text(encoding='utf-8')
        self.assertIn('<h1>排名方法</h1>', method)
        self.assertIn('<p class="formula">score = (∏ (1 + count<sub>i</sub>))<sup>1/n</sup> − 1</p>', method)
        self.assertIn('href="/zh-hans/coverage"', method)
        profile = (self.stage / 'zh-hans/institution/georgia-institute-of-technology/index.html').read_text(encoding='utf-8')
        self.assertIn('<h1>Georgia Institute of Technology</h1>', profile)
        self.assertIn('href="/zh-hans/#open=I130701444"', profile)
        self.assertIn('href="/zh-hans/institution/"', profile)
        self.assertIn('href="/zh-hans/methodology"', profile)
        self.assertIn('<h2>历年美国排名</h2>', profile)
        self.assertIn('"inLanguage":"zh-Hans"', profile)
        sister = (self.stage / 'zh-hans/biology/institution/stanford-university/index.html').read_text(encoding='utf-8')
        self.assertIn('年美国生命科学研究排名', sister)
        self.assertIn('href="/zh-hans/biology/methodology"', sister)
        self.assertIn('"url":"https://biologyrankings.eding.dev/zh-hans/institution/stanford-university/"', sister)
        self.assertRegex(sister, r'<cite dir="ltr">BiologyRankings, \d{4}-\d{2}-\d{2}, https://biologyrankings\.eding\.dev/institution/stanford-university/</cite>')
        error = (self.stage / 'zh-hans/404.html').read_text(encoding='utf-8')
        self.assertIn('href="/zh-hans/"', error)

    def test_persian_writing_direction_and_ascii_digits(self):
        paths = self.install('fa')
        self.assertIn('fa/404.html', paths)
        self.assertIn('fa/earth-space/coverage.html', paths)
        for name in paths:
            page = (self.stage / name).read_text(encoding='utf-8')
            self.assertIn('<html lang="fa" dir="rtl">', page)
            self.assertNotRegex(page, r'[يك٠-٩۰-۹]')
        english = (self.stage / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<html lang="en">', english)
        self.assertIn('<a dir="rtl" href="/fa/" lang="fa" hreflang="fa"', english)
        methodology = (self.stage / 'fa/methodology.html').read_text(encoding='utf-8')
        self.assertIn('score = (∏ (1 + count<sub>i</sub>))', methodology)
        self.assertNotIn('/fa/', (self.stage / 'sitemap.xml').read_text(encoding='utf-8'))

    def test_pilot_aliases_stay_in_the_requested_preview(self):
        self.update_catalog(lambda entry: entry.update(status='published'))
        english = self.stage / 'index.html'

        def names():
            localization = english.read_text(encoding='utf-8').split('id="ranking-localization">', 1)[1]
            return json.loads(localization.split('</script>', 1)[0])['names']

        self.install()
        self.assertFalse(any('uk' in entries for entries in names().values()))
        self.install('uk')
        preview_names = names()
        self.assertTrue(any('uk' in entries for entries in preview_names.values()))
        self.assertFalse(any('ar' in entries for entries in preview_names.values()))

    def test_ukrainian_static_numbers_match_the_ranking_locale(self):
        self.install('uk')
        profile_path = 'institution/georgia-institute-of-technology/index.html'
        english = (self.site / profile_path).read_text(encoding='utf-8')
        localized = (self.stage / 'uk' / profile_path).read_text(encoding='utf-8')
        self.assertRegex(english, r'<dd>\d,\d{3}\.\d</dd>')
        self.assertRegex(localized, '<dd>\\d\N{NO-BREAK SPACE}\\d{3},\\d</dd>')
        directory = (self.stage / 'uk/institution/index.html').read_text(encoding='utf-8')
        self.assertRegex(directory, r'<span class="s">\d+,\d{2}</span>')
        ranking = (self.stage / 'uk/index.html').read_text(encoding='utf-8')
        self.assertRegex(ranking, r'<td class="num score">\d+,\d{2}</td>')

    def test_missing_dynamic_message_fails_validation(self):
        self.update_catalog(lambda entry: entry['messages'].pop('Updated {date}'))
        with self.assertRaisesRegex(ValueError, 'missing.*Updated'):
            load_locales(self.site)

    def test_missing_placeholder_fails_validation(self):
        self.update_catalog(lambda entry: entry['messages'].update({'Updated {date}': '更新于'}))
        with self.assertRaisesRegex(ValueError, 'placeholder mismatch'):
            load_locales(self.site)

    def test_aliases_require_published_institution_identity(self):
        path = self.site / 'locales/institutions.json'
        entries = json.loads(path.read_text(encoding='utf-8'))
        entries['https://openalex.org/I0'] = next(iter(entries.values()))
        path.write_text(json.dumps(entries), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Unknown localization institution'):
            load_locales(self.site)

    def test_name_can_belong_only_to_a_sister_field(self):
        path = self.site / 'locales/institutions.json'
        entry = json.loads(path.read_text(encoding='utf-8'))
        entry['https://openalex.org/I100288624'] = {
            'zh-Hans': {'name': '约翰英纳斯中心', 'source': 'https://www.jic.ac.uk/'},
        }
        path.write_text(json.dumps(entry), encoding='utf-8')
        _, _, names = load_locales(self.site)
        self.assertIn('https://openalex.org/I100288624', names)

    def test_new_public_page_requires_localization(self):
        html_files = [path.relative_to(self.site).as_posix() for path in self.site.rglob('*.html')]
        html_files.append('new-public-page.html')
        with self.assertRaisesRegex(ValueError, 'missing.*new-public-page.html'):
            install_localizations(self.site, self.stage, '2026-12-23T00:00:00+00:00', html_files=html_files)
