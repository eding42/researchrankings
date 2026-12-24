#!/usr/bin/env python3
"""Build the list of faculty whose doctorates the PhD origins dataset looks for.

Reads the accepted rosters in data/faculty/ and writes one lead per person with the sources to try.
Makes no network calls. Stdlib only (Python 3.11+).
"""
from __future__ import annotations

from collections import Counter, defaultdict
import html
import json
from pathlib import Path
import re
import urllib.parse

from placement_extract import extract_bare_orcid
from placement_http import canonical_url, compact, sha256_bytes, utc_now
from placement_store import atomic_write_json, atomic_write_jsonl

ROOT = Path(__file__).resolve().parents[1]
FACULTY_DIR = ROOT / 'data' / 'faculty'
OUT_DIR = ROOT / 'data' / 'placement'

SCHEMA_VERSION = 2
SUPPORTED_APIS = ('asu-ecee-api', 'isu-ecpe-wp', 'riverside-ece-api')
IMAGE_EXTS = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.svg', '.bmp', '.ico')

CREDENTIAL_RE = re.compile(
    r'^(?:'
    r'ph\.?\s*d\.?|d\.?\s*phil\.?|m\.?\s*d\.?|sc\.?\s*d\.?|d\.?\s*sc\.?|'
    r'd\.?\s*eng\.?|dr\.?\s*-?\s*ing\.?|m\.?\s*s\.?|m\.?\s*eng\.?|m\.?\s*b\.?\s*a\.?|b\.?\s*s\.?|b\.?\s*e\.?|'
    r'j\.?\s*d\.?|p\.?\s*e\.?|c\.?\s*eng\.?|f\.?\s*r\.?\s*s\.?c?\.?|'
    r'f\.?\s*ieee\.?|ieee(?:\s+life)?(?:\s+(?:fellow|senior\s+member|member))?|'
    r'(?:life\s+|senior\s+)?(?:fellow|member)\b.*|.*\bfellow\b|'
    r'(?:assistant|associate|full|distinguished|university|endowed|adjunct|research)?\s*(?:.*professor\b)|'
    r'n\.?\s*a\.?\s*e\.?|n\.?\s*a\.?\s*s\.?|n\.?\s*a\.?\s*i\.?|a\.?\s*a\.?\s*a\.?\s*s\.?|'
    r'a\.?\s*i\.?\s*m\.?\s*b\.?\s*e\.?|a\.?\s*p\.?\s*s\.?|o\.?\s*s\.?\s*a\.?|'
    r's\.?\s*p\.?\s*i\.?\s*e\.?|a\.?\s*c\.?\s*m\.?|optica|ret\.?|emerit\w*'
    r')$',
    re.I,
)
LEADING_HONORIFIC_RE = re.compile(r'^(?:prof(?:essor)?\.?|dr\.?)\s+', re.I)
GENERATIONAL_SUFFIX_RE = re.compile(r'^(?:jr\.?|sr\.?|ii|iii|iv|v)$', re.I)
NICKNAME_RE = re.compile(r'\s*(?:\([^)]*\)|\[[^\]]*\]|\"[^"]*\")')
HTTP_ENTRY_ID_RE = re.compile(r'^[^:]+:(https?://.+)$')
PRINCETON_ENTRY_ID_RE = re.compile(r'^princeton-ece:(/people/[^#\s]+)$')
API_ENTRY_ID_RE = re.compile(r'^(asu-ecee-api|isu-ecpe-wp|riverside-ece-api):(.+)$')
SCHOLAR_HOST_RE = re.compile(r'(?:^|\.)scholar\.google\.', re.I)


def clean_name(raw: str) -> str:
    s = compact(html.unescape(raw)).replace(' ,', ',')
    s = re.sub(r'\s+\b(?:Ph\.?D\.?|M\.?D\.?|Sc\.?D\.?|D\.?Sc\.?)$', '', s, flags=re.I).strip()
    parts = [compact(p) for p in s.split(',') if compact(p)]
    kept = []
    for idx, part in enumerate(parts):
        if idx > 0 and CREDENTIAL_RE.match(part):
            continue
        kept.append(part)
    if len(kept) == 2 and not GENERATIONAL_SUFFIX_RE.match(kept[1]):
        if len(kept[0].split()) <= 2 and len(kept[1].split()) <= 3:
            s = f'{kept[1]} {kept[0]}'
        else:
            s = ', '.join(kept)
    elif len(kept) == 3 and GENERATIONAL_SUFFIX_RE.match(kept[1]):
        s = f'{kept[2]} {kept[0]}, {kept[1]}'
    else:
        s = ' '.join(kept[:1] + [', ' + p if GENERATIONAL_SUFFIX_RE.match(p) else ' ' + p for p in kept[1:]])
        s = s.replace(' ,', ',')
    s = LEADING_HONORIFIC_RE.sub('', s)
    return compact(s)


def search_name(cleaned: str) -> str:
    return compact(NICKNAME_RE.sub(' ', cleaned))


def extract_rank(claims: list[dict]) -> str:
    vals = [
        str(c.get('value') or '')
        for c in claims
        if c.get('property') in ('directory_title', 'profile_title', 'appointment_detail', 'official_appointment_category')
    ]
    text = ' | '.join(vals).lower()
    if re.search(r'\bassistant\s+(?:research\s+|clinical\s+|teaching\s+)?prof', text):
        return 'assistant'
    if re.search(r'\bassociate\s+(?:research\s+|clinical\s+|teaching\s+)?prof', text):
        return 'associate'
    if re.search(r'\b(?:distinguished|endowed|chair|chancellor|university|full)?\s*professor\b', text):
        return 'full_or_unspecified_prof'
    if 'assistant' in text:
        return 'assistant'
    if 'associate' in text:
        return 'associate'
    if re.search(r'\bprof\.?\b', text):
        return 'full_or_unspecified_prof'
    return 'unknown'


def is_image_url(url: str) -> bool:
    return urllib.parse.urlsplit(url).path.lower().endswith(IMAGE_EXTS)


def is_scholar_url(url: str) -> bool:
    return bool(SCHOLAR_HOST_RE.search(urllib.parse.urlsplit(url).netloc))


def repair_recovered_url(school: str, raw_url: str) -> tuple[list[str], str | None]:
    u = canonical_url(raw_url)
    if school == 'binghamton':
        prefix = 'https://www.binghamton.edu/electrical-computer-engineering/profile.html?id='
        if u.startswith(prefix):
            return ['https://www.binghamton.edu/electrical-computer-engineering/people/profile.html?id=' + u[len(prefix):], u], 'insert_people_segment'
    if school == 'fiu':
        prefix = 'https://cec.fiu.edu/about/profiles/'
        if u.startswith(prefix):
            return ['https://cec.fiu.edu/about/directory/profiles/' + u[len(prefix):], u], 'insert_directory_segment'
    if school == 'lsu':
        if u.startswith('https://www.ece.lsu.edu/fac/') and u.lower().endswith('.php'):
            return [u[:-4] + '.html', u], 'php_to_html_primary'
    return [u], None


def first_step(api: dict | None, candidates: list[dict], browser_dom_school: bool) -> str:
    if api is not None and api['source'] in SUPPORTED_APIS:
        return 'api'
    if candidates and not browser_dom_school:
        return 'profile'
    return 'search'


def detect_browser_schools(faculty_dir: Path, accepted_schools: dict) -> set[str]:
    browser = set()
    for sc, meta in accepted_schools.items():
        obs = json.loads((faculty_dir / meta['file']).read_text(encoding='utf8'))
        srcs = obs.get('sources', {})
        items = srcs.values() if isinstance(srcs, dict) else srcs
        if any(s.get('capture_format') == 'browser_dom' for s in items):
            browser.add(sc)
    return browser


def school_listing_urls(schools_cfg: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for sc, cfg in schools_cfg.items():
        urls = set()
        if cfg.get('roster_url'):
            urls.add(canonical_url(cfg['roster_url']))
        for item in cfg.get('lists') or []:
            if item.get('url'):
                urls.add(canonical_url(item['url']))
        out[sc] = urls
    return out


def extract_lead(
    person: dict,
    school: str,
    school_name: str,
    school_cfg: dict,
    url_counts: Counter,
    listing_urls: set[str],
    browser_schools: set[str],
) -> dict:
    appt = next(a for a in person['appointments'] if (a.get('decision') or {}).get('status') == 'included')
    raw_name = person.get('display_name') or ''
    cleaned = clean_name(raw_name)

    candidates: list[dict] = []
    seen_urls: set[str] = set()
    raw_entry_urls: list[str] = []
    fixes_applied: list[str] = []
    scholar_urls: list[str] = []
    api: dict | None = None
    rejected_non_profile: list[str] = []

    def add_candidate(u: str, origin: str) -> None:
        cu = canonical_url(u)
        if not cu:
            return
        if is_scholar_url(cu):
            if cu not in scholar_urls:
                scholar_urls.append(cu)
            return
        if is_image_url(cu):
            if cu not in rejected_non_profile:
                rejected_non_profile.append(cu)
            return
        if cu not in seen_urls:
            seen_urls.add(cu)
            candidates.append({'url': cu, 'origin': origin})

    def add_with_repair(raw_u: str, origin: str) -> None:
        fixed_list, fix_note = repair_recovered_url(school, raw_u)
        if fix_note:
            fixes_applied.append(fix_note)
            add_candidate(fixed_list[0], f'{origin}_repaired:{fix_note}')
            for fb in fixed_list[1:]:
                add_candidate(fb, f'{origin}_raw_fallback')
        else:
            add_candidate(fixed_list[0], origin)

    # 1. Unique canonical profile_urls (excluding known roster/listing pages).
    for u in person.get('profile_urls') or []:
        cu = canonical_url(u)
        if not cu:
            continue
        if is_scholar_url(cu):
            if cu not in scholar_urls:
                scholar_urls.append(cu)
        elif url_counts[cu] == 1 and cu not in listing_urls:
            add_with_repair(cu, 'unique_profile_url')
        elif url_counts[cu] == 1 and cu in listing_urls:
            rejected_non_profile.append(cu)

    # 2. Recover embedded URLs / API IDs from directory_entry_ids.
    for eid in person.get('directory_entry_ids') or []:
        m_api = API_ENTRY_ID_RE.match(eid)
        if m_api:
            api = {'source': m_api.group(1), 'profile_id': m_api.group(2)}
            continue
        m_princeton = PRINCETON_ENTRY_ID_RE.match(eid)
        if m_princeton:
            add_candidate('https://ece.princeton.edu' + m_princeton.group(1), 'princeton_entry_id')
            continue
        m_http = HTTP_ENTRY_ID_RE.match(eid)
        if m_http:
            raw_u = m_http.group(1)
            raw_entry_urls.append(raw_u)
            if is_scholar_url(raw_u):
                cu = canonical_url(raw_u)
                if cu not in scholar_urls:
                    scholar_urls.append(cu)
                continue
            if is_image_url(raw_u):
                rejected_non_profile.append(raw_u)
                continue
            add_with_repair(raw_u, 'directory_entry_id')

    # 3. Existing external identifiers in people.json (bare MOD-11-2-validated ORCID!).
    orcid = None
    openalex_author_id = None
    for ident in person.get('identifiers') or []:
        ns = (ident.get('namespace') or '').lower()
        val = ident.get('value')
        if ns == 'orcid' and val and not orcid:
            orcid = extract_bare_orcid(val)
        elif ns == 'openalex' and val and not openalex_author_id:
            openalex_author_id = val

    lists_cfg = school_cfg.get('lists') or []
    referer = lists_cfg[0].get('referer') if lists_cfg else None
    in_browser_school = school in browser_schools

    return {
        'person_id': person['id'],
        'school': school,
        'school_name': school_name,
        'institution_id': appt['institution_id'],
        'display_name': raw_name,
        'clean_name': cleaned,
        'search_name': search_name(cleaned),
        'appointment_category': appt.get('category'),
        'current_state': appt.get('current_state'),
        'rank_observed': extract_rank(person.get('claims') or []),
        'browser_dom_school': in_browser_school,
        'first_step': first_step(api, candidates, in_browser_school),
        'api': api,
        'candidates': candidates,
        'raw_entry_urls': raw_entry_urls,
        'url_fixes_applied': sorted(set(fixes_applied)),
        'rejected_non_profile': rejected_non_profile,
        'scholar_url': scholar_urls[0] if scholar_urls else None,
        'orcid': orcid,
        'openalex_author_id': openalex_author_id,
        'referer': referer,
    }


def build_leads(faculty_dir: Path = FACULTY_DIR, out_dir: Path = OUT_DIR) -> tuple[list[dict], dict]:
    people_bytes = (faculty_dir / 'people.json').read_bytes()
    accepted_bytes = (faculty_dir / 'accepted.json').read_bytes()
    people = json.loads(people_bytes)['people']
    accepted_schools = json.loads(accepted_bytes)['schools']
    schools_cfg = json.loads((faculty_dir / 'schools.json').read_text(encoding='utf8'))['schools']
    curr_schools = json.loads((faculty_dir / 'current.json').read_text(encoding='utf8'))['schools']
    curr_map = {s['institution_id']: (s['school'], s['name']) for s in curr_schools}

    included = [
        p for p in people
        if any((a.get('decision') or {}).get('status') == 'included' for a in p.get('appointments') or [])
    ]
    # Canonicalize URLs BEFORE counting uniqueness.
    url_counts = Counter(canonical_url(u) for p in included for u in p.get('profile_urls') or [] if canonical_url(u))
    listing_urls = school_listing_urls(schools_cfg)
    browser_schools = detect_browser_schools(faculty_dir, accepted_schools)

    leads = []
    for p in included:
        appt = next(a for a in p['appointments'] if (a.get('decision') or {}).get('status') == 'included')
        school, school_name = curr_map[appt['institution_id']]
        leads.append(extract_lead(
            p, school, school_name, schools_cfg.get(school, {}),
            url_counts, listing_urls.get(school, set()), browser_schools,
        ))

    leads.sort(key=lambda r: (r['school'], r['clean_name'].lower(), r['person_id']))

    step_counts = Counter(r['first_step'] for r in leads)
    origin_counts = Counter(
        (r['candidates'][0]['origin'] if r['candidates'] else ('api_backed' if r['api'] else 'missing_url'))
        for r in leads
    )
    by_sc_name: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in leads:
        by_sc_name[(r['school'], r['search_name'].lower())].append(r['person_id'])
    within_school_dups = [
        {'school': sc, 'search_name': nm, 'person_ids': pids}
        for (sc, nm), pids in sorted(by_sc_name.items())
        if len(pids) > 1
    ]

    leads_path = out_dir / 'leads.jsonl'
    atomic_write_jsonl(leads_path, leads)

    manifest = {
        'schema_version': SCHEMA_VERSION,
        'generated_at': utc_now(),
        'inputs': {
            'people_sha256': sha256_bytes(people_bytes),
            'accepted_sha256': sha256_bytes(accepted_bytes),
        },
        'output': {
            'file': 'leads.jsonl',
            'sha256': sha256_bytes(leads_path.read_bytes()),
            'rows': len(leads),
        },
        'schools': len({r['school'] for r in leads}),
        'browser_dom_schools': sorted(browser_schools),
        'first_steps': dict(step_counts),
        'url_origins': dict(origin_counts),
        'ranks_observed': dict(Counter(r['rank_observed'] for r in leads)),
        'appointment_categories': dict(Counter(r['appointment_category'] for r in leads)),
        'current_states': dict(Counter(r['current_state'] for r in leads)),
        'with_orcid': sum(1 for r in leads if r['orcid']),
        'with_openalex': sum(1 for r in leads if r['openalex_author_id']),
        'with_scholar_url': sum(1 for r in leads if r['scholar_url']),
        'url_fixes_count': sum(1 for r in leads if r['url_fixes_applied']),
        'within_school_name_collisions': within_school_dups,
    }
    atomic_write_json(out_dir / 'leads-manifest.json', manifest)
    return leads, manifest
