"""Read university faculty directories: names, titles and profile links only.

Each school's layout is one small function that adds people to a `Page`. The
page builds the rows, rejects incomplete entries and follows pagination, so a
changed layout fails visibly instead of looking like an empty school.
"""
from functools import cached_property
import html
import json
import re
import urllib.parse

from faculty_pilot import Node, Tree, compact

NO_TITLE = 'Academic title not supplied by directory'
ADAPTERS = {}  # adapter name -> (school label, reader)


def adapter(name, label):
    def register(read):
        ADAPTERS[name] = (label, read)
        return read
    return register


def _text(node):
    """Text of a node or string child; empty when the node is absent."""
    if node is None:
        return ''
    return node.text() if isinstance(node, Node) else str(node)


def _href(node):
    return (node.attrs.get('href') or '').strip() if node else ''


def _link(node):
    return node.first('a') if node else None


def _tag(child):
    return getattr(child, 'tag', None)


def _classes(node):
    return (node.attrs.get('class') or '').split()


def _join(*parts):
    return '; '.join(part for part in parts if part)


def _strip_tags(markup):
    return compact(re.sub(r'<[^>]+>', ' ', markup))


def _following(node, *tags):
    """The next sibling with one of these tags."""
    siblings = node.parent.children
    return next((n for n in siblings[siblings.index(node) + 1:] if _tag(n) in tags), None)


def _br_chunks(node, skip_links=False):
    """Text of a node's children, split at each <br>."""
    chunks = [[]]
    for child in node.children:
        if _tag(child) == 'br':
            chunks.append([])
        elif not (skip_links and _tag(child) == 'a'):
            chunks[-1].append(_text(child))
    return [text for text in (compact(' '.join(chunk)) for chunk in chunks) if text]


class Page:
    """One fetched directory page and the people read from it."""

    def __init__(self, body, url, label, canonical_url, options=None):
        self.body, self.url, self.label = body, url, label
        self.canonical_url, self.options = canonical_url, options or {}
        self.parts = urllib.parse.urlsplit(url)
        self.path = self.parts.path.rstrip('/')
        self.rows = []

    @cached_property
    def html(self):
        return self.body.decode('utf-8', errors='replace')

    @cached_property
    def tree(self):
        return Tree(self.html).root

    @cached_property
    def json(self):
        return json.loads(self.body)

    def by_id(self, value):
        return next((n for n in self.tree.all() if n.attrs.get('id') == value), None)

    def query(self, name):
        return urllib.parse.parse_qs(self.parts.query).get(name, [''])[0]

    def absolute(self, href):
        return self.canonical_url(urllib.parse.urljoin(self.url, href))

    def on_domain(self, href, *domains):
        """href when it leads to a profile on the university's own domain."""
        target = urllib.parse.urljoin(self.url, href)
        host = urllib.parse.urlsplit(target).hostname or ''
        return href if target != self.url and any(host == d or host.endswith('.' + d) for d in domains) else ''

    def fail(self, problem):
        raise ValueError(f'{self.label} {problem}')

    def person(self, name, title, href):
        """Add someone with a profile page. An empty title is allowed; None is not."""
        if not name or title is None or not href:
            self.fail('directory entry is missing a name, title or profile; the layout may have changed')
        self.rows.append(dict(name=name, title=title, profile_url=self.absolute(href)))

    def entry(self, name, title, key, url=None, **extra):
        """Add someone the directory lists without a profile page, identified by `key`."""
        if not name or title is None:
            self.fail('directory entry is missing a name or title; the layout may have changed')
        self.rows.append(dict(name=name, title=title, **extra, profile_url=self.canonical_url(url or self.url),
                              entry_id=key, profile_kind='official_directory_entry'))

    def person_or_entry(self, name, title, href, prefix):
        if href:
            self.person(name, title, href)
        else:
            self.entry(name, title, f'{prefix}:{name}')

    def last_page(self, param='page', pattern=r'(\d+)', first=0, links=None):
        """Highest page (counted from 0) that this roster links to with a query parameter."""
        last = 0
        for link in self.tree.all('a') if links is None else links:
            target = urllib.parse.urlsplit(urllib.parse.urljoin(self.url, _href(link)))
            if (target.netloc, target.path.rstrip('/')) == (self.parts.netloc, self.path):
                for value in urllib.parse.parse_qs(target.query).get(param, []):
                    match = re.fullmatch(pattern, value)
                    last = max(last, int(match[1]) - first) if match else last
        return last

    def last_path_page(self, same_query=False):
        """Highest page (counted from 0) linked as <roster>/page/<n>/."""
        base = re.escape(re.sub(r'/page/\d+/?$', '', self.path))
        last = 0
        for link in self.tree.all('a'):
            target = urllib.parse.urlsplit(urllib.parse.urljoin(self.url, _href(link)))
            match = re.fullmatch(base + r'/page/(\d+)/?', target.path)
            if match and target.netloc == self.parts.netloc and (not same_query or target.query == self.parts.query):
                last = max(last, int(match[1]) - 1)
        return last


def parse(body, url, name, canonical_url, options=None, allow_empty=False):
    """Return (rows, last page number) for one directory page."""
    if name not in ADAPTERS:
        raise ValueError(f'Unsupported directory adapter: {name}')
    label, read = ADAPTERS[name]
    page = Page(body, url, (options or {}).get('school_label', label), canonical_url, options)
    last = read(page) or 0
    # Only USC's filtered search marks a genuinely empty result.
    if not page.rows and not (allow_empty and name == 'usc' and page.by_id('results')):
        raise ValueError(f'No directory entries for {page.label}; failed parsing is not an empty school')
    return page.rows, last


def page_url(url, page, name):
    """URL of a later page (counted from 0) for rosters without a plain ?page=N."""
    parsed = urllib.parse.urlsplit(url)
    if name in ('ucla', 'duke'):
        return urllib.parse.urlunsplit(parsed._replace(path=f"{parsed.path.rstrip('/')}/page/{page + 1}/"))
    parameters = {'harvard': ('page', f',{page}'), 'boston': ('num', str(page + 1))}
    if name not in parameters:
        raise ValueError('Unsupported path pagination adapter')
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    key, value = parameters[name]
    query[key] = [value]
    return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(query, doseq=True)))


# ---- Directory APIs ---------------------------------------------------------

@adapter('asu', 'ASU ECEE')
def _asu(page):
    for item in page.json.get('results', []):
        def raw(key):
            return (item.get(key) or {}).get('raw') or ''
        classes = raw('primary_simplified_empl_class') or []
        classes = [classes] if isinstance(classes, str) else classes
        if {'University Staff', 'Graduate Assistant/Associate'} & set(classes):
            continue
        name, identifier = compact(raw('display_name')), compact(raw('asurite_id'))
        if not name or not identifier:
            continue
        titles = [', '.join(str(t) for t in raw('primary_title') if t)] if raw('primary_title') else []
        titles += [str(t) for t in dict.fromkeys(raw('titles') or []) if t and t not in titles]
        rank = raw('faculty_rank')
        rank = compact(', '.join(map(str, rank)) if isinstance(rank, list) else str(rank))
        if rank and rank not in titles:
            titles.append(f'rank:{rank}')
        title, department = _join(*titles), compact(raw('primary_department'))
        employment = ', '.join(classes) or 'Unclassified'
        if department:
            title = f'{title} [{department}; {employment}]' if title else f'{employment} [{department}]'
        page.entry(name, title or employment, f'asu-ecee-api:{identifier}')


@adapter('tamu', 'TAMU ECE')
def _tamu(page):
    def clean(values):
        return [str(v).strip() for v in values or [] if str(v).strip()]
    for item in page.json:
        groups = [group for group in map(clean, item.get('tagSets') or []) if 'electrical' in map(str.lower, group)]
        roles = list(dict.fromkeys(r for group in groups for r in group if r.lower() != 'electrical'))
        tags = clean(item.get('tag'))
        if not roles and 'electrical' in map(str.lower, tags):
            roles = [t for t in tags if t.lower() != 'electrical']
        roles = ', '.join(r for r in roles if r.lower() != 'staff')
        name, link = compact(item.get('name') or ''), compact(item.get('link') or '')
        if roles and name and link:
            titles = _join(*(compact(str(t)) for t in item.get('titles') or []))
            page.person(name, f'{roles}: {titles}' if titles else roles,
                        urllib.parse.urljoin('https://engineering.tamu.edu/', link))


@adapter('yale', 'Yale ECE')
def _yale(page):
    groups = page.json.get('pages')
    if not isinstance(groups, dict):
        page.fail('faculty response lacks appointment groups')
    for group in groups.values():
        for person in group['facultyMembers']:
            title = compact(person.get('fullTitle') or person.get('title') or '')
            page.person(compact(person.get('name', '')), f'{title}; {group["name"]}' if title else None,
                        person.get('url', ''))


@adapter('rice', 'Rice ECE')
def _rice(page):
    if page.parts.hostname != 'web-api2.rice.edu':
        block = page.by_id('block-adjunctfacultylist')
        for name in block.all('strong') if block else ():
            if name.text():
                page.entry(name.text(), 'Adjunct Faculty', 'rice-ece-directory:' + name.text())
        return
    group = page.query('tag')
    if not group.startswith('ECE - '):
        page.fail('faculty collection requires an explicit ECE tag')
    for person in page.json.get('data', []):
        title = _strip_tags(person.get('title', ''))
        page.person(compact(f"{person.get('fname', '')} {person.get('lname', '')}"),
                    f'{title}; {group}' if title else None, person.get('profile_url', ''))


@adapter('michigan-state', 'Michigan State ECE')
def _michigan_state(page):
    department = 'Electrical and Computer Engineering'
    if not isinstance(page.json.get('people'), list):
        page.fail('directory response lacks people')
    for person in page.json['people']:
        primary = (person.get('primary') or {}).get('name', '')
        titles = [i.get('title', '') for i in person.get('others') or [] if i.get('name') == department]
        if primary == department or titles:
            page.person(person.get('name', ''),
                        _join(person.get('position') or NO_TITLE, person.get('employment', ''),
                              'Primary department: ' + primary, *('ECE appointment: ' + t for t in titles)),
                        person.get('url', ''))


@adapter('riverside', 'UC Riverside ECE')
def _riverside(page):
    groups = {'4108': 'Tenure Track Faculty', '4035': 'Cooperating Faculty',
              '4080': 'Adjunct Faculty', '65515': 'Emeriti',
              '135209': 'Lecturers', '22361': 'Research Faculty'}
    group = page.query('groupId')
    if group not in groups:
        page.fail('collection requires a registered ECE group')
    if not isinstance(page.json, list):
        page.fail('faculty response is not a profile list')
    for person in page.json:
        netid = person.get('netId')
        titles = dict.fromkeys(compact(t) for t in [person.get('title'), *(person.get('otherTitles') or [])] if t)
        if not netid or not titles:
            page.fail('entry lacks a title or identifier')
        # People without a university department can have a public group biography
        # while their own profile endpoint is unavailable; cite the group entry then.
        page.entry(compact(person.get('displayName') or person.get('name') or ''),
                   '; '.join(titles) + '; ECE ' + groups[group], 'riverside-ece-api:' + netid,
                   'https://profiles.ucr.edu/api/profile/' + netid if person.get('department') else None)


@adapter('iowa-state', 'Iowa State ECpE')
def _iowa_state(page):
    if '/wp-json/wp/v2/profile' in page.url:
        groups = {'1121': 'ECpE Faculty', '1122': 'ECpE Affiliate Faculty', '1123': 'ECpE Adjunct Faculty',
                  '1124': 'ECpE Courtesy Appointments', '1259': 'ECpE Emeritus and Retired Faculty'}
        if not isinstance(page.json, list):
            page.fail('profile API response is not a list')
        for item in page.json:
            if not item.get('id'):
                page.fail('profile lacks an id')
            titles = dict.fromkeys(compact(html.unescape(item.get(k) or '')) for k in ('isu_title', 'user_title'))
            page.entry(compact(html.unescape((item.get('title') or {}).get('rendered') or '')),
                       _join(*titles, groups.get(page.query('department'), 'ECpE Directory')),
                       f"isu-ecpe-wp:{item['id']}")
        return
    for heading in page.tree.all('h4'):
        detail = _following(heading, 'h4', 'p')
        if _tag(detail) == 'p' and 'Electrical and Computer Engineering' in detail.text():
            page.entry(heading.text(), detail.text().split('. Ph.D.')[0], 'iowa-ece-catalog:' + heading.text())


@adapter('boulder', 'Colorado ECEE')
def _boulder(page):
    if '/jsonapi/node/ucb_person' in page.url:
        job_types = {x['id']: compact((x.get('attributes') or {}).get('name') or '')
                     for x in page.json.get('included', []) if x.get('type') == 'taxonomy_term--ucb_person_job_type'}
        for item in page.json.get('data', []):
            attrs = item.get('attributes') or {}
            if not attrs.get('status'):
                continue
            related = ((item.get('relationships') or {}).get('field_ucb_person_job_type') or {}).get('data') or []
            titles = [compact(t) for t in attrs.get('field_ucb_person_title') or []]
            titles += [job_types.get(r['id'], '') for r in related]
            alias = ((attrs.get('path') or {}).get('alias') or '').strip()
            page.person(compact(attrs.get('title') or ''),
                        _join(*dict.fromkeys(titles)) or 'Academic title not supplied',
                        f'https://www.colorado.edu/ecee{alias}' if alias else page.url)
        return
    section = page.by_id('facultytextcontainer')
    for card in section.all('p', cls='keeptogether') if section else ():
        link = card.first('a')
        if _text(link) and _href(link):
            title = '; '.join(_br_chunks(card, skip_links=True)).split('; PhD')[0]
            page.person(link.text(), title or None, _href(link))
        else:
            parts = _br_chunks(card)
            if len(parts) != 2:
                page.fail('unlinked entry lacks a name or title')
            page.entry(parts[0], parts[1].split('; PhD')[0], 'boulder-ecee-catalog:' + parts[0])


@adapter('json_list', 'json')
def _json_list(page):
    """Records at options['list_key'], with configured name, title and link fields."""
    options = page.options
    try:
        data = page.json
    except ValueError as exc:
        raise ValueError(f'{page.label} directory response is not JSON') from exc
    items = data.get(options.get('list_key', 'list')) if isinstance(data, dict) else data
    if not isinstance(items, list) or not options.get('name'):
        page.fail('directory JSON lacks its record list or name field')
    for item in items:
        values = [item.get(key) for key in options.get('title', [])]
        if options.get('title_join'):
            # Keep every configured field so a record's category tags stay in the title.
            values = [part for value in values for part in (value if isinstance(value, list) else [value])]
        else:
            values = [value for value in values if value][:1]
        titles = [compact(str(value or '')) for value in values]
        title = _join(options.get('title_prefix'), *dict.fromkeys(titles))
        page.person_or_entry(compact(str(item.get(options['name']) or '')),
                             title if title or options.get('title_optional') else None,
                             item.get(options['link']) if options.get('link') else None,
                             f'{page.label}-directory')
    return max(int(options.get('pages', 1)) - 1, 0)


# ---- One layout per school --------------------------------------------------

@adapter('vt', 'VT ECE')
def _vt(page):
    seen, unlinked = set(), {}

    def add_profile(link, title):
        name, href = compact(re.sub(r',\s*bio\s*$', '', _text(link), flags=re.I)), _href(link)
        if name and href and page.absolute(href) not in seen:
            seen.add(page.absolute(href))
            page.person(name, title, href)

    def add_unlinked(name, title, group):
        row = unlinked.get(name.lower())
        if row is None:
            page.entry(name, title, f'vt-ece-{group}:{name}')
            unlinked[name.lower()] = page.rows[-1]
        elif title not in row['title']:
            row['title'] += '; ' + title

    panels = re.split(r'<h2 class="vt-accordion-title">(.*?)</h2>', page.html, flags=re.S)
    for heading, panel in zip(map(_strip_tags, panels[1::2]), panels[2::2]):
        if heading == 'Alphabetical Faculty Listing':
            for card in Tree(panel).root.all(cls='vt-list-item-row'):
                add_profile(card.first('a', cls='vt-list-item-title-link'), 'ECE Faculty Directory (rank on profile)')
            continue
        tree = Tree(panel.split('<footer')[0].split('id="vtctalink_')[0]).root
        if heading == 'Courtesy Appointments':
            for block in tree.all(cls='vt-text'):
                chunks = _br_chunks(block.first('p')) if block.first('p') else []
                if chunks:
                    roles = '; '.join(c for c in chunks[1:] if '@' not in c)
                    add_unlinked(chunks[0], 'Courtesy Appointment: ' + (roles or 'Courtesy Faculty'), 'courtesy')
        elif heading in ('Emeritus Faculty', 'Research Faculty', 'Adjunct Faculty'):
            for node in [*tree.all('p'), *tree.all('li')]:
                name = node.text()
                if name and not any(_tag(c) in ('p', 'li') for c in node.children) \
                        and 'Copyright' not in name and 'See All Locations' not in name:
                    add_unlinked(name, heading, heading.split()[0].lower())
    for link in page.tree.all('a'):
        href = _href(link)
        if '/people/profile/' in href and href.endswith('.html'):
            target = page.absolute(href)
            if urllib.parse.urlsplit(target).hostname == 'ece.vt.edu' and '/content/ece_vt_edu/' not in target:
                add_profile(link, 'ECE Faculty Directory (research-area profile; rank on profile)')


@adapter('cmu', 'CMU ECE')
def _cmu(page):
    current, _, emeritus = page.html.partition('id="emeritus"')
    roster = next((s for s in ('courtesy', 'adjunct') if s in page.url), 'faculty')
    for card in Tree(current).root.all('div'):
        names = [c for c in card.children if _tag(c) == 'h2']
        title = _text(next((c for c in card.children if _tag(c) == 'h3'), None))
        if len(names) == 1 and names[0].text() and title:
            page.person_or_entry(names[0].text(), title, _href(_link(names[0])).replace(' ', '%20'),
                                 f'cmu-ece-{roster}')
    for heading in Tree(emeritus).root.all('h2'):
        if heading.text():
            page.entry(heading.text(), 'Emeritus faculty', 'cmu-ece-emeritus:' + heading.text())


@adapter('princeton', 'Princeton ECE')
def _princeton(page):
    for block in page.tree.all(cls='block-ps-people-list'):
        heading = block.first('h2', cls='content-list-title')
        section = heading.text() if heading else 'Core'
        for item in block.all(cls='content-list-item'):
            link = _link(item.first(cls='field--name-title'))
            if not _text(link) or not _href(link):
                continue
            detail = _join(_text(item.first(cls='field--name-field-ps-people-position')),
                           _text(item.first(cls='field--name-field-ps-people-role')))
            title = f'{section}: {detail}' if detail else section
            if section in ('Core', 'Emeritus Faculty'):
                page.entry(link.text(), title, 'princeton-ece:' + _href(link))
            else:
                page.person(link.text(), title, _href(link))


@adapter('cornell', 'Cornell ECE')
def _cornell(page):
    sections = {'Core Faculty', 'Graduate Field Faculty', 'Emeriti Faculty', 'Research and Teaching Professionals'}
    parts = re.split(r'(<h2[^>]*>.*?</h2>)', page.html, flags=re.S)
    for section, markup in zip(map(_strip_tags, parts[1::2]), parts[2::2]):
        if section not in sections:
            continue
        for card in Tree(markup).root.all(cls='ce-block__people-list-titles'):
            link = card.first('a', cls='ce-block__people-list-item-link')
            detail = _join(_text(card.first('p', cls='ce-block__people-list-person-title')),
                           _text(card.first('p', cls='ce-block__people-list-person-departments')))
            if _text(link) and _href(link):
                page.person(link.text(), f'{section}: {detail}' if detail else section, _href(link))


@adapter('columbia', 'Columbia EE')
def _columbia(page):
    if '/academic-departments-programs/electrical-engineering' in page.url:
        listing = re.search(r'<div id="facultytextcontainer"[^>]*>(.*?)</div>\s*<div id="coursestextcontainer"',
                            page.html, re.S)
        if not listing:
            page.fail('Bulletin lacks its faculty section')
        parts = re.split(r'(<h2[^>]*>.*?</h2>)', listing[1], flags=re.S)
        for section, markup in zip(map(_strip_tags, parts[1::2]), parts[2::2]):
            if section in ('Chair', 'Vice Chair', 'Director of Finance and Administration'):
                continue
            for paragraph in Tree(markup).root.all('p'):
                for person in _br_chunks(paragraph):
                    # e.g. "Alexander Gaeta, Applied Physics and Materials Science"
                    name = compact(person.split(',')[0])
                    if name:
                        page.entry(name, f'{section} ({person})' if ',' in person else section,
                                   'columbia-ee-bulletin:' + name)
        return
    group = 'emeriti' if 'emeriti' in page.url else 'seas'
    for paragraph in page.tree.all('p'):
        text = paragraph.text()
        if 'electrical engineering' not in text.lower():
            continue
        # <strong>Name</strong><br/>Title, or for some emeriti just "Name Title".
        name, title = _text(paragraph.first('strong')), text
        if paragraph.first('strong'):
            title = compact(text[len(name):].strip(' ,;-')) or text
        else:
            match = re.match(r'^(.+?)\s+(?:[A-Z].*?(?:Professor\s+Emerit\w+|Lecturer|Scientist).*)$', text)
            name = compact(match[1].rstrip(',')) if match else ''
        if name and len(name.split()) <= 6:
            page.entry(name, title, f'columbia-ee-{group}:{name}')


@adapter('umn', 'UMN ECE')
def _umn(page):
    if 'affiliate-faculty' in page.url:
        for card in page.tree.all(cls='widget-content'):
            name, detail = _text(card.first('h2')), card.first('p')
            if name and detail:
                facts = [c.text() for c in card.children if _tag(c) == 'div'] + _br_chunks(detail, skip_links=True)
                page.entry(name, 'Affiliate Faculty: ' + (_join(*facts) or 'Affiliate'), 'umn-ece-affiliate:' + name)
        return
    for card in page.tree.all(cls='views-row'):
        link, title = _link(card.first(cls='people-title')), _text(card.first(cls='people-jobroles'))
        if _text(link) and _href(link) and title:
            page.person(link.text(), title, _href(link))


@adapter('psu', 'PSU EECS')
def _psu(page):
    for card in page.tree.all(cls='results-individual-revised'):
        link = _link(card.first('p', cls='name'))
        if _text(link) and _href(link):
            page.person(link.text(), _text(card.first('p', cls='title')) or 'PSU EECS Directory Entry', _href(link))


@adapter('wisconsin', 'Wisconsin ECE')
def _wisconsin(page):
    def add(link, detail, category):
        page.person(_text(link), _join(_text(detail), category), _href(link))

    seen = set()
    if page.parts.hostname == 'directory.engr.wisc.edu':
        expected = {'Teaching Professors and Teaching Faculty', 'Active Emeriti Faculty',
                    'Faculty Affiliates from Outside the College of Engineering',
                    'Additional Professors Emeriti', 'Adjunct Professors'}
        category = ''
        for node in page.tree.all():
            if node.tag == 'h3' and 'listing' in _classes(node):
                category = node.text()
            if category in expected and 'profileDisplay' in _classes(node):
                add(_link(node.first('h3', cls='display')), node.first('p', cls='title'), category)
                seen.add(category)
    else:
        expected = {'tenure-track and tenured faculty': ('acf-person-card', 'title'),
                    'faculty affiliates from within the college of engineering': ('acf-person-list', 'titles')}
        for section in page.tree.all(cls='wp-block-acf-person-listing-with-facets'):
            category = _text(section.first('h2'))
            card_class, title_class = expected.get(category.casefold(), (None, None))
            for card in section.all(cls=card_class) if card_class else ():
                add(_link(card.first(cls='name')), card.first(cls=title_class), category)
                seen.add(category.casefold())
    if seen != set(expected):
        page.fail('directory has missing faculty categories')


@adapter('washington', 'Washington ECE')
def _washington(page):
    group = {'faculty': 'Faculty', 'affiliate': 'Affiliate Faculty', 'adjunct': 'Adjunct Faculty',
             'emeritus': 'Emeritus Faculty'}[page.path.strip('/')]
    for card in page.tree.all(cls='stafftemplate--entry'):
        name = card.first(cls='stafftemplate--name')
        page.person_or_entry(_text(name), _join(_text(card.first(cls='stafftemplate--title')), group),
                             page.on_domain(_href(_link(name)), 'uw.edu', 'washington.edu'), 'uw-ece-directory')


@adapter('ucsb', 'UC Santa Barbara ECE')
def _ucsb(page):
    if page.path == '/people':
        for cell in page.tree.all('td'):
            if cell.attrs.get('headers') != 'view-title-table-column':
                continue
            link = cell.first('a')
            if not _href(link):
                page.fail('directory entry lacks a profile')
            if urllib.parse.urlsplit(urllib.parse.urljoin(page.url, _href(link))).path.startswith('/people/faculty/'):
                page.person(link.text(), '; '.join(_br_chunks(cell, skip_links=True)) or NO_TITLE, _href(link))
        return
    for card in page.tree.all(cls='group-second'):
        link = _link(card.first('h3'))
        title = next((compact(c) for c in card.children if isinstance(c, str)
                      and re.search(r'professor|faculty|lecturer|emerit|adjunct', c, re.I)), NO_TITLE)
        page.person(_text(link), title, _href(link))


@adapter('ohio-state', 'Ohio State ECE')
def _ohio_state(page):
    for card in page.tree.all('article', cls='directory-item'):
        path = card.attrs.get('about', '')
        facts = [n.text() for cls in ('appointment-name', 'directory-category') for n in card.all(cls=cls)]
        page.person(_text(card.first(cls='directory-grid-name')), _join(*facts),
                    path if path.startswith('/people/') else '')
    pager = page.tree.first('nav', cls='pager')
    return page.last_page(links=pager.all('a') if pager else ())


@adapter('ut-dallas', 'UT Dallas ECE')
def _ut_dallas(page):
    directory = page.tree.first(cls='faculty-no-arrows')
    group = page.path.split('/')[-1].replace('-', ' ')
    for card in directory.all('ul', cls='wp-block-list') if directory else ():
        items = list(card.all('li'))
        if len(items) < 2 or not items[1].text():
            page.fail('directory entry lacks a name or title')
        name, href = items[0].text(), _href(items[0].first('a'))
        # The tenure roster has linked Dutta's card to Fahimi's profile.
        if name == 'Dutta, Sourav' and page.absolute(href) == 'https://ece.utdallas.edu/fahimi-babk':
            href = 'https://ece.utdallas.edu/people/tenure-system-faculty/dutta-sourav/'
        page.person_or_entry(name, f'{items[1].text()}; {group}', page.on_domain(href, 'utdallas.edu'),
                             'utd-ece-directory')


@adapter('uc-irvine', 'UC Irvine EECS')
def _uc_irvine(page):
    group = page.path.rsplit('/', 1)[-1].removesuffix('.php')
    if group == 'faculty':
        people = [[next((n for n in card.all(tag) if n.text()), None) for tag in ('h4', 'p')]
                  for card in page.tree.all(cls='showcase-grid') if card.text()]
    else:
        content = next((n for n in page.tree.all(cls='col-lg-8') if n.first('h5')), None)
        people = []
        for heading in content.all('h5') if content else ():
            detail = _following(heading, 'h5', 'p')
            people.append((heading, detail if _tag(detail) == 'p' else heading.first('p')))
    for heading, detail in people:
        link = _link(heading)
        title = next(iter(_br_chunks(detail)), '') if detail else ''
        page.person_or_entry(_text(link or heading), f'{title}; official EECS {group} listing' if title else None,
                             page.on_domain(_href(link), 'uci.edu'), 'uci-eecs-directory')


@adapter('northeastern', 'Northeastern ECE')
def _northeastern(page):
    if page.path.endswith('/part-time-faculty'):
        content, group = page.tree.first(cls='main__content'), ''
        for node in content.children if content else ():
            if _tag(node) == 'h2':
                group = node.text()
            if _tag(node) == 'ul' and group in ('Affiliated Research Faculty', 'Part-Time Faculty'):
                for item in node.all('li'):
                    page.entry(item.text(), group, 'neu-ece-directory:' + item.text())
        return
    for link in page.tree.all('a', cls='contact__name'):
        card = link.parent.parent
        page.person(link.text(), _join(_text(card.first('div', cls='caption')).rstrip(','),
                                       *(n.text() for n in card.all(cls='contact__title'))) or NO_TITLE, _href(link))
    if any('page-numbers' in _classes(a) and '/page/' in _href(a) for a in page.tree.all('a')):
        page.fail('view-all request returned a paginated roster')


@adapter('florida', 'Florida ECE')
def _florida(page):
    groups = {'faculty', 'affiliate-faculty', 'emeritus-faculty', 'research-faculty'}
    for card in page.tree.all(cls='vcard'):
        categories = sorted(groups.intersection(_classes(card)))
        if categories:
            title = card.first(cls='title')
            link = next((a for a in card.all('a') if a.text() == 'View Profile'), None)
            page.person(_text(card.first(cls='fn')),
                        '; '.join([title.text(), *(c.replace('-', ' ') for c in categories)]) if title else None,
                        _href(link))


@adapter('caltech', 'Caltech EE')
def _caltech(page):
    for section in page.tree.all(cls='person-list'):
        group = _text(section.first(cls='person-list__title'))
        if group not in ('Faculty', 'Emeritus'):
            continue
        for card in section.all(cls='person-teaser'):
            title = card.first(cls='person-teaser__job-title')
            page.person(_text(card.first(cls='person-teaser__title')), f'{title.text()}; {group}' if title else None,
                        _href(card.first('a', cls='person-teaser__link')))


@adapter('nyu', 'NYU ECE')
def _nyu(page):
    for card in page.tree.all(cls='node--type-profile'):
        link, title = _link(card.first('h3')), card.first(cls='field--name-field-title')
        page.person(_text(link), title.text() if title else NO_TITLE, _href(link))
    rows = {}
    for row in page.rows:
        if rows.setdefault(row['profile_url'], row) != row:
            page.fail('roster repeats a profile with conflicting facts')
    page.rows = list(rows.values())


@adapter('penn', 'Penn ESE')
def _penn(page):
    for card in page.tree.all(cls='SingleStaffList'):
        link, title = _link(card.first(cls='StaffListName')), card.first(cls='StaffListTitles')
        categories = ', '.join(c.removeprefix('ft-') for c in _classes(card) if c.startswith('ft-'))
        facts = _join(_text(title), _text(card.first(cls='StaffListSpecialTitle')), 'Directory categories: ' + categories)
        page.person(_text(link), facts if title else None, _href(link))


@adapter('ucf', 'UCF ECE')
def _ucf(page):
    for card in page.tree.all(cls='eael-filterable-gallery-item-wrap'):
        link, detail = _link(card.first(cls='fg-layout-3-item-content')), card.first(cls='fg-item-content')
        if not detail:
            page.fail('directory entry lacks a title')
        title = next(iter(_br_chunks(detail.first('p') or detail, skip_links=True)), '')
        group = ('Affiliated Faculty' if 'affiliated-faculty' in page.path
                 else card.attrs.get('data-search-categories') or 'Faculty directory')
        href = _href(link) if page.absolute(_href(link)) != page.absolute('') else ''
        page.person_or_entry(_text(link), f'{title}; {group}', href, 'ucf-ece-directory')


@adapter('northwestern', 'Northwestern ECE')
def _northwestern(page):
    for card in page.tree.all(cls='faculty'):
        link, detail = _link(card.first('h3')), card.first(cls='faculty-info')
        titles = [p.text() for p in detail.all('p') if not p.first('a', cls='mail_link')] if detail else []
        page.person(_text(link), (_join(*titles) or NO_TITLE) if detail else None, _href(link))


@adapter('harvard', 'Harvard EE')
def _harvard(page):
    if page.path == '/electrical-engineering/faculty-research':
        heading = next((n for n in page.tree.all('h2') if n.text() == 'Electrical & Computer Engineering Faculty'), None)
        section = heading.parent.parent if heading and heading.parent else None
        profiles = {}
        if section and 'view-content' in _classes(section):
            profiles = {page.absolute(_href(a)): a.text() for a in section.all('a')
                        if _href(a).startswith('/person/') and a.text()}
        for profile, name in profiles.items():
            page.person(name, 'Listed under Electrical & Computer Engineering Faculty', profile)
        return 0
    for card in page.tree.all(cls='person__detailed'):
        heading, title = card.first(cls='person__detailed-name'), card.first(cls='person-directory__primary-title')
        title, link = title.text() if title else NO_TITLE, _link(heading)
        if _href(link):
            page.person(link.text(), title, _href(link))
        else:
            page.entry(_text(heading), title, 'harvard-ee-directory:' + _text(heading), page.url.split('?')[0])
    return page.last_page(pattern=r',(\d+)')


@adapter('notre-dame', 'Notre Dame EE')
def _notre_dame(page):
    for card in page.tree.all(cls='results-list__item--faculty'):
        link, content = card.first('a', cls='card-link'), card.first(cls='card-body')
        title = next((p for p in content.all('p') if 'card-title' not in _classes(p)), None) if content else None
        page.person(_text(link), _text(title) or None, _href(link))


@adapter('utah', 'Utah ECE')
def _utah(page):
    for card in page.tree.all(cls='person-container'):
        detail, titles = card.first('h3', cls='t-entry-meta'), []
        for part in detail.children if detail else ():
            if _tag(part) == 'hr':
                break
            titles.append(compact(_text(part)))
        name = _text(card.first('h2', cls='t-entry-title'))
        page.entry(name, _join(*titles) or None, 'utah-ece-directory:' + name)


@adapter('buffalo', 'Buffalo ECE')
def _buffalo(page):
    for card in page.tree.all(cls='profileinfo-teaser'):
        name = card.first(cls='profileinfo-teaser-name')
        title = _join(*(n.text() for n in card.all(cls='profileinfo-teaser-dept'))) or None
        link = _link(name)
        if _text(link) and _href(link):
            page.person(link.text(), title, _href(link))
        else:
            label = _text(name.first('b')).rstrip(' ,') if name else ''
            page.entry(label, title, 'buffalo-ece-directory:' + label)


@adapter('boston', 'Boston University ECE')
def _boston(page):
    control = next((n for n in page.tree.all('select') if n.attrs.get('name') == 'filter_by_department'), None)
    selected = [o.attrs.get('value') for o in control.all('option') if 'selected' in o.attrs] if control else []
    if selected != ['electrical-computer-engineering']:
        page.fail('directory did not apply the ECE department filter')
    for card in page.tree.all('li', cls='bu-filtering-result-item'):
        link = _link(card.first('h4', cls='bu-filtering-result-item-title'))
        title = card.first('div', cls='bu-filtering-result-item-title')
        page.person(_text(link), title.text() if title else None, _href(link))
    return page.last_page('num', first=1, links=page.tree.all('a', cls='page-numbers'))


@adapter('rutgers', 'Rutgers ECE')
def _rutgers(page):
    for card in page.tree.all('div', cls='c--person-card'):
        title = card.first('p', cls='title')
        link = next((a for a in card.all('a') if a.text().casefold() == 'view full profile'), None)
        page.person(_text(card.first('h3')), title.text() if title else None, _href(link))
    if page.rows:
        return
    # Graduate and emeritus listings are coverage cross-checks. Keep their name and
    # appointment, never contact details or research interests.
    for block in page.tree.all('div', cls='c--rich-text'):
        for paragraph in block.all('p'):
            name = paragraph.first('strong')
            if not name:
                continue
            chunks = _br_chunks(paragraph)
            if len(chunks) < 2 or chunks[0] != name.text():
                page.fail('coverage entry lacks a department or title')
            title = next((c for c in chunks[1:3] if '@' not in c), None)
            if not title:
                page.fail('coverage entry lacks an appointment field')
            statuses = [c for c in chunks[2:] if re.match(r'^(Retired|Deceased)\b', c)]
            page.entry(name.text(), '; '.join([title, *statuses]), 'rutgers-ece-coverage:' + name.text())


@adapter('davis', 'UC Davis ECE')
def _davis(page):
    allowed = {'Faculty', 'Adjunct and Visiting Faculty', 'Graduate Program Faculty',
               'Professional Researcher', 'Emeriti Faculty'}
    for block in page.tree.all('div', cls='view-content'):
        group = None
        for node in block.children:
            if _tag(node) == 'h3':
                group = node.text()
            elif _tag(node) == 'article' and group in allowed:
                link, position = _link(node.first('h3', cls='vm-teaser__title')), node.first('ul', cls='vm-teaser__position')
                page.person(_text(link), f'{position.text()}; Directory category: {group}' if position else None,
                            _href(link))
    page.rows = _merge(page.rows, '; ', keep_repeats=True)


@adapter('virginia', 'Virginia ECE')
def _virginia(page):
    for card in page.tree.all('div', cls='people_list_item_header'):
        link = card.first('a', cls='contact_block_name_link')
        name = (link.first('span', cls='contact_block_name_link_label') if link
                else card.first('h2', cls='people_list_item_name'))
        titles = [n.text() for n in card.all('span', cls='people_list_item_title')]
        page.person_or_entry(_text(name), '; '.join(titles) if titles else None, _href(link), 'virginia-ece-directory')


@adapter('michigan', 'Michigan ECE')
def _michigan(page):
    for card in page.tree.all(cls='eecs_person_wrapper'):
        name, image = _text(card.first(cls='eecs_person_name')), card.first('img')
        titles = [n.text() for n in card.all(cls='person_title_section')]
        ece = [t for t in titles if re.search(r'electrical\s*(?:and\s*)?computer\s*engineering', t, re.I)]
        # A local key from the university's portrait and name, not an invented profile URL.
        key = f"umich-ece-directory:{(image.attrs.get('src') if image else '') or ''}#name={name}"
        page.entry(name, '; '.join(ece or titles) if titles else None, key, all_appointment_titles=titles)


@adapter('mit', 'MIT EECS')
def _mit(page):
    for card in page.tree.all(cls='people-entry'):
        title = next((n for n in card.children if _tag(n) in ('p', 'div') and 'people-research' not in _classes(n)), None)
        page.person(_text(card.first('h5')), _text(title) or None, _href(card.first('a')))
    return page.last_page()


@adapter('purdue', 'Purdue ECE')
def _purdue(page):
    group = page.query('show_group')
    fallback = (group.replace('-', ' ') + ' (academic rank not supplied by directory)'
                if group in ('visiting-faculty', 'retired-faculty') else None)
    for card in page.tree.all(cls='list-name'):
        link = card.first('a')
        page.person(_text(link), _text(card.first(cls='short-title')) or fallback, _href(link))
    return page.last_page()


@adapter('duke', 'Duke ECE')
def _duke(page):
    for card in page.tree.all(cls='faculty-overview__info'):
        link = _link(card.first('h3'))
        page.person(_text(card.first('h3')), _text(card.first('p')) or None, _href(link))
    return page.last_path_page(same_query=True)


@adapter('ncstate', 'NC State ECE')
def _ncstate(page):
    for card in page.tree.all(cls='profile-tile' if page.path == '/supporting-faculty' else 'staff-list'):
        name = card.first(cls='faculty-list-name')
        if name:
            link, title = name.parent, _text(card.first(cls='faculty-list-title'))
        else:
            link = name = _link(card.first('h2'))
            title = next((compact(c) for c in card.children if isinstance(c, str) and c.strip()), '')
        page.person(_text(name), title or None, _href(link))
    return page.last_page()


@adapter('maryland', 'Maryland ECE')
def _maryland(page):
    for card in page.tree.all(cls='faculty_row'):
        details = card.first(cls='field-directory-name-title-wrapper')
        titles = details.first(cls='title-wrapper') if details else None
        title = _join(*(n.text() for n in titles.all('h3'))) if titles else ''
        page.person(_text(_link(details)), title or NO_TITLE, _href(_link(details)))
    return page.last_page()


@adapter('ucsd', 'UC San Diego ECE')
def _ucsd(page):
    for card in page.tree.all(cls='faculty-member'):
        name, paragraph, parts = card.first('h2') or card.first('h3'), card.first('p'), []
        for child in paragraph.children if paragraph else ():
            if _tag(child) == 'a':
                break  # contact and lab links follow the appointment
            if isinstance(child, str):
                parts.append(child)
        title = compact(' '.join(parts)) or None
        if name and not _link(name):
            page.entry(name.text(), title, 'ucsd-ece-directory:' + name.text())
        else:
            page.person(_text(name), title, _href(_link(name)))
    return page.last_page()


@adapter('ucla', 'UCLA ECE')
def _ucla(page):
    for card in page.tree.all(cls='et_pb_post'):
        name = card.first('h2', cls='entry-title')
        groups = sorted(c.removeprefix('seas_department-') for c in _classes(card) if c.startswith('seas_department-'))
        # The archive supplies categories, not rank. Profiles must resolve rank.
        page.person(_text(name), 'Official faculty directory categories: ' + ', '.join(groups), _href(_link(name)))
    return page.last_path_page()


@adapter('berkeley', 'UC Berkeley EECS')
def _berkeley(page):
    for card in page.tree.all(cls='cc-image-list__item__content'):
        name = card.first('h3')
        page.person(_text(name), _text(card.first('strong')) or None, _href(_link(name)))
    return page.last_page()


@adapter('gatech', 'Georgia Tech ECE')
def _gatech(page):
    for card in page.tree.all(cls='directory-person'):
        page.person(_text(card.first(cls='field--name-field-person-name')),
                    _text(card.first(cls='field--name-field-person-official-job-title')) or None,
                    _href(card.first(cls='directory-person-wrapper-link')))
    return page.last_page()


@adapter('illinois', 'Illinois ECE')
def _illinois(page):
    for card in page.tree.all(cls='person'):
        name = card.first(cls='name')
        page.person(_text(name), _text(card.first(cls='title')) or None, _href(_link(name)))
    return page.last_page()


@adapter('stanford', 'Stanford EE')
def _stanford(page):
    for card in page.tree.all(cls='orglist__row'):
        link = _link(card.first(cls='orglist__display-name'))
        page.person(_text(link), _text(card.first(cls='orglist__person-title')) or None, _href(link))
    return page.last_page()


@adapter('texas', 'UT Austin ECE')
def _texas(page):
    for card in page.tree.all(cls='facentry'):
        name = card.first('h4')
        page.person(_text(name), _text(card.first(cls='facpos')) or None, _href(_link(name)))
    return page.last_page()


@adapter('usc', 'USC ECE')
def _usc(page):
    for card in page.tree.all(cls='faculty-member'):
        name, title = card.first(cls='resultName'), card.first(cls='faculty-text')
        text = compact(' '.join(_text(c) for c in title.children if c is not name)) if title else None
        page.person(_text(name), text, _href(card.parent if _tag(card.parent) == 'a' else None))
    return page.last_page()


# ---- Configured card and table layouts --------------------------------------

def _matches(node, specs):
    """Whole-class match; a spec starting with '^' matches a class prefix (for hashed build classes)."""
    return any(any(c.startswith(s[1:]) for c in _classes(node)) if s.startswith('^') else s in _classes(node)
               for s in _listed(specs))


def _listed(value):
    return [value] if isinstance(value, (str, dict)) else list(value or [])


def _profile_link(card, name, exclude=()):
    for scope in (name, card):
        for link in scope.all('a'):
            href = _href(link)
            if href and not href.startswith(('#', 'mailto:', 'tel:')) and 'email-protection' not in href \
                    and not any(pattern in href for pattern in exclude):
                return href
    return ''


def _decode_js_html(body):
    """Concatenate the string literals of `page_html += "..."` statements (a script that document.write()s the page)."""
    parts = re.findall(r'page_html\s*\+=\s*"((?:[^"\\]|\\.)*)"\s*;', body.decode('utf-8', errors='replace'))
    if not parts:
        raise ValueError('No page_html string statements found in script')
    simple = {'n': '\n', 't': '\t', 'r': '\r', 'b': '\b', 'f': '\f', 'v': '\v', '0': '\0'}

    def unescape(match):
        token = match.group(1)
        return chr(int(token[1:], 16)) if token[0] in 'ux' and len(token) > 1 else simple.get(token, token)

    return ''.join(re.sub(r'\\(u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)', unescape, part) for part in parts).encode('utf-8')


def _merge(rows, separator, keep_repeats=False):
    """One row per person; a person listed under several headings keeps every title."""
    merged = {}
    for row in rows:
        kept = merged.setdefault(row.get('entry_id') or row['profile_url'], row)
        if kept is not row and (keep_repeats or row['title'] not in kept['title'].split(separator)):
            kept['title'] += separator + row['title']
    return list(merged.values())


def _under_heading(page, spec, heading_tag, tags, first_only=False):
    """Nodes with these tags below a heading that contains spec['contains']."""
    active = False
    for node in page.tree.all():
        if node.tag == spec.get('tag', heading_tag):
            active = spec['contains'].lower() in node.text().lower()
        elif active and node.tag in tags:
            yield node
            active = not first_only


def _strong_lines(page, spec):
    """Plain <div><strong>Name</strong>, Rank, degree...</div> lines below a heading."""
    for node in _under_heading(page, spec, 'h2', ('div', 'p')):
        if any(_tag(c) in ('div', 'p') for c in node.children):
            continue
        people, current = [], None
        for child in node.children:
            if _tag(child) == 'strong':
                current = []
                people.append((compact(child.text().strip(' ,\xa0')), current))
            elif _tag(child) == 'br':
                current = None
            elif current is not None:
                current.append(_text(child))
        for name, detail in people:
            if name:
                rank = compact(' '.join(detail)).strip(' ,').split(',')[0].strip()
                page.entry(name, _join(spec.get('title_prefix', spec['contains']), rank), f'{page.label}-directory:{name}')


def _list_items(page, spec):
    """'Last, First, Rank' items of the first <ul> below a heading."""
    for listing in _under_heading(page, spec, 'h3', ('ul',), first_only=True):
        for text, href in ((item.text(), _href(item.first('a'))) for item in listing.all('li')):
            name, _, rank = text.rpartition(', ')
            name, rank = (name, rank) if name else (text, '')
            if text:
                page.person_or_entry(name, _join(spec.get('title_prefix', spec['contains']), rank),
                                     href if href.startswith('http') else '', f'{page.label}-directory')


def _column_lists(page):
    """A table whose header row names the categories and whose cells hold <li> names."""
    for table in page.tree.all('table'):
        headers = [th.text() for th in table.all('th')]
        for row in table.all('tr') if headers else ():
            for index, cell in enumerate(c for c in row.children if _tag(c) == 'td'):
                for item in cell.all('li'):
                    parts = []
                    for child in item.children:
                        if _tag(child) in ('br', 'a'):
                            break
                        parts.append(_text(child))
                    name = compact(' '.join(parts))
                    if name:
                        category = headers[index] if index < len(headers) else ''
                        page.entry(name, _join(category, item.text()[len(name):].strip()),
                                   f'{page.label}-directory:{name}')


@adapter('cards', 'cards')
def _cards(page):
    """Config-driven card or table layout. Options:

    card            class, '^prefix' class, or list; or card_tag='tr' for table rows
    name            class; or name_tag, or name_cell for tables
    title           class; or title_tag, or title_cell for tables; title_optional allows none
    title_attrs     card attributes put before the title, e.g. data-degree
    title_prefix    constant put before the title, e.g. 'Affiliated Faculty'
    title_sep       text between title parts (default '; ')
    heading         tag whose latest text is put before each title, e.g. 'Emeritus' sections
    only_under_heading  keep only cards below a heading containing this text
    where           {class, contains} or a list: keep cards where a descendant matches
    scope           class of the container to read, e.g. to skip a footer
    link_exclude    text in links that are not profiles
    name_split_br   the name element holds 'Name,<br>Title'
    decode_js       the page is a script of `page_html += "..."` statements
    pages           number of ?page=N result pages
    column_lists, li_after_heading, strong_lines_after_heading
                    layouts without cards; see the functions above
    """
    options = page.options
    if options.get('decode_js'):
        page.body = _decode_js_html(page.body)
    roots = [n for n in page.tree.all() if _matches(n, options['scope'])] if options.get('scope') else [page.tree]
    if not roots:
        page.fail('directory scope container not found')
    if options.get('strong_lines_after_heading'):
        return _strong_lines(page, options['strong_lines_after_heading'])
    if options.get('li_after_heading'):
        return _list_items(page, options['li_after_heading'])
    if options.get('column_lists'):
        return _column_lists(page)

    table, title_cell = options.get('card_tag') == 'tr', options.get('title_cell')
    if not (options.get('card') or table) or not (
            options.get('name') or options.get('name_tag') or options.get('name_cell') is not None):
        raise ValueError('cards adapter requires a card selector and a name selector')
    if not (options.get('title') or options.get('title_tag') or title_cell is not None
            or options.get('title_optional') or options.get('heading')):
        raise ValueError('cards adapter requires a title selector, heading or title_optional')
    heading = ''
    for card in (n for root in roots for n in root.all()):
        if options.get('heading') and card.tag == options['heading']:
            heading = card.text()
            continue
        if options.get('only_under_heading', '').lower() not in heading.lower():
            continue
        if table:
            cells = [c for c in card.children if _tag(c) in ('td', 'th')] if card.tag == 'tr' else []
            if all(c.tag == 'th' for c in cells):
                continue
            name = cells[options['name_cell']] if len(cells) > options['name_cell'] else None
            titles = [cells[title_cell].text()] if title_cell is not None and len(cells) > title_cell else []
        else:
            where = _listed(options.get('where'))
            if not _matches(card, options['card']) or (where and not any(
                    _matches(n, c['class']) and c['contains'].lower() in n.text().lower()
                    for c in where for n in card.all())):
                continue
            if options.get('name'):
                name = next((n for n in card.all() if _matches(n, options['name'])), None)
            else:
                name = next((n for n in map(card.first, _listed(options['name_tag'])) if _text(n)), None)
            titles = [n.text() for n in card.all() if (_matches(n, options['title']) if options.get('title')
                                                       else n.tag == options.get('title_tag'))]
        titles = [options.get('title_prefix'), heading, *(card.attrs.get(a) for a in options.get('title_attrs') or []),
                  *titles]
        titles = [t for t in titles if t]
        if not _text(name) or not (titles or options.get('title_optional') or options.get('name_split_br')):
            page.fail('directory entry lacks a name or title')
        name_text = name.text()
        if options.get('name_split_br'):
            breaks = [i for i, c in enumerate(name.children) if _tag(c) == 'br']
            if breaks:
                before, after = name.children[:breaks[0]], name.children[breaks[0]:]
                name_text = compact(' '.join(map(_text, before))).rstrip(' ,')
                titles += [t for t in [compact(' '.join(map(_text, after)))] if t]
        page.person_or_entry(name_text, options.get('title_sep', '; ').join(titles),
                             _profile_link(card, name, options.get('link_exclude') or ()), f'{page.label}-directory')
    page.rows = _merge(page.rows, ' | ')
    return max(0, int(options.get('pages', 1)) - 1)
