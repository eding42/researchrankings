#!/usr/bin/env python3
"""Fetch sources for the PhD origins dataset and record what each one states.

Collectors run in order of authority: university APIs, official profiles, linked pages and CVs,
then ORCID and Wikidata searches. Each saves its claims as it finishes a person, so an
interrupted run resumes where it stopped. Stdlib only (Python 3.11+).
"""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import re
import urllib.parse

import placement_extract as px
import placement_http as phttp
import placement_store as ps

ROOT = Path(__file__).resolve().parents[1]
SCHOOLS_JSON = ROOT / 'data' / 'faculty' / 'schools.json'
ASU_API_URL = 'https://search.asu.edu/api/v1/webdir-profiles/faculty-staff/filtered?dept_ids=1663&size=200'
ASU_PAGE_SIZE = 200
ORCID_API_BASE = 'https://pub.orcid.org/v3.0'
WIKIDATA_SPARQL = 'https://query.wikidata.org/sparql'
ASSISTANT_PROF_RE = re.compile(r'\bassistant\s+prof', re.I)
EMPLOYER_STOPWORDS = frozenset({'university', 'of', 'the', 'at', 'in', 'institute', 'technology', 'college', 'and', 'for'})
CAMPUS_SUFFIX_RE = re.compile(
    r'\s*(?:,|–|—|\s+at\s+|\s+West\s+Lafayette|\s+Urbana[- ]Champaign|\s+Boulder|\s+Twin\s+Cities|\s+College\s+Park)\s*'
)

Findings = tuple[list[dict], list[dict]]  # claims, links


# ---------------------------------------------------------------------------
# Turning responses into claims

def _response_fields(res: phttp.FetchResult) -> dict:
    return {
        'final_url': res.final_url,
        'http_status': res.status,
        'response_sha256': res.response_sha256 if res.ok else None,
        'observed_at': res.observed_at,
    }


def _status(lead: dict, step: str, source_type: str, kind: str, reason: str,
            res: phttp.FetchResult, url: str | None = None, **extra) -> dict:
    return ps.status_claim(
        person_id=lead['person_id'], step=step, kind=kind, source_type=source_type,
        url=url or res.url, reason=reason, **_response_fields(res), **extra,
    )


def _blocked(lead: dict, step: str, source_type: str, res: phttp.FetchResult, url: str | None = None, **extra) -> dict:
    return _status(lead, step, source_type, 'source_blocked', res.blocked_reason or res.error or 'fetch_failed',
                   res, url, retryable=res.retryable, **extra)


def _doctorates(lead: dict, step: str, source_type: str, docs: list[dict], first_faculty_year: int | None,
                url: str, **provenance) -> list[dict]:
    return [
        ps.doctorate_claim(
            person_id=lead['person_id'], step=step, source_type=source_type, url=url,
            degree_type=d['degree_type'], raw_institution=d['raw_institution'], year=d['year'], field=d['field'],
            verbatim_quote=d['verbatim_quote'], extraction_method=d['extraction_method'],
            first_faculty_year=first_faculty_year, **provenance,
        )
        for d in docs
    ]


def _links(lead: dict, step: str, source_url: str, **urls) -> list[dict]:
    return [ps.link_record(person_id=lead['person_id'], step=step, source_url=source_url, **urls)] if any(urls.values()) else []


def _school_name(lead: dict) -> str:
    return lead.get('school_name') or lead['school']


def _parse_json(res: phttp.FetchResult, expected: type):
    """Return the decoded body, or None when it is not JSON of the expected type."""
    try:
        data = json.loads(res.body.decode('utf-8', errors='replace'))
    except ValueError:
        return None
    return data if isinstance(data, expected) else None


def _is_pdf(res: phttp.FetchResult) -> bool:
    return res.body.startswith(b'%PDF') or 'pdf' in res.content_type


def _http_url(value) -> list[str]:
    url = str(value or '').strip()
    return [url] if url.startswith('http') else []


# ---------------------------------------------------------------------------
# Selecting people and running collectors

def select_for_step(
    out_dir: Path, step: str, schools: set[str] | None = None, limit: int | None = None,
) -> tuple[list[tuple[dict, dict]], set[str]]:
    """Return (lead, reduced state) pairs waiting on `step`, and every stored claim ID."""
    claims = ps.load_claims(out_dir, schools=schools)
    links = ps.load_links(out_dir)
    normalizer = ps.InstitutionNormalizer()
    selected = []
    for lead in ps.load_leads(out_dir, schools=schools):
        pid = lead['person_id']
        reduced = ps.reduce_person(lead, claims.get(pid, []), normalizer, links.get(pid))
        if reduced['next_step'] == step:
            selected.append((lead, reduced))
    return selected[:limit], ps.claim_ids(claims)


def _collect_people(out_dir: Path, items: list[tuple[dict, dict]], step: str, collect, url_of,
                    workers: int, seen_ids: set[str]) -> dict:
    """Run `collect(lead, reduced)` with hosts interleaved, saving each person on completion."""
    kinds: Counter = Counter()
    totals: Counter = Counter()

    def attempt(item):
        lead, reduced = item
        try:
            return item, collect(lead, reduced), False
        except Exception:  # One bad page must not lose the rest of the run.
            return item, ([ps.status_claim(
                person_id=lead['person_id'], step=step, kind='source_blocked', source_type='official_profile',
                url=url_of(item) or '', observed_at=phttp.utc_now(), reason='worker_error', retryable=True,
            )], []), True

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(attempt, item) for item in phttp.interleave_by_host(items, url_of)]
        for future in as_completed(futures):
            (lead, _), (claims, links), failed = future.result()
            totals['claims_written'] += ps.append_claims(out_dir, lead['school'], claims, existing_ids=seen_ids)
            totals['links_written'] += ps.append_links(out_dir, links)
            totals['worker_errors'] += failed
            kinds.update(c['kind'] for c in claims)
    return {
        'processed': len(items),
        'claims_written': totals['claims_written'],
        'links_written': totals['links_written'],
        'claims_by_kind': dict(kinds),
        'worker_errors': totals['worker_errors'],
    }


# ---------------------------------------------------------------------------
# University APIs

def _raw_value(field) -> str:
    if isinstance(field, dict) and 'raw' in field:
        field = field['raw']
    if isinstance(field, list):
        return '\n'.join(str(x) for x in field if x)
    return str(field or '')


def _api_record(lead: dict, res: phttp.FetchResult, url: str, education: str, bio: str, miss_reason: str) -> list[dict]:
    """Read a doctorate from the structured education field, falling back to the biography."""
    names = {'person_name': lead['clean_name'], 'employer_name': _school_name(lead)}
    docs = px.extract_doctorates_from_text(education, structured_field=True, **names)
    if not docs and bio:
        docs = px.extract_doctorates_from_text(bio, **names)
    first_year = px.extract_first_faculty_year(bio)
    if docs:
        return _doctorates(lead, 'api', 'university_api', docs, first_year, url, **_response_fields(res))
    return [_status(lead, 'api', 'university_api', 'not_stated', miss_reason, res, url, first_faculty_year=first_year)]


def _collect_asu(leads: list[dict], fetcher: phttp.PoliteFetcher, schools_cfg: dict) -> Findings:
    res = fetcher.fetch(ASU_API_URL, accept='application/json')
    if not res.ok:
        return [_blocked(lead, 'api', 'university_api', res) for lead in leads], []
    payload = _parse_json(res, dict)
    if payload is None:
        return [_status(lead, 'api', 'university_api', 'source_blocked', 'invalid_json', res, retryable=True) for lead in leads], []

    results = payload.get('results') or []
    by_id = {_raw_value(item.get('asurite_id')).strip(): item for item in results}
    truncated = len(results) >= ASU_PAGE_SIZE
    claims: list[dict] = []
    links: list[dict] = []
    for lead in leads:
        item = by_id.get((lead.get('api') or {}).get('profile_id') or None)
        if not item:
            reason = 'asurite_missing_possible_truncation' if truncated else 'asurite_not_in_api_payload'
            claims.append(_status(lead, 'api', 'university_api', 'not_stated', reason, res, retryable=truncated))
            continue
        education = _raw_value(item.get('education'))
        if '<' in education:
            education = px.html_to_text(education)
        orcid = px.extract_bare_orcid(_raw_value(item.get('orcid_id') or item.get('orcid')))
        links += _links(
            lead, 'api', ASU_API_URL,
            orcids=[orcid] if orcid else [],
            cv_urls=_http_url(_raw_value(item.get('cv_url') or item.get('curriculum_vitae'))),
            personal_site_urls=_http_url(_raw_value(item.get('website') or item.get('personal_website'))),
        )
        claims += _api_record(lead, res, ASU_API_URL, education, px.html_to_text(_raw_value(item.get('bio'))), 'no_doctorate_in_api_fields')
    return claims, links


def _collect_iowa_state(leads: list[dict], fetcher: phttp.PoliteFetcher, schools_cfg: dict) -> Findings:
    list_urls = [
        item['url'] for item in schools_cfg.get('iowa-state', {}).get('lists', [])
        if 'wp-json/wp/v2/profile' in item.get('url', '')
    ]
    by_id: dict[str, tuple[dict, phttp.FetchResult]] = {}
    failed: tuple[phttp.FetchResult, str, bool] | None = None
    for url in list_urls:
        res = fetcher.fetch(url, accept='application/json')
        items = _parse_json(res, list) if res.ok else None
        if items is None:
            failed = (res, 'invalid_json', True) if res.ok else (res, res.blocked_reason or 'fetch_failed', res.retryable)
            continue
        for item in items:
            if item.get('id'):
                by_id.setdefault(str(item['id']), (item, res))

    claims: list[dict] = []
    links: list[dict] = []
    for lead in leads:
        hit = by_id.get(str((lead.get('api') or {}).get('profile_id') or ''))
        if not hit and failed and not by_id:
            res, reason, retryable = failed
            claims.append(_status(lead, 'api', 'university_api', 'source_blocked', reason, res, retryable=retryable))
            continue
        if not hit:
            # No response describes this person, so the claim carries no HTTP status.
            claims.append(ps.status_claim(
                person_id=lead['person_id'], step='api', kind='not_stated', source_type='university_api',
                url=list_urls[0] if list_urls else 'https://www.engineering.iastate.edu/people/',
                observed_at=phttp.utc_now(), reason='wp_id_not_in_api_payload',
            ))
            continue
        item, res = hit
        acf = item.get('acf') if isinstance(item.get('acf'), dict) else {}
        entries = acf.get('education') or ''
        education = '\n'.join(
            px.html_to_text(json.dumps(x) if isinstance(x, dict) else str(x))
            for x in (entries if isinstance(entries, list) else [entries])
        )
        profile_url = item.get('link') or res.url
        content = (item.get('content') or {}).get('rendered') or ''
        bio, side = px.parse_html(content, profile_url) if content else ('', {})
        found = _api_record(lead, res, profile_url, education, bio, 'no_doctorate_in_wp_api')
        if found[0]['kind'] != 'doctorate':
            side = {**side, 'official_profile_urls': _http_url(item.get('link'))}
        claims += found
        links += _links(lead, 'api', profile_url, **side)
    return claims, links


def _collect_riverside(leads: list[dict], fetcher: phttp.PoliteFetcher, schools_cfg: dict) -> Findings:
    keys = ('degree', 'field', 'major', 'institution', 'school', 'year', 'graduationYear')
    claims: list[dict] = []
    links: list[dict] = []
    for lead in leads:
        url = f"https://profiles.ucr.edu/api/profile/{(lead.get('api') or {}).get('profile_id')}"
        res = fetcher.fetch(url, accept='application/json')
        if not res.ok:
            claims.append(_blocked(lead, 'api', 'university_api', res))
            continue
        item = _parse_json(res, dict)
        if item is None:
            claims.append(_status(lead, 'api', 'university_api', 'source_blocked', 'invalid_json', res, retryable=True))
            continue
        entries = item.get('educations') or item.get('degrees') or item.get('education') or []
        education = '\n'.join(
            ', '.join(str(e[k]) for k in keys if e.get(k)) if isinstance(e, dict) else px.html_to_text(str(e))
            for e in (entries if isinstance(entries, list) else [entries])
        )
        bio = px.html_to_text(str(item.get('bio') or item.get('biography') or item.get('summary') or ''))
        orcid = px.extract_bare_orcid(str(item.get('orcid') or ''))
        links += _links(
            lead, 'api', url,
            orcids=[orcid] if orcid else [],
            cv_urls=_http_url(item.get('cvUrl') or item.get('cv')),
            personal_site_urls=_http_url(item.get('websiteUrl') or item.get('personalWebsite')),
        )
        claims += _api_record(lead, res, url, education, bio, 'no_doctorate_in_ucr_api')
    return claims, links


API_COLLECTORS = {'asu': _collect_asu, 'iowa-state': _collect_iowa_state, 'riverside': _collect_riverside}


def collect_apis(
    out_dir: Path = ps.DEFAULT_OUT_DIR, schools: set[str] | None = None,
    fetcher: phttp.PoliteFetcher | None = None, schools_json: Path = SCHOOLS_JSON, delay: float = 0.5,
) -> dict:
    selected, seen_ids = select_for_step(out_dir, 'api', schools=schools)
    by_school: dict[str, list[dict]] = {}
    for lead, _ in selected:
        by_school.setdefault(lead['school'], []).append(lead)
    fetcher = fetcher or phttp.PoliteFetcher(min_delay=delay)
    schools_cfg = json.loads(schools_json.read_text(encoding='utf8'))['schools'] if by_school else {}
    summary = {}
    claims_written = links_written = 0
    for school in sorted(by_school.keys() & API_COLLECTORS.keys()):
        claims, links = API_COLLECTORS[school](by_school[school], fetcher, schools_cfg)
        claims_written += ps.append_claims(out_dir, school, claims, existing_ids=seen_ids)
        links_written += ps.append_links(out_dir, links)
        summary[school] = dict(Counter(c['kind'] for c in claims))
    return {'schools': summary, 'claims_written': claims_written, 'links_written': links_written}


# ---------------------------------------------------------------------------
# Official profiles

def _collect_profile(lead: dict, reduced: dict, fetcher: phttp.PoliteFetcher) -> Findings:
    failures: list[dict] = []
    for url in reduced['pending_official_urls'] or [c['url'] for c in lead.get('candidates') or []]:
        res = fetcher.fetch(url, accept='text/html,application/xhtml+xml;q=0.9,*/*;q=0.5', referer=lead.get('referer'))
        tried = [url, res.final_url]
        if not res.ok:
            failures.append(_blocked(lead, 'profile', 'official_profile', res, url, attempted_urls=[] if res.retryable else [url]))
            continue
        if _is_pdf(res):
            claim = _status(lead, 'profile', 'official_profile', 'not_stated', 'profile_is_pdf', res, url, attempted_urls=tried)
            return [claim], _links(lead, 'profile', url, cv_urls=[res.final_url])
        text, side = px.parse_html(res.body, res.final_url)
        if not px.surname_present(lead['clean_name'], text):
            failures.append(_status(lead, 'profile', 'official_profile', 'source_blocked', 'surname_mismatch', res, url, attempted_urls=tried))
            continue
        links = _links(lead, 'profile', res.final_url, **side)
        docs = px.extract_doctorates_from_text(text, person_name=lead['clean_name'], employer_name=_school_name(lead))
        first_year = px.extract_first_faculty_year(text)
        if docs:
            return _doctorates(lead, 'profile', 'official_profile', docs, first_year, url, **_response_fields(res)), links
        kind, reason = (
            ('in_progress', 'in_progress_in_education_block') if px.detect_in_progress(text)
            else ('not_stated', 'no_doctorate_on_profile_page')
        )
        return [_status(lead, 'profile', 'official_profile', kind, reason, res, url,
                        first_faculty_year=first_year, attempted_urls=tried)], links
    return failures, []


def collect_profiles(
    out_dir: Path = ps.DEFAULT_OUT_DIR, schools: set[str] | None = None, limit: int | None = None,
    delay: float = 0.5, workers: int = 4, fetcher: phttp.PoliteFetcher | None = None,
) -> dict:
    selected, seen_ids = select_for_step(out_dir, 'profile', schools=schools, limit=limit)
    fetcher = fetcher or phttp.PoliteFetcher(min_delay=delay)
    return _collect_people(
        out_dir, selected, 'profile',
        lambda lead, reduced: _collect_profile(lead, reduced, fetcher),
        lambda item: next(iter(item[1]['pending_official_urls']), None),
        workers, seen_ids,
    )


# ---------------------------------------------------------------------------
# Linked ORCID records, CVs and personal sites

def _year(value) -> int | None:
    raw = ((value or {}).get('year') or {}).get('value')
    return int(raw) if raw and str(raw).isdigit() else None


def _orcid_summaries(data: dict, key: str) -> list[dict]:
    return [
        summary.get(key) or {}
        for group in data.get('affiliation-group') or []
        for summary in group.get('summaries') or []
    ]


def _orcid_first_faculty_year(orcid: str, fetcher: phttp.PoliteFetcher) -> int | None:
    res = fetcher.fetch(f'{ORCID_API_BASE}/{orcid}/employments', accept='application/json', check_robots=False)
    data = _parse_json(res, dict) if res.ok else None
    years = [
        _year(job.get('start-date')) for job in _orcid_summaries(data or {}, 'employment-summary')
        if ASSISTANT_PROF_RE.search(str(job.get('role-title') or ''))
    ]
    return min((y for y in years if y), default=None)


def _collect_orcid(
    lead: dict, orcids: list[str], fetcher: phttp.PoliteFetcher,
    step: str = 'links', method: str = 'orcid_record', miss_reason: str = 'no_doctorate_in_orcid',
) -> list[dict]:
    """Return doctorate claims from the first record that states one, otherwise every miss."""
    misses: list[dict] = []
    for orcid in orcids:
        res = fetcher.fetch(f'{ORCID_API_BASE}/{orcid}/educations', accept='application/json', check_robots=False)
        if not res.ok:
            misses.append(_blocked(lead, step, 'orcid_api', res, attempted_orcids=[] if res.retryable else [orcid]))
            continue
        data = _parse_json(res, dict)
        if data is None:
            misses.append(_status(lead, step, 'orcid_api', 'source_blocked', 'invalid_json', res, retryable=True))
            continue
        docs = []
        for entry in _orcid_summaries(data, 'education-summary'):
            role = str(entry.get('role-title') or '')
            department = str(entry.get('department-name') or '')
            institution = str((entry.get('organization') or {}).get('name') or '').strip()
            degree = px.DEGREE_RE.search(role)
            if institution and degree:
                year = _year(entry.get('end-date'))
                docs.append({
                    'degree_type': px.canonical_degree_type(degree.group(0)), 'raw_institution': institution,
                    'year': year, 'field': department or None, 'extraction_method': method,
                    'verbatim_quote': phttp.compact(f"{role}, {department}, {institution}, {year or ''}").strip(' ,'),
                })
        if docs:
            first_year = _orcid_first_faculty_year(orcid, fetcher)
            return _doctorates(lead, step, 'orcid_api', docs, first_year, res.url, **_response_fields(res))
        misses.append(_status(lead, step, 'orcid_api', 'not_stated', miss_reason, res, attempted_orcids=[orcid]))
    return misses


def _read_linked_page(lead: dict, res: phttp.FetchResult, source_type: str) -> Findings:
    tried = [res.url, res.final_url]
    links: list[dict] = []
    if _is_pdf(res):
        try:
            text = px.pdf_bytes_to_text(res.body)
        except (RuntimeError, ValueError, OSError):
            return [_status(lead, 'links', source_type, 'not_stated', 'pdf_text_extraction_failed', res, attempted_urls=tried)], []
    else:
        text, side = px.parse_html(res.body, res.final_url)
        links = _links(lead, 'links', res.final_url, **side)
    docs = px.extract_doctorates_from_text(text, person_name=lead['clean_name'], employer_name=_school_name(lead))
    first_year = px.extract_first_faculty_year(text)
    if docs:
        return _doctorates(lead, 'links', source_type, docs, first_year, res.url, **_response_fields(res)), links
    return [_status(lead, 'links', source_type, 'not_stated', 'no_doctorate_in_linked_source', res,
                    first_faculty_year=first_year, attempted_urls=tried)], links


def _collect_linked_sources(lead: dict, reduced: dict, fetcher: phttp.PoliteFetcher) -> Findings:
    pending = reduced['pending_side_links']
    claims = _collect_orcid(lead, pending['orcids'], fetcher)
    if any(c['kind'] == 'doctorate' for c in claims):
        return claims, []
    links: list[dict] = []
    sources = [('pdf_cv', u) for u in pending['cv_urls']] + [('personal_site', u) for u in pending['personal_site_urls']]
    for source_type, url in sources:
        res = fetcher.fetch(url, accept='application/pdf,text/html;q=0.9,*/*;q=0.5')
        if not res.ok:
            claims.append(_blocked(lead, 'links', source_type, res, url, attempted_urls=[] if res.retryable else [url]))
            continue
        found, more_links = _read_linked_page(lead, res, 'pdf_cv' if _is_pdf(res) else source_type)
        claims += found
        links += more_links
        if any(c['kind'] == 'doctorate' for c in found):
            break
    return claims, links


def _first_linked_url(item: tuple[dict, dict]) -> str | None:
    pending = item[1]['pending_side_links']
    return next(iter(pending['cv_urls'] + pending['personal_site_urls'] + ([ORCID_API_BASE] if pending['orcids'] else [])), None)


def collect_links(
    out_dir: Path = ps.DEFAULT_OUT_DIR, schools: set[str] | None = None, limit: int | None = None,
    delay: float = 0.5, workers: int = 4, fetcher: phttp.PoliteFetcher | None = None,
) -> dict:
    selected, seen_ids = select_for_step(out_dir, 'links', schools=schools, limit=limit)
    fetcher = fetcher or phttp.PoliteFetcher(min_delay=delay)
    return _collect_people(
        out_dir, selected, 'links',
        lambda lead, reduced: _collect_linked_sources(lead, reduced, fetcher),
        _first_linked_url, workers, seen_ids,
    )


# ---------------------------------------------------------------------------
# ORCID search

def orcid_org_queries(school_name: str) -> list[str]:
    """The school's name, then the name without its campus when that stays specific enough."""
    full = phttp.compact(re.sub('[–—]', ' ', school_name or ''))
    if not full:
        return []
    short = phttp.compact(CAMPUS_SUFFIX_RE.split(school_name)[0])
    usable = short != full and len(short) >= 12 and short.lower() not in ('university of california', 'university of texas')
    return [full, short] if usable else [full]


def _search_orcid_for(lead: dict, fetcher: phttp.PoliteFetcher) -> Findings:
    name = re.sub(r'\([^)]*\)|"[^"]*"|\'[^\']*\'', ' ', lead.get('clean_name') or '')
    tokens = [t.strip('.,') for t in name.split() if t.strip('.,')]
    url = f'{ORCID_API_BASE}/search/'

    def no_match(reason: str) -> Findings:
        return [ps.status_claim(
            person_id=lead['person_id'], step='search', kind='not_stated', source_type='orcid_api',
            url=url, observed_at=phttp.utc_now(), reason=reason,
        )], []

    if len(tokens) < 2 or len(tokens[0]) < 2 or len(tokens[-1]) < 2:
        return no_match('orcid_search_skipped_short_name')
    for org in orcid_org_queries(lead.get('school_name') or ''):
        given, family, org = (s.replace('"', '') for s in (tokens[0], tokens[-1], org))
        query = f'given-names:{given} AND family-name:{family} AND affiliation-org-name:"{org}"'
        url = f'{ORCID_API_BASE}/search/?q={urllib.parse.quote(query)}'
        res = fetcher.fetch(url, accept='application/json', check_robots=False)
        if not res.ok:
            return [_blocked(lead, 'search', 'orcid_api', res)], []
        data = _parse_json(res, dict)
        if data is None:
            return [_status(lead, 'search', 'orcid_api', 'source_blocked', 'invalid_json', res, retryable=True)], []
        hits = data.get('result') or []
        if not hits:
            continue
        if len(hits) > 1:
            return [_status(lead, 'search', 'orcid_api', 'not_stated', f'orcid_search_ambiguous_{len(hits)}_hits', res)], []
        orcid = ((hits[0].get('orcid-identifier') or {}).get('path') or '').strip().upper()
        if not px.valid_orcid(orcid):
            return [_status(lead, 'search', 'orcid_api', 'not_stated', 'orcid_search_invalid_id', res)], []
        claims = _collect_orcid(lead, [orcid], fetcher, 'search', 'orcid_search', 'orcid_search_no_doctorate')
        return claims, _links(lead, 'search', url, orcids=[orcid])
    return no_match('orcid_search_no_match')


def search_orcid(
    out_dir: Path = ps.DEFAULT_OUT_DIR, schools: set[str] | None = None, limit: int | None = None,
    delay: float = 0.25, workers: int = 4, fetcher: phttp.PoliteFetcher | None = None,
) -> dict:
    """Search ORCID by name and employer for everyone without a doctorate who has not been searched."""
    claims = ps.load_claims(out_dir, schools=schools)
    normalizer = ps.InstitutionNormalizer()
    selected = []
    for lead in ps.load_leads(out_dir, schools=schools):
        own = claims.get(lead['person_id'], [])
        searched = any(
            c['source_type'] == 'orcid_api' and '/search/' in c['url'] and not c.get('retryable') for c in own
        )
        reduced = ps.reduce_person(lead, own, normalizer)
        if not searched and not reduced['doctorates']:
            selected.append((lead, reduced))
    fetcher = fetcher or phttp.PoliteFetcher(min_delay=delay)
    return _collect_people(
        out_dir, selected[:limit], 'search',
        lambda lead, reduced: _search_orcid_for(lead, fetcher),
        lambda item: ORCID_API_BASE, workers, ps.claim_ids(claims),
    )


# ---------------------------------------------------------------------------
# Wikidata search

def employer_matches(labels: set[str], school_name: str) -> bool:
    """Require every distinctive word, so UC San Diego never matches UC San Francisco."""
    target = {t for t in px.fold(school_name).split() if t not in EMPLOYER_STOPWORDS and len(t) >= 2}
    return bool(target) and any(target <= set(px.fold(label).split()) for label in labels)


def _wikidata_query(orcid: str | None, name: str) -> str | None:
    def quoted(value: str) -> str:
        return value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', ' ').replace('\r', ' ')

    education = (
        '?item p:P69 ?stmt . ?stmt ps:P69 ?edu . ?stmt pq:P512 ?deg . '
        'OPTIONAL { ?stmt pq:P582 ?endTime . } '
        'SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } '
    )
    if orcid:
        return (
            'SELECT DISTINCT ?item ?eduLabel ?degLabel ?endTime WHERE { '
            f'?item wdt:P496 "{quoted(orcid)}" . {education}}} LIMIT 25'
        )
    if len((name or '').split()) < 2:
        return None
    # Employers are concatenated so each education statement stays one row.
    return (
        'SELECT ?item ?eduLabel ?degLabel ?endTime (GROUP_CONCAT(DISTINCT ?empL; separator="|") AS ?emps) WHERE { '
        f'?item rdfs:label "{quoted(name)}"@en . ?item wdt:P31 wd:Q5 . '
        '?item wdt:P108 ?emp . ?emp rdfs:label ?empL . FILTER(LANG(?empL) = "en") '
        f'{education}}} GROUP BY ?item ?eduLabel ?degLabel ?endTime LIMIT 25'
    )


def _search_wikidata_for(lead: dict, orcid: str | None, query: str, fetcher: phttp.PoliteFetcher) -> list[dict]:
    url = f'{WIKIDATA_SPARQL}?format=json&query={urllib.parse.quote(query)}'
    res = fetcher.fetch(url, accept='application/sparql-results+json', check_robots=False)
    if not res.ok:
        return [_blocked(lead, 'search', 'wikidata', res)]
    rows = ((_parse_json(res, dict) or {}).get('results') or {}).get('bindings') or []

    def value(row: dict, key: str) -> str:
        return (row.get(key) or {}).get('value') or ''

    if not orcid:
        people = {value(row, 'item') for row in rows}
        rows = [r for r in rows if len(people) == 1 and employer_matches(set(value(r, 'emps').split('|')), _school_name(lead))]
    claims = {}
    for row in rows:
        institution, label, end = value(row, 'eduLabel'), value(row, 'degLabel'), value(row, 'endTime')[:4]
        degree = px.DEGREE_RE.search(label)
        if not institution or not degree:
            continue
        year = int(end) if len(end) == 4 and end.isdigit() else None
        doc = {
            'degree_type': px.canonical_degree_type(degree.group(0)), 'raw_institution': institution, 'year': year, 'field': None,
            'verbatim_quote': phttp.compact(f"{label} | {institution} | {year or ''}").strip(' |'),
            'extraction_method': 'wikidata_orcid' if orcid else 'wikidata_name_employer',
        }
        provenance = {**_response_fields(res), 'final_url': None}
        for claim in _doctorates(lead, 'search', 'wikidata', [doc], None, value(row, 'item'), **provenance):
            claims.setdefault(claim['claim_id'], claim)
    return list(claims.values()) or [_status(lead, 'search', 'wikidata', 'not_stated', 'no_unambiguous_wikidata_doctorate', res)]


def search_wikidata(
    out_dir: Path = ps.DEFAULT_OUT_DIR, schools: set[str] | None = None, limit: int | None = None,
    delay: float = 1.0, fetcher: phttp.PoliteFetcher | None = None,
) -> dict:
    selected, seen_ids = select_for_step(out_dir, 'search', schools=schools)
    links = ps.load_links(out_dir)
    fetcher = fetcher or phttp.PoliteFetcher(min_delay=delay)

    def orcid_of(lead: dict) -> str | None:
        return lead.get('orcid') or next(iter(links.get(lead['person_id'], {}).get('orcids') or []), None)

    todo = [(lead, reduced) for lead, reduced in selected
            if not reduced['wikidata_attempted'] and _wikidata_query(orcid_of(lead), lead['search_name'])]

    def collect(lead: dict, reduced: dict) -> Findings:
        orcid = orcid_of(lead)
        return _search_wikidata_for(lead, orcid, _wikidata_query(orcid, lead['search_name']), fetcher), []

    return _collect_people(out_dir, todo[:limit], 'search', collect, lambda item: WIKIDATA_SPARQL, 1, seen_ids)
