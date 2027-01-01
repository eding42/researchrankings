"""Divide the packaged site into one static site per field, each at its own address.

The source tree and the localizer keep every field under one root: Biology at
/biology/, Earth & Space at /earth-space/, and each language at /<code>/. This
step moves each sister field to the root of its own site, rewrites the links
between them, and leaves permanent redirects at the old addresses.
"""
import html
import json
import re
import shutil
from urllib.parse import urljoin, urlsplit, urlunsplit

from aggregation_runtime import file_pool

PAGE_BATCHES = 64

ORIGINS = {
    'ece': 'https://ecerankings.eding.dev/',
    'biology': 'https://biologyrankings.eding.dev/',
    'earth-space': 'https://earthspacerankings.eding.dev/',
}
NAMES = {'ece': 'ResearchRankings', 'biology': 'BiologyRankings', 'earth-space': 'EarthSpaceRankings'}
SISTERS = ('biology', 'earth-space')
LINK = re.compile(r'(?<![\w-])(href|src)="([^"]*)"')
PAGE_URL = re.compile(r'(<meta property="og:url" content=")([^"]*)(")')
PAYLOAD = re.compile(r'(<script type="application/json" id="ranking-localization">)(.*?)(</script>)', re.S)
SITEMAP_URL = re.compile(r'<loc>([^<]*)</loc>')
# A page left open across the move still reads its data through the redirect,
# which browsers only allow when the new address permits it.
SISTER_HEADERS = '\n/data/*\n  Access-Control-Allow-Origin: *\n'


def address(path, codes):
    """The field that publishes a path of the combined site, and its path there."""
    parts = path.lstrip('/').split('/')
    at = 1 if parts[0] in codes else 0
    if len(parts) > at and parts[at] in SISTERS:
        return parts[at], '/' + '/'.join(parts[:at] + (parts[at + 1:] or ['']))
    return 'ece', path


def rewrite_url(value, page, field, codes):
    """A combined-site link as it should read on `field`'s own site."""
    if not value or value.startswith(('#', '?')):
        return value
    home = urlsplit(ORIGINS['ece'])
    target = urlsplit(urljoin(urljoin(ORIGINS['ece'], page), value))
    if (target.scheme, target.netloc) != (home.scheme, home.netloc):
        return value
    absolute = bool(urlsplit(value).netloc)
    owner, path = address(target.path, codes)
    if owner == 'ece' and field != 'ece' and path.startswith('/core/'):
        owner = field  # every site carries its own copy of the shared code
    if owner == field == 'ece':
        return value
    if owner == field and not absolute:
        return urlunsplit(('', '', path, target.query, target.fragment))
    origin = urlsplit(ORIGINS[owner])
    return urlunsplit((origin.scheme, origin.netloc, path, target.query, target.fragment))


def rewrite_page(source, page, field, codes):
    def url(raw):
        value = html.unescape(raw)
        changed = rewrite_url(value, page, field, codes)
        return raw if changed == value else html.escape(changed)

    def payload(match):
        data = json.loads(match[2])
        data['page'] = address(data['page'], codes)[1]
        text = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
        return match[1] + text + match[3]

    source = LINK.sub(lambda match: f'{match[1]}="{url(match[2])}"', source)
    source = PAGE_URL.sub(lambda match: match[1] + url(match[2]) + match[3], source)
    return PAYLOAD.sub(payload, source)


def rewrite_pages(pages, codes):
    for source, destination, page, field in pages:
        destination.write_text(rewrite_page(source.read_text(encoding='utf-8'), page, field, codes), encoding='utf-8')


def redirects(codes):
    """Cloudflare Pages rules for the old addresses; exact paths go before wildcards."""
    exact, wildcard = [], []
    for field in SISTERS:
        for prefix in ('', *(f'{code}/' for code in codes)):
            exact.append(f'/{prefix}{field} {ORIGINS[field]}{prefix} 301')
            wildcard.append(f'/{prefix}{field}/* {ORIGINS[field]}{prefix}:splat 301')
    return '\n'.join(exact + wildcard) + '\n'


def split_sites(stage, output, codes):
    """Write output/<field>/ for every field from a combined, localized stage, moving its files."""
    codes = sorted(code.lower() for code in codes)
    for field in ORIGINS:
        (output / field).mkdir(parents=True)
    urls = {field: [] for field in ORIGINS}
    for url in SITEMAP_URL.findall((stage / 'sitemap.xml').read_text(encoding='utf-8')):
        owner, path = address(urlsplit(url).path, codes)
        urls[owner].append(urljoin(ORIGINS[owner], path))

    pages = []
    for source in sorted(path for path in stage.rglob('*') if path.is_file()):
        relative = source.relative_to(stage).as_posix()
        field, path = address('/' + relative, codes)
        shared = relative.startswith('core/') or relative == '_headers'
        for site in (ORIGINS if shared else [field]):
            destination = output / site / path.lstrip('/')
            destination.parent.mkdir(parents=True, exist_ok=True)
            if source.suffix == '.html':
                pages.append((source, destination, '/' + relative, site))
            elif shared:
                shutil.copyfile(source, destination)
            else:
                source.rename(destination)
    # Neighbouring pages are alike, so dealing them out in turn evens the batches.
    batches = [batch for batch in (pages[number::PAGE_BATCHES] for number in range(PAGE_BATCHES)) if batch]
    with file_pool() as submit:
        for batch in [submit(rewrite_pages, batch, codes) for batch in batches]:
            batch.result()

    for field in SISTERS:
        # Without its own 404 page, Cloudflare answers unknown addresses with the home page.
        for prefix in ('', *(f'{code}/' for code in codes)):
            page = (stage / f'{prefix}404.html').read_text(encoding='utf-8').replace(NAMES['ece'], NAMES[field])
            (output / field / f'{prefix}404.html').write_text(page, encoding='utf-8')
        with (output / field / '_headers').open('a', encoding='utf-8') as headers:
            headers.write(SISTER_HEADERS)
    (output / 'ece/_redirects').write_text(redirects(codes), encoding='utf-8')
    for field, origin in ORIGINS.items():
        entries = ''.join(f'  <url><loc>{url}</loc></url>\n' for url in urls[field])
        (output / field / 'sitemap.xml').write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{entries}</urlset>\n', encoding='utf-8')
        (output / field / 'robots.txt').write_text(
            f'User-agent: *\nAllow: /\n\nSitemap: {origin}sitemap.xml\n', encoding='utf-8')
