"""llms.txt describes each site from its own data and links only to pages that exist."""
import json
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from llms_txt import llms_text  # noqa: E402
from split_sites import NAMES, ORIGINS  # noqa: E402


class LlmsTxtTests(unittest.TestCase):
    def test_every_link_resolves_and_every_area_is_listed(self):
        roots = {field: ROOT / 'site' if field == 'ece' else ROOT / 'site' / field for field in ORIGINS}
        for field, site in roots.items():
            with self.subTest(field=field):
                text = llms_text(field, site)
                self.assertTrue(text.startswith(f'# {NAMES[field]}\n\n> '))
                for area in json.loads((site / 'data/areas.json').read_text())['areas'].values():
                    self.assertIn(f'[{area["name"]}]', text)
                for url in re.findall(r'\]\((https://[^)]+)\)', text):
                    owner = next((name for name, origin in ORIGINS.items() if url.startswith(origin)), None)
                    if owner:
                        path = url.removeprefix(ORIGINS[owner])
                        candidates = [roots[owner] / path, roots[owner] / path / 'index.html', roots[owner] / f'{path}.html']
                        self.assertTrue(any(file.is_file() for file in candidates), url)


if __name__ == '__main__':
    unittest.main()
