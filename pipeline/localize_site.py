#!/usr/bin/env python3
"""Validate ECE translations and generate locale pages during static packaging."""
import argparse
from collections import Counter
from datetime import datetime
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from aggregation_runtime import file_pool
from split_sites import ORIGINS


SITE = Path(__file__).resolve().parents[1] / 'site'
ATTR = re.compile(r'([\w:-]+)="([^"]*)"')
PLACEHOLDER = re.compile(r'\{(\w+)\}')
LOCALE = re.compile(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*')
# Balance speaker reach and cultural prominence with U.S. university enrollment
# by place of origin (IIE Open Doors 2025/26). Keep Chinese scripts together.
LANGUAGE_MENU_ORDER = (
    'en', 'zh-Hans', 'zh-Hant', 'hi', 'es', 'ar', 'fr', 'ko', 'bn', 'pt-BR', 'vi',
    'ja', 'id', 'de', 'te', 'ta', 'fa', 'tr', 'ru', 'th', 'it', 'pl', 'uk', 'nl',
)
RUNTIME = re.compile(r"\b(?:tr|th)\(\s*('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")")
RUNTIME_FILES = ('engine.js', 'state.js', 'controls.js', 'table.js', 'trends.js', 'details.js', 'tooltips.js',
                 'compare-view.js', 'comparison.js', 'rank-history.js', 'year-strip.js', 'faculty.js',
                 'localization.js', 'coverage.js', 'paper-details.js')
STATIC_PAGES = ('index.html', 'methodology.html', 'coverage.html', '404.html',
                'biology/index.html', 'biology/methodology.html', 'biology/coverage.html',
                'earth-space/index.html', 'earth-space/methodology.html', 'earth-space/coverage.html')
RANKING_PAGES = {'index.html', 'biology/index.html', 'earth-space/index.html'}
FIELDS = {'': 'ece', 'biology/': 'biology', 'earth-space/': 'earth-space'}
PROFILE = re.compile(r'(?:biology/|earth-space/)?institution/')
DEFAULT_ORIGIN = ORIGINS['ece']
DATES = re.compile(r'Updated .+?(?=\s*·|$)', re.S)
LD = re.compile(r'(<script type="application/ld\+json">)(.*?)(</script>)', re.S)
YEAR_RANGE = r'(?P<first>\d{4})–(?P<last>\d{4})'
COUNT = r'[\d,]+'
DISPLAY_NUMBER = re.compile(r'(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?')
# Grouping mark and fewest grouped digits in comma-decimal locales, as Intl.NumberFormat writes them.
DISPLAY_NUMBER_FORMATS = {
    **dict.fromkeys(('de', 'id', 'nl', 'pt-BR', 'tr', 'vi'), ('.', 4)),
    **dict.fromkeys(('es', 'it'), ('.', 5)),
    **dict.fromkeys(('ru', 'uk'), ('\N{NO-BREAK SPACE}', 4)),
    'pl': ('\N{NO-BREAK SPACE}', 5), 'fr': ('\N{NARROW NO-BREAK SPACE}', 4),
}
SUBJECT = r'(?P<subject>electrical and computer engineering|ECE|biology|Earth and space science)'
SITE_NAME = r'(?P<brand> · \w+Rankings)?'
PAGE_PATTERNS = (
    (rf'Top (?P<count>{COUNT}) US institutions in {SUBJECT} research, {YEAR_RANGE}{SITE_NAME}',
     'Top {count} US institutions in {subject} research, {first}–{last}{brand}'),
)
SCHOOL_PATTERNS = (
    (r'View 1 (?P<area>.+) paper', 'View 1 {area} paper'),
    (r'View (?P<count>[\d,]+) (?P<area>.+) papers', 'View {count} {area} papers'),
    (rf'(?P<name>.+) ranks #(?P<rank>{COUNT}) of (?P<count>{COUNT}) US institutions in {SUBJECT} research, {YEAR_RANGE}\.',
     '{name} ranks #{rank} of {count} US institutions in {subject} research, {first}–{last}.'),
    (rf'(?P<name>.+?) {SUBJECT} research ranking{SITE_NAME}', '{name} {subject} research ranking{brand}'),
    (r'(?P<name>.+): US rank by year\. (?P<ranks>.+)', '{name}: US rank by year. {ranks}'),
    (rf'of (?P<count>{COUNT})', 'of {count}'),
)

TEXT_ATTRS = {'aria-label', 'title', 'placeholder', 'data-dark-label', 'data-light-label'}
PAGE_META = {'description', 'og:title', 'og:description'}
CANONICAL = re.compile(r'<link rel="canonical" href="([^"]+)">')


def public_route(filename):
    if filename.endswith('index.html'):
        return '/' + filename.removesuffix('index.html')
    return '/' + filename.removesuffix('.html')


def localized_route(route, code):
    return route if code == 'en' else f'/{code.lower()}{route}'


def public_pages(site):
    pages = {name: (site / name).read_text(encoding='utf-8') for name in STATIC_PAGES}
    pages.update({path.relative_to(site).as_posix(): path.read_text(encoding='utf-8') for prefix in FIELDS
                  for path in sorted((site / prefix / 'institution').rglob('index.html'))})
    return pages


def field_registries(site):
    return {field: read_json(site / f'{prefix}data/areas.json')['areas']
            for prefix, field in FIELDS.items()}


def institution_ids(site):
    """Every institution name across the fields, with the IDs that use it."""
    ids = {}
    for prefix in FIELDS:
        for institution_id, entry in read_json(site / f'{prefix}data/institutions.json').items():
            ids.setdefault(entry['name'], set()).add(institution_id)
    return ids


def english_area_ids(site, registries):
    names = {area['name']: key for registry in registries.values() for key, area in registry.items()}
    rank = (site / 'core/rank.js').read_text(encoding='utf-8')
    overrides = rank.split('const AREA_LABELS = {', 1)[1].split('};', 1)[0]
    names.update({label: key for key, label in re.findall(r"(\w+): '([^']+)'", overrides)})
    return names


def substitutions(template, values, *, rtl=False):
    def value(match):
        text = values[match[1]]
        return f'\u2068{text}\u2069' if rtl and text else text

    return PLACEHOLDER.sub(value, template)


ARROW_MIRROR = str.maketrans('→←', '←→')


def display_number(text, code):
    number_format = DISPLAY_NUMBER_FORMATS.get(code)
    match = DISPLAY_NUMBER.fullmatch(text) if number_format else None
    if not match:
        return text
    whole, fraction = match.groups()
    separator, min_digits = number_format
    if ',' in whole:
        whole = whole.replace(',', separator if len(whole.replace(',', '')) >= min_digits else '')
    return f'{whole},{fraction}' if fraction is not None else whole


class SitePage(HTMLParser):
    """Translate static HTML without copying the shared site templates or data."""

    def __init__(self, filename, source, origin, routes, people, area_ids, *,
                 locale=None, code='en', date=''):
        super().__init__()
        self.filename = filename
        self.source = source
        self.locale = locale or {}
        self.messages = self.locale.get('messages', {})
        self.code = code
        self.rtl = self.locale.get('direction') == 'rtl'
        self.origin = origin
        self.route = public_route(filename)
        self.url = urljoin(origin, self.route)
        self.routes = routes
        self.people = people
        self.area_ids = area_ids
        self.date = date
        self.keys = set()
        self.edits = []
        self.starts = [0, *(match.end() for match in re.finditer('\n', source))]
        self.skipped = None
        self.feed(source)
        self.close()

    def source_offset(self):
        line, column = self.getpos()
        return self.starts[line - 1] + column

    def translate(self, text):
        is_profile = bool(PROFILE.match(self.filename))
        if is_profile or self.filename in RANKING_PAGES:
            localized_number = display_number(text, self.code)
            if localized_number != text:
                return localized_number
        if self.rtl:
            if text in {'→', '←'}:
                return text.translate(ARROW_MIRROR)
            if re.fullmatch(r'(?:← )?#\d+(?: →)?', text):
                return re.sub(r'#\d+', lambda rank: f'\u2066{rank[0]}\u2069',
                              text.translate(ARROW_MIRROR))
        if (text not in {'.', ','} and not any(char.isalpha() for char in text)) or text in {'i', 'n'}:
            return text
        if text in self.people:
            return self.people[text]
        for pattern, template in PAGE_PATTERNS:
            if match := re.fullmatch(pattern, text):
                return self.message(template, **self.with_subject(match.groupdict('')))
        if is_profile:
            if text in self.area_ids:
                return self.locale.get('areas', {}).get(self.area_ids[text], text)
            if DATES.match(text):
                if self.code != 'en':
                    return DATES.sub(lambda _: self.message('Updated {date}', date=self.date), text, count=1)
                return text
            for pattern, template in SCHOOL_PATTERNS:
                match = re.fullmatch(pattern, text)
                if not match:
                    continue
                values = match.groupdict('')
                if 'name' in values:
                    values['name'] = self.people.get(values['name'], values['name'])
                if values.get('area') in self.area_ids:
                    area = values['area']
                    values['area'] = self.locale.get('areas', {}).get(self.area_ids[area], area)
                if 'ranks' in values:
                    values['ranks'] = values['ranks'].replace('unranked', self.message('unranked'))
                return self.message(template, **self.with_subject(values))
        return self.message(text)

    def with_subject(self, values):
        return {**values, 'subject': self.message(values['subject'])} if 'subject' in values else values

    def message(self, key, **values):
        self.keys.add(key)
        text = self.messages.get(key, key)
        if 'count' in values and PROFILE.match(self.filename):
            values['count'] = display_number(values['count'], self.code)
        return substitutions(text, values, rtl=self.rtl) if values else text

    def local_url(self, value, *, absolute=False):
        if not value or value.startswith(('#', '?')):
            return value
        target = urlsplit(urljoin(self.url, value))
        for prefix, field in FIELDS.items():
            # A sister site's own address, as its pages give it: keep the site, change the language.
            if prefix and value.startswith(ORIGINS[field]):
                route = self.routes.get(f'/{prefix.rstrip("/")}{target.path}')
                return value if route is None else urljoin(ORIGINS[field], localized_route(target.path, self.code)) + (
                    f'#{target.fragment}' if target.fragment else '')
        if target.netloc != urlsplit(self.origin).netloc or target.scheme not in {'http', 'https'}:
            return value
        route = self.routes.get(target.path)
        path = localized_route(route, self.code) if route is not None else target.path
        return urlunsplit((target.scheme if absolute else '', target.netloc if absolute else '',
                           path, target.query, target.fragment))

    def handle_starttag(self, tag, attrs):
        if self.skipped:
            return
        attrs = dict(attrs)
        if tag in {'script', 'style', 'cite'} or attrs.get('id') == 'data-stamp' or (
                {'formula', 'cc'} & set((attrs.get('class') or '').split())):
            self.skipped = tag
        original = self.get_starttag_text()
        start = self.source_offset()

        def attribute(match):
            key, raw = match.groups()
            value = html.unescape(raw)
            if key in TEXT_ATTRS or (tag == 'meta' and key == 'content' and (
                    attrs.get('name') in PAGE_META or attrs.get('property') in PAGE_META)):
                value = self.translate(value)
            elif self.code != 'en':
                if tag == 'html' and key == 'lang':
                    value = self.code
                elif (tag == 'link' and attrs.get('rel') == 'canonical' and key == 'href') or (
                        tag == 'meta' and attrs.get('property') == 'og:url' and key == 'content'):
                    value = urljoin(self.origin, localized_route(self.route, self.code))
                elif key in {'href', 'src'}:
                    value = self.local_url(value)
            return match.group() if value == html.unescape(raw) else f'{key}="{html.escape(value)}"'

        updated = ATTR.sub(attribute, original)
        if self.rtl and tag == 'html':
            updated = updated[:-1] + ' dir="rtl">'
        if self.code != 'en' and tag == 'script' and (attrs.get('src') or '').endswith('core/theme.js'):
            for kind in ('light', 'dark'):
                if f'data-{kind}-label' not in attrs:
                    label = self.message(f'Switch to {kind} mode')
                    updated = updated[:-1] + f' data-{kind}-label="{html.escape(label)}">'
        if updated != original:
            self.edits.append((start, start + len(original), updated))

    def handle_endtag(self, tag):
        if self.skipped == tag:
            self.skipped = None

    def handle_data(self, data):
        if self.skipped:
            return
        key = data.strip()
        if not key:
            return
        # The browser points a closed row's triangle along the reading direction.
        translated = '◂' if self.rtl and key == '▸' else self.translate(key)
        if translated == key:
            return
        start = self.source_offset()
        end = self.source.index('<', start)
        raw = self.source[start:end]
        before = raw[:len(raw) - len(raw.lstrip())]
        after = raw[len(raw.rstrip()):]
        self.edits.append((start, end, before + html.escape(translated) + after))

    def structured_data(self, value, key=''):
        if isinstance(value, list):
            return [self.structured_data(item, key) for item in value]
        if isinstance(value, dict):
            result = {k: self.structured_data(v, k) for k, v in value.items()}
            if value.get('@type') in {'WebSite', 'WebPage', 'CollectionPage', 'Dataset'}:
                result['inLanguage'] = self.code
            return result
        if isinstance(value, str):
            if key in {'@id', 'url', 'item'}:
                return self.local_url(value, absolute=True)
            if key in {'name', 'description'}:
                return self.translate(value)
        return value

    def render(self):
        result = self.source
        for start, end, replacement in reversed(self.edits):
            result = result[:start] + replacement + result[end:]
        if self.code != 'en':
            result = LD.sub(lambda match: match[1] + script_json(self.structured_data(json.loads(match[2])))
                            + match[3], result)
        return result


def route_index(pages):
    return {path: public_route(name) for name in pages for path in ('/' + name, public_route(name))}


def source_messages(site, pages, registries):
    origin = site_origin(pages)
    routes = route_index(pages)
    people = {name: name for name in institution_ids(site)}
    area_ids = english_area_ids(site, registries)
    keys = {'Language', 'View in {language}'}
    for name, source in pages.items():
        page = SitePage(name, source, origin, routes, people, area_ids)
        for match in LD.finditer(source):
            page.structured_data(json.loads(match[2]))
        keys.update(page.keys)
    for filename in RUNTIME_FILES:
        for match in RUNTIME.finditer((site / 'core' / filename).read_text(encoding='utf-8')):
            keys.add(re.sub(r"""\\(['"\\])""", r"\1", match[1][1:-1]))
    for prefix in FIELDS:
        coverage = read_json(site / f'{prefix}coverage-data.json')
        keys.update(note for area in coverage['areas'] for venue in area['venues']
                    for note in venue['none'].values())
    return keys


def site_origin(pages):
    match = CANONICAL.search(pages['index.html'])
    return match[1] if match else DEFAULT_ORIGIN


def script_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('<', chr(92) + 'u003c')


def read_json(path):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError(f'Duplicate JSON key in {path}')
        return data

    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)


def validate_names(path, institutions, locales):
    result = read_json(path)
    for institution_id, names in result.items():
        if institution_id not in institutions:
            raise ValueError(f'Unknown localization institution {institution_id}')
        for locale, entry in names.items():
            source = urlsplit(entry['source'])
            if locale not in locales or source.scheme != 'https' or not source.hostname:
                raise ValueError(f'Invalid language or institution source for {institution_id}/{locale}')
            terms = [entry['name'], *entry.get('aliases', [])]
            if not all(isinstance(name, str) and name.strip() == name and name for name in terms):
                raise ValueError(f'Invalid institution name or alias for {institution_id}/{locale}')
    return result


def validate_translations(actual, expected, label):
    missing, extra = expected - actual.keys(), actual.keys() - expected
    if missing or extra:
        raise ValueError(f'{label}: missing {sorted(missing)}, unexpected {sorted(extra)}')
    for key, translation in actual.items():
        if not isinstance(translation, str) or not translation.strip():
            raise ValueError(f'{label}: empty translation for {key!r}')


def load_locales(site):
    pages = public_pages(site)
    registries = field_registries(site)
    expected = source_messages(site, pages, registries)
    areas = {key for registry in registries.values() for key in registry}
    clusters = {area.get('cluster') or 'Other' for registry in registries.values() for area in registry.values()}
    rank_source = (site / 'core/rank.js').read_text(encoding='utf-8')
    regions = set(re.findall(r"\{ id: '([a-z-]+)', label:", rank_source)) - {'world'}
    locales = {}
    for path in sorted((site / 'locales').glob('*.json')):
        if path.name == 'institutions.json':
            continue
        entry = read_json(path)
        code = entry['language']
        if not LOCALE.fullmatch(code) or path.stem != code.lower() or code == 'en':
            raise ValueError(f'Invalid locale or file name: {path}')
        if entry['status'] not in {'pilot', 'published'} or not entry['name'].strip():
            raise ValueError(f'Invalid locale status or name: {path}')
        if entry.get('direction', 'ltr') not in {'ltr', 'rtl'}:
            raise ValueError(f'Invalid writing direction: {path}')
        validate_translations(entry['messages'], expected, code)
        validate_translations(entry['areas'], areas, f'{code} areas')
        validate_translations(entry['clusters'], clusters, f'{code} clusters')
        validate_translations(entry['regions'], regions, f'{code} regions')
        if entry.get('localRegion') and not re.fullmatch(r'[A-Z]{2}', entry['localRegion']):
            raise ValueError(f'Invalid suggested region: {path}')
        for key, translation in entry['messages'].items():
            if Counter(PLACEHOLDER.findall(key)) != Counter(PLACEHOLDER.findall(translation)):
                raise ValueError(f'{code}: placeholder mismatch for {key!r}')
        locales[code] = entry
    all_institutions = set().union(*institution_ids(site).values())
    names = validate_names(site / 'locales/institutions.json', all_institutions, locales)
    return pages, locales, names


def language_menu(locales, current, route, *, static=False):
    label = 'Language' if current == 'en' else locales[current]['messages']['Language']
    entries = {'en': 'English', **{code: locale['name'] for code, locale in locales.items()}}
    order = [code for code in LANGUAGE_MENU_ORDER if code in entries]
    order.extend(sorted(entries.keys() - set(LANGUAGE_MENU_ORDER)))
    links = []
    for code in order:
        name = entries[code]
        path = localized_route(route, code)
        active = ' aria-current="page"' if code == current else ''
        offer = locales[code]['messages']['View in {language}'].replace('{language}', name) if code != 'en' else ''
        direction = ' dir="rtl"' if locales.get(code, {}).get('direction') == 'rtl' else ''
        links.append(f'<a{direction} href="{path}" lang="{code}" hreflang="{code}" data-offer="{html.escape(offer)}"{active}>{html.escape(name)}</a>')
    marker = ' data-static-languages' if static else ''
    return (f'<details class="language-menu"{marker}><summary>'
            f'<span class="visually-hidden">{html.escape(label)}: </span>{html.escape(entries[current])}</summary>'
            f'<div class="language-menu-list">{"".join(links)}</div></details>')


def alternatives(published, origin, route):
    links = [('en', route), ('x-default', route)]
    links += [(code, localized_route(route, code)) for code in published]
    return '\n'.join(f'  <link rel="alternate" hreflang="{code}" href="{urljoin(origin, path)}">'
                      for code, path in links)


_edition = None


def _share(state):
    global _edition
    _edition = state


def _write_edition(code):
    """Write every page in one language. Returns the files and the addresses to list."""
    (stage, build_time, sources, published, visible, public_names, ids_by_name, area_ids,
     origin, routes, date) = _edition
    paths = []
    urls = []
    locale = visible.get(code, {})
    messages = locale.get('messages', {})
    areas = locale.get('areas', {})
    # A name shared by several institutions stays in English.
    people = {name: public_names.get(min(ids), {}).get(code, {}).get('name', name) if len(ids) == 1 else name
              for name, ids in ids_by_name.items()}
    for name, original in sources.items():
        interactive = name in RANKING_PAGES
        if code == 'en' and not visible and name != 'index.html':
            continue
        route = public_route(name)
        error_page = name == '404.html'
        translated_route = localized_route(route, code)
        head = []
        page = original
        if code != 'en':
            page = SitePage(name, original, origin, routes, people, area_ids,
                            locale=locale, code=code, date=date).render()
            if interactive:
                page = re.sub(r'(<p class="stamp" id="data-stamp")>[^<]*',
                              rf'\1 data-localized-date="{build_time}">', page, count=1)
            if code not in published or error_page:
                head.append('<meta name="robots" content="noindex">')
            if not error_page and not CANONICAL.search(page):
                head.append(f'<link rel="canonical" href="{urljoin(origin, translated_route)}">')
            if code in published and not error_page:
                urls.append(urljoin(origin, translated_route))
        if published and (code == 'en' or code in published) and not error_page:
            head.append(alternatives(published, origin, route))
        if interactive or name.endswith('coverage.html'):
            payload = dict(locale=code, page=route, messages=messages)
            if interactive:
                payload.update(areas=areas, clusters=locale.get('clusters', {}),
                               regions=locale.get('regions', {}), localRegion=locale.get('localRegion'),
                               names=public_names)
            if name.endswith('coverage.html'):
                payload['areaLabels'] = {label: areas[key] for label, key in area_ids.items() if key in areas}
            head.append(f'<script type="application/json" id="ranking-localization">{script_json(payload)}</script>')
        elif visible and not error_page:
            head.append('<script type="module" src="/core/localization.js"></script>')
        page = page.replace('</head>', '  ' + '\n  '.join(head) + '\n</head>', 1) if head else page
        if visible and not error_page:
            menu = language_menu(visible, code, route, static=not interactive)
            page, inserted = re.subn(r'(<header class="site-header">.*?)(</nav>)',
                                     lambda match: f'{match[1]}  {menu}\n      {match[2]}', page, count=1, flags=re.S)
            if not inserted:
                raise ValueError(f'No site navigation for the language menu: {name}')
        filename = name if code == 'en' else f'{code.lower()}/{name}'
        destination = stage / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(page, encoding='utf-8')
        if code != 'en':
            paths.append(filename)
    return paths, urls


def install_localizations(site, stage, build_time, preview_locales=(), *, html_files=None):
    sources, available, names = load_locales(site)
    if html_files is not None:
        expected = set(html_files)
        if expected != sources.keys():
            missing = sorted(expected - sources.keys())
            extra = sorted(sources.keys() - expected)
            raise ValueError(f'Locale page inventory differs from the public site: missing {missing}, unexpected {extra}')
    published = {code: value for code, value in available.items() if value['status'] == 'published'}
    visible = dict(published)
    for code in preview_locales:
        if code not in available:
            raise ValueError(f'Unknown preview locale {code}')
        visible[code] = available[code]
    # Verified aliases from editions in this package also work in English.
    public_names = {}
    for institution, entries in names.items():
        visible_names = {code: {key: value for key, value in entry.items() if key != 'source'}
                         for code, entry in entries.items() if code in visible}
        if visible_names:
            public_names[institution] = visible_names
    if not visible and not public_names:
        return []
    ids_by_name = institution_ids(site)
    registries = field_registries(site)
    area_ids = english_area_ids(site, registries)
    origin = site_origin(sources)
    routes = route_index(sources)
    date = datetime.fromisoformat(build_time).astimezone(ZoneInfo('America/Los_Angeles')).date().isoformat()
    paths = []
    urls = []
    state = (stage, build_time, sources, published, visible, public_names, ids_by_name, area_ids, origin, routes, date)
    with file_pool(initializer=_share, initargs=(state,)) as submit:
        for edition in [submit(_write_edition, code) for code in ('en', *visible)]:
            written, listed = edition.result()
            paths += written
            urls += listed
    if urls:
        path = stage / 'sitemap.xml'
        content = '\n'.join(f'  <url><loc>{url}</loc></url>' for url in urls)
        path.write_text(path.read_text(encoding='utf-8').replace('</urlset>', f'{content}\n</urlset>'), encoding='utf-8')
    return paths


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--messages', action='store_true', help='Print the English message keys for translators')
    options = parser.parse_args()
    if options.messages:
        keys = source_messages(SITE, public_pages(SITE), field_registries(SITE))
        print(json.dumps(sorted(keys), ensure_ascii=False, indent=2))
    else:
        _, locales, names = load_locales(SITE)
        print(f'Validated {len(locales)} locale catalog(s) and {len(names)} institution record(s).')
