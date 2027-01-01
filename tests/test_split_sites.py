"""Each field is published at its own address, and the old addresses redirect there."""
import pathlib
import re
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from split_sites import NAMES, ORIGINS, address, redirects, rewrite_page, rewrite_url, split_sites  # noqa: E402

CODES = ['es', 'zh-hans']


class SplitSitesTests(unittest.TestCase):
    def test_paths_move_to_the_root_and_keep_their_language(self):
        for path, expected in {
            '/': ('ece', '/'),
            '/biology/': ('biology', '/'),
            '/biology': ('biology', '/'),
            '/es/biology/data/a.json': ('biology', '/es/data/a.json'),
            '/zh-hans/earth-space/methodology': ('earth-space', '/zh-hans/methodology'),
            '/institution/biology/': ('ece', '/institution/biology/'),
            '/es/': ('ece', '/es/'),
        }.items():
            with self.subTest(path=path):
                self.assertEqual(address(path, CODES), expected)

    def test_links_between_sites_are_absolute_and_links_within_one_are_not(self):
        biology, earth = ORIGINS['biology'], ORIGINS['earth-space']
        for value, page, field, expected in (
            ('../', '/biology/index.html', 'biology', ORIGINS['ece']),
            ('../methodology.html', '/biology/index.html', 'biology', ORIGINS['ece'] + 'methodology.html'),
            ('../earth-space/', '/biology/index.html', 'biology', earth),
            ('./', '/biology/index.html', 'biology', '/'),
            ('../core/engine.js', '/biology/index.html', 'biology', '/core/engine.js'),
            ('styles.css?v=1', '/biology/index.html', 'biology', '/styles.css?v=1'),
            ('/es/biology/', '/es/index.html', 'ece', biology + 'es/'),
            ('biology/', '/index.html', 'ece', biology),
            ('styles.css', '/index.html', 'ece', 'styles.css'),
            ('#rankings', '/biology/index.html', 'biology', '#rankings'),
            ('https://ecerankings.eding.dev/es/biology/', '/es/biology/index.html', 'biology', biology + 'es/'),
            (earth + 'methodology', '/earth-space/methodology.html', 'earth-space', earth + 'methodology'),
            ('https://eding.dev/', '/biology/index.html', 'biology', 'https://eding.dev/'),
        ):
            with self.subTest(value=value, field=field):
                self.assertEqual(rewrite_url(value, page, field, CODES), expected)

    def test_page_route_in_the_translation_payload_moves_too(self):
        page = ('<meta property="og:url" content="https://ecerankings.eding.dev/es/biology/">'
                '<script type="application/json" id="ranking-localization">'
                '{"page":"/biology/","messages":{"a":"\\u003cb>"}}</script>')
        result = rewrite_page(page, '/es/biology/index.html', 'biology', CODES)
        self.assertIn('content="https://biologyrankings.eding.dev/es/"', result)
        self.assertIn('"page":"/"', result)
        self.assertNotIn('<b>', result)

    def test_every_old_address_redirects_permanently(self):
        rules = [line.split() for line in redirects(CODES).splitlines()]
        self.assertTrue(all(status == '301' for _, _, status in rules))
        self.assertIn(['/biology', 'https://biologyrankings.eding.dev/', '301'], rules)
        self.assertIn(['/es/earth-space/*', 'https://earthspacerankings.eding.dev/es/:splat', '301'], rules)
        wildcards = ['*' in source for source, _, _ in rules]
        self.assertEqual(wildcards, sorted(wildcards))
        self.assertLessEqual(sum(wildcards), 100, 'Cloudflare Pages allows 100 wildcard redirects')

    def test_each_site_gets_its_own_index_files_and_error_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage, out = pathlib.Path(tmp) / 'stage', pathlib.Path(tmp) / 'out'
            origin = ORIGINS['ece']
            files = {
                'index.html': '<a href="biology/">Biology</a>', 'biology/index.html': '<a href="../">ECE</a>',
                'earth-space/index.html': '', 'es/index.html': '', 'es/biology/index.html': '',
                'es/earth-space/index.html': '', '404.html': 'Not found · ResearchRankings',
                'es/404.html': 'No encontrada · ResearchRankings', 'core/engine.js': 'shared', '_headers': '/*\n  X: y\n',
                'sitemap.xml': f'<loc>{origin}</loc><loc>{origin}biology/</loc><loc>{origin}es/earth-space/</loc>',
            }
            for name, text in files.items():
                (stage / name).parent.mkdir(parents=True, exist_ok=True)
                (stage / name).write_text(text)
            split_sites(stage, out, {'es'})
            expected = {'ece': [origin], 'biology': [ORIGINS['biology']], 'earth-space': [ORIGINS['earth-space'] + 'es/']}
            for field, urls in expected.items():
                with self.subTest(field=field):
                    self.assertEqual(re.findall('<loc>(.*?)</loc>', (out / field / 'sitemap.xml').read_text()), urls)
                    self.assertIn(f'Sitemap: {ORIGINS[field]}sitemap.xml', (out / field / 'robots.txt').read_text())
                    self.assertTrue((out / field / 'core/engine.js').is_file())
                    for page in ('404.html', 'es/404.html'):
                        self.assertIn(NAMES[field], (out / field / page).read_text())
                    self.assertEqual((out / field / '_redirects').exists(), field == 'ece')

    def test_source_pages_name_the_same_addresses(self):
        for field in ('biology', 'earth-space'):
            page = (ROOT / 'site' / field / 'index.html').read_text()
            self.assertIn(f'<link rel="canonical" href="{ORIGINS[field]}">', page)
        self.assertIn(f'Sitemap: {ORIGINS["ece"]}sitemap.xml', (ROOT / 'site/robots.txt').read_text())


if __name__ == '__main__':
    unittest.main()
