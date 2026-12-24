#!/usr/bin/env python3
"""Storage, institution matching and the reducer for the PhD origins dataset.

Claims are append-only: a correction supersedes the claim it replaces. `reduce_person` derives each
person's doctorates and next collection step from their claims, and `build_state` applies it to
everyone. Reads data/faculty/ and data/affiliation-map.csv but never changes them.
Stdlib only (Python 3.11+).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager
import csv
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile

from placement_extract import canonical_degree_type, fold
from placement_http import RETRYABLE_REASONS, canonical_url, utc_now

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = ROOT / 'data' / 'placement'
DEFAULT_AFFIL_MAP = ROOT / 'data' / 'affiliation-map.csv'
DEFAULT_ALIASES = DEFAULT_OUT_DIR / 'phd-institution-aliases.csv'

CLAIM_KINDS = frozenset({
    'doctorate',
    'in_progress',
    'no_doctorate_confirmed',
    'not_stated',
    'source_blocked',
    'supersede',
})
SOURCE_RANK = {
    'manual_verified': 5,
    'orcid_api': 5,
    'llm_audit': 4,
    'university_api': 4,
    'official_profile': 4,
    'browser_capture': 4,
    'pdf_cv': 3,
    'personal_site': 2,
    'wikidata': 2,
    'web_search': 1,
}
# Order claims are stored in; empty fields are left out.
CLAIM_FIELDS = (
    'claim_id', 'person_id', 'step', 'kind', 'source_type', 'evidence_type', 'url', 'final_url',
    'http_status', 'response_sha256', 'capture_sha256', 'observed_at', 'degree_type', 'raw_institution',
    'year', 'field', 'first_faculty_year', 'verbatim_quote', 'extraction_method', 'model', 'reason',
    'notes', 'retryable', 'attempted_urls', 'attempted_orcids', 'supersedes',
)
VERIFICATION_VERDICTS = frozenset({
    'correct',
    'wrong_person',
    'wrong_institution',
    'wrong_year',
    'not_a_degree',
    'unclear',
})
VERDICT_RANK = {'correct': 2, 'unclear': 1}
AMBIGUOUS_RAW_NAMES = frozenset({
    'university of illinois',
    'university of california',
    'university of texas',
    'university of wisconsin',
    'university of massachusetts',
    'university of maryland',
    'university of michigan system',
    'state university of new york',
    'suny',
    'indiana university',
    'purdue university system',
    'university of north carolina',
    'university of florida system',
    'indian institute of technology',
    'iit',
    'nit',
    'university of london',
    'university of paris',
    'university of tokyo system',
})


EMAIL_RE = re.compile(r'[\w.+%-]+@[\w-]+(?:\.[\w-]+)+')
PHONE_RE = re.compile(
    r'(?<![\w/.=-])(?:\+?\d{1,3}[-. ])?(?:\(\d{3}\) ?|\d{3}[-. ])\d{3}[-. ]\d{4}(?![\w-])'
)
CONTACT_TEXT_FIELDS = ('verbatim_quote', 'notes', 'note', 'raw_institution', 'field')


def redact_contacts(record: dict) -> dict:
    """Replace emails and phone numbers in free text; the dataset is public and never needs them."""
    out = dict(record)
    for key in CONTACT_TEXT_FIELDS:
        if isinstance(out.get(key), str):
            out[key] = PHONE_RE.sub('[phone removed]', EMAIL_RE.sub('[email removed]', out[key]))
    return out


def stored_claim(claim: dict) -> dict:
    """The form a claim is saved in: known fields in a fixed order, without empty values or contacts."""
    unknown = claim.keys() - set(CLAIM_FIELDS)
    if unknown:
        raise ValueError(f'Unknown claim fields: {sorted(unknown)}')
    clean = redact_contacts(claim)
    return {k: clean[k] for k in CLAIM_FIELDS if clean.get(k) not in (None, '', False, [])}


def canonical_inst_id(raw_id: str) -> str:
    s = (raw_id or '').strip().rstrip('/')
    if not s:
        return ''
    if re.fullmatch(r'I\d+', s):
        return f'https://openalex.org/{s}'
    return s


# ---------------------------------------------------------------------------
# Locking & atomic file I/O

@contextmanager
def store_lock(out_dir: Path):
    name = 'ecerankings-placement-' + hashlib.sha256(str(out_dir.resolve()).encode()).hexdigest()[:16] + '.lock'
    lock_path = Path(tempfile.gettempdir()) / name
    with lock_path.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        Path(tmp_name).unlink(missing_ok=True)


def atomic_write_json(path: Path, value) -> None:
    atomic_write_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf8'))


def atomic_write_jsonl(path: Path, rows: list[dict]) -> None:
    body = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows).encode('utf8')
    atomic_write_bytes(path, body)


def append_jsonl_locked(out_dir: Path, path: Path, rows: list[dict]) -> int:
    if not rows:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows).encode('utf8')
    with store_lock(out_dir):
        with path.open('ab') as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
    return len(rows)


def claims_path(out_dir: Path, school: str) -> Path:
    return out_dir / 'claims' / f'{school}.jsonl'


def links_path(out_dir: Path) -> Path:
    return out_dir / 'discovered-links.jsonl'


def verifications_path(out_dir: Path) -> Path:
    return out_dir / 'verifications.jsonl'


def append_verifications(out_dir: Path, rows: list[dict]) -> int:
    for r in rows:
        if r.get('verdict') not in VERIFICATION_VERDICTS:
            raise ValueError(f"Invalid verification verdict: {r.get('verdict')}")
    return append_jsonl_locked(out_dir, verifications_path(out_dir), [redact_contacts(r) for r in rows])


def load_verifications(out_dir: Path) -> dict[str, dict]:
    """Return latest verification record per claim_id."""
    out: dict[str, dict] = {}
    path = verifications_path(out_dir)
    if not path.exists():
        return out
    with path.open(encoding='utf8') as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                out[rec['claim_id']] = rec
    return out


# ---------------------------------------------------------------------------
# Claim and link builders

def claim_id(claim: dict) -> str:
    """Deterministic fingerprint for idempotency & explicit superseding."""
    key = (
        claim.get('person_id', ''),
        claim.get('step', ''),
        claim.get('kind', ''),
        claim.get('source_type', ''),
        canonical_url(claim.get('url', '')),
        claim.get('degree_type', ''),
        fold(claim.get('raw_institution') or ''),
        str(claim.get('year') or ''),
        claim.get('reason', ''),
        ','.join(sorted(claim.get('supersedes') or [])),
    )
    return 'clm_' + hashlib.sha256('|'.join(key).encode('utf8')).hexdigest()[:16]


def doctorate_claim(
    *,
    person_id: str,
    step: str,
    source_type: str,
    url: str,
    observed_at: str,
    degree_type: str,
    raw_institution: str,
    year: int | None,
    field: str | None,
    verbatim_quote: str,
    extraction_method: str,
    final_url: str | None = None,
    http_status: int | None = None,
    response_sha256: str | None = None,
    capture_sha256: str | None = None,
    first_faculty_year: int | None = None,
    supersedes: list[str] | None = None,
) -> dict:
    rec = {
        'person_id': person_id,
        'step': step,
        'kind': 'doctorate',
        'source_type': source_type,
        'url': url,
        'final_url': final_url,
        'http_status': http_status,
        'response_sha256': response_sha256,
        'capture_sha256': capture_sha256,
        'observed_at': observed_at,
        'degree_type': canonical_degree_type(degree_type),
        'raw_institution': raw_institution,
        'year': year,
        'field': field,
        'verbatim_quote': verbatim_quote,
        'extraction_method': extraction_method,
        'first_faculty_year': first_faculty_year,
        'reason': '',
    }
    if supersedes:
        rec['supersedes'] = list(supersedes)
    rec['claim_id'] = claim_id(rec)
    return rec


def status_claim(
    *,
    person_id: str,
    step: str,
    kind: str,
    source_type: str,
    url: str,
    observed_at: str,
    reason: str,
    final_url: str | None = None,
    http_status: int | None = None,
    response_sha256: str | None = None,
    capture_sha256: str | None = None,
    first_faculty_year: int | None = None,
    retryable: bool = False,
    attempted_urls: list[str] | None = None,
    attempted_orcids: list[str] | None = None,
    supersedes: list[str] | None = None,
    verbatim_quote: str = '',
) -> dict:
    if kind not in CLAIM_KINDS:
        raise ValueError(f'Invalid claim kind: {kind}')
    rec = {
        'person_id': person_id,
        'step': step,
        'kind': kind,
        'source_type': source_type,
        'url': url,
        'final_url': final_url,
        'http_status': http_status,
        'response_sha256': response_sha256,
        'capture_sha256': capture_sha256,
        'observed_at': observed_at,
        'reason': reason,
        'retryable': bool(retryable),
        'first_faculty_year': first_faculty_year,
        'verbatim_quote': verbatim_quote,
    }
    if attempted_urls:
        rec['attempted_urls'] = list(attempted_urls)
    if attempted_orcids:
        rec['attempted_orcids'] = list(attempted_orcids)
    if supersedes:
        rec['supersedes'] = list(supersedes)
    rec['claim_id'] = claim_id(rec)
    return rec


def link_record(
    *,
    person_id: str,
    step: str,
    source_url: str,
    orcids: list[str] | None = None,
    cv_urls: list[str] | None = None,
    personal_site_urls: list[str] | None = None,
    official_profile_urls: list[str] | None = None,
) -> dict:
    return {
        'person_id': person_id,
        'step': step,
        'source_url': source_url,
        'observed_at': utc_now(),
        'orcids': list(dict.fromkeys(orcids or [])),
        'cv_urls': list(dict.fromkeys(cv_urls or [])),
        'personal_site_urls': list(dict.fromkeys(personal_site_urls or [])),
        'official_profile_urls': list(dict.fromkeys(official_profile_urls or [])),
    }


def append_claims(out_dir: Path, school: str, claims: list[dict], existing_ids: set[str] | None = None) -> int:
    if not claims:
        return 0
    fresh = []
    seen = existing_ids if existing_ids is not None else set()
    for c in claims:
        if c.get('kind') not in CLAIM_KINDS:
            raise ValueError(f"Invalid claim kind: {c.get('kind')}")
        cid = c.get('claim_id') or claim_id(c)
        c['claim_id'] = cid
        if existing_ids is not None and cid in seen:
            continue
        seen.add(cid)
        fresh.append(stored_claim(c))
    return append_jsonl_locked(out_dir, claims_path(out_dir, school), fresh)


def claim_ids(claims_by_person: dict[str, list[dict]]) -> set[str]:
    return {c['claim_id'] for claims in claims_by_person.values() for c in claims}


def load_claims(out_dir: Path, schools: set[str] | None = None) -> dict[str, list[dict]]:
    by_person: dict[str, list[dict]] = defaultdict(list)
    claims_dir = out_dir / 'claims'
    if not claims_dir.exists():
        return by_person
    for path in sorted(claims_dir.glob('*.jsonl')):
        if schools is not None and path.stem not in schools:
            continue
        with path.open(encoding='utf8') as f:
            for line in f:
                if line.strip():
                    c = json.loads(line)
                    by_person[c['person_id']].append(c)
    return by_person


def append_links(out_dir: Path, records: list[dict]) -> int:
    non_empty = [
        r for r in records
        if r.get('orcids') or r.get('cv_urls') or r.get('personal_site_urls') or r.get('official_profile_urls')
    ]
    return append_jsonl_locked(out_dir, links_path(out_dir), non_empty)


def load_links(out_dir: Path) -> dict[str, dict]:
    merged: dict[str, dict] = {}
    path = links_path(out_dir)
    if not path.exists():
        return merged
    with path.open(encoding='utf8') as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            entry = merged.setdefault(rec['person_id'], {
                'orcids': [], 'cv_urls': [], 'personal_site_urls': [], 'official_profile_urls': [],
            })
            for k in ('orcids', 'cv_urls', 'personal_site_urls', 'official_profile_urls'):
                for v in rec.get(k) or []:
                    if v and v not in entry[k]:
                        entry[k].append(v)
    return merged


def load_leads(out_dir: Path, schools: set[str] | None = None) -> list[dict]:
    path = out_dir / 'leads.jsonl'
    rows = []
    with path.open(encoding='utf8') as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            if schools is None or r['school'] in schools:
                rows.append(r)
    return rows


# ---------------------------------------------------------------------------
# Lazy, collision-safe, read-only institution normalizer

class InstitutionNormalizer:
    """Lazy read-only exact lookup: affiliation-map.csv (manual only) + phd-institution-aliases.csv.

    Any folded key mapping to >1 distinct canonical OpenAlex institution_id is
    quarantined as ambiguous and returns None unless disambiguated in aliases.
    """

    def __init__(
        self,
        affil_map_path: Path = DEFAULT_AFFIL_MAP,
        aliases_path: Path = DEFAULT_ALIASES,
    ) -> None:
        self._affil_map_path = affil_map_path
        self._aliases_path = aliases_path
        self._loaded = False
        self._map: dict[str, dict | None] = {}
        self._aliases: dict[str, dict | None] = {}
        self.ambiguous_collisions: int = 0

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        raw_ids: dict[str, set[str]] = defaultdict(set)
        first_rec: dict[str, dict] = {}
        if self._affil_map_path.exists():
            with self._affil_map_path.open(newline='', encoding='utf8') as f:
                for row in csv.DictReader(f):
                    if row.get('status') != 'manual':
                        continue
                    inst_id = canonical_inst_id(row.get('institution_id') or '')
                    if not inst_id or '|' in inst_id:
                        continue
                    name = (row.get('institution_name') or '').strip()
                    cc = (row.get('country_code') or '').strip()
                    rec = {
                        'institution_id': inst_id,
                        'institution_name': name,
                        'country_code': cc,
                        'match_source': 'affiliation-map:manual',
                    }
                    for key_text in ((row.get('raw_affiliation') or '').strip(), name):
                        fk = fold(key_text)
                        if not fk or fk in AMBIGUOUS_RAW_NAMES:
                            continue
                        raw_ids[fk].add(inst_id)
                        first_rec.setdefault(fk, rec)
        for fk, ids in raw_ids.items():
            if len(ids) == 1:
                self._map[fk] = first_rec[fk]
            else:
                self._map[fk] = None  # Quarantine multi-ID collisions as ambiguous.
                self.ambiguous_collisions += 1

        if self._aliases_path.exists():
            with self._aliases_path.open(newline='', encoding='utf8') as f:
                for row in csv.DictReader(f):
                    raw = (row.get('raw_name') or '').strip()
                    inst_id = canonical_inst_id(row.get('institution_id') or '')
                    status = (row.get('status') or 'verified').strip()
                    fk = fold(raw)
                    if not fk:
                        continue
                    if status == 'ambiguous':
                        self._aliases[fk] = None
                    elif inst_id:
                        self._aliases[fk] = {
                            'institution_id': inst_id,
                            'institution_name': (row.get('institution_name') or '').strip(),
                            'country_code': (row.get('country_code') or '').strip(),
                            'match_source': 'phd-institution-aliases',
                        }

    def resolve(self, raw_institution: str | None) -> dict | None:
        if not raw_institution:
            return None
        fk = fold(raw_institution)
        if not fk:
            return None
        self._ensure_loaded()
        if fk in self._aliases:
            val = self._aliases[fk]
            return dict(val) if val else None
        if fk in AMBIGUOUS_RAW_NAMES:
            return None
        if fk in self._map:
            val = self._map[fk]
            return dict(val) if val else None
        if fk.startswith('the ') and fk[4:] in self._map and fk[4:] not in AMBIGUOUS_RAW_NAMES:
            val = self._map[fk[4:]]
            return dict(val) if val else None
        return None


# ---------------------------------------------------------------------------
# Pure deterministic reducer

def _pending_side_links(lead: dict, extra_links: dict | None, attempted_orcids: set[str], attempted_urls: set[str]) -> dict:
    orcids = list(dict.fromkeys(
        ([lead['orcid']] if lead.get('orcid') else []) + ((extra_links or {}).get('orcids') or [])
    ))
    cv_urls = list((extra_links or {}).get('cv_urls') or [])
    site_urls = list((extra_links or {}).get('personal_site_urls') or [])
    return {
        'orcids': [o for o in orcids if o not in attempted_orcids],
        'cv_urls': [u for u in cv_urls if canonical_url(u) not in attempted_urls],
        'personal_site_urls': [u for u in site_urls if canonical_url(u) not in attempted_urls],
    }


def _pending_official_urls(lead: dict, extra_links: dict | None, attempted_urls: set[str]) -> list[str]:
    urls = [c['url'] for c in lead.get('candidates') or []] + list((extra_links or {}).get('official_profile_urls') or [])
    return [u for u in dict.fromkeys(urls) if canonical_url(u) not in attempted_urls]


def _has_conflict(resolved_docs: list[dict]) -> bool:
    """All-pairs check: two distinct institutions for same degree type with <=1y gap or missing year."""
    by_deg: dict[str, list[dict]] = defaultdict(list)
    for d in resolved_docs:
        by_deg[d['degree_type']].append(d)
    for docs in by_deg.values():
        for i in range(len(docs)):
            for j in range(i + 1, len(docs)):
                a, b = docs[i], docs[j]
                if a['institution_id'] == b['institution_id']:
                    continue
                if a['year'] is None or b['year'] is None or abs(a['year'] - b['year']) <= 1:
                    return True
    return False


def _merge_repeats(doctorates: list[dict]) -> list[dict]:
    """Keep the best-reviewed record of each degree, dropping undated copies of a dated one."""
    def degree(d: dict) -> tuple:
        return d['degree_type'], d['institution_id'] or fold(d['raw_institution'] or '')

    dated = {degree(d) for d in doctorates if d['year']}
    best: dict[tuple, dict] = {}
    for d in doctorates:
        if not d['year'] and degree(d) in dated:
            continue
        key = (*degree(d), d['year'])
        if key not in best or VERDICT_RANK.get(d['verification'], 0) > VERDICT_RANK.get(best[key]['verification'], 0):
            best[key] = d
    return list(best.values())


def reduce_person(
    lead: dict,
    person_claims: list[dict],
    normalizer: InstitutionNormalizer,
    extra_links: dict | None = None,
    verifications: dict[str, dict] | None = None,
) -> dict:
    # 1. Remove any claims explicitly superseded by later claims.
    superseded_ids: set[str] = set()
    for c in person_claims:
        for sid in c.get('supersedes') or []:
            superseded_ids.add(sid)
    active = [c for c in person_claims if c.get('claim_id') not in superseded_ids]

    doc_claims = [c for c in active if c.get('kind') == 'doctorate']
    in_prog = [c for c in active if c.get('kind') == 'in_progress']
    no_doc = [c for c in active if c.get('kind') == 'no_doctorate_confirmed']
    not_stated = [c for c in active if c.get('kind') == 'not_stated']
    blocked = [c for c in active if c.get('kind') == 'source_blocked']

    steps_attempted = {c.get('step') for c in person_claims if c.get('step')}
    first_fac_years = sorted({int(c['first_faculty_year']) for c in active if c.get('first_faculty_year')})

    # Track permanently attempted URLs / ORCIDs (retryable failures stay eligible!).
    attempted_urls: set[str] = set()
    attempted_orcids: set[str] = set()
    for c in person_claims:
        if c.get('retryable') or c.get('reason') in RETRYABLE_REASONS:
            continue
        if c.get('step') == 'search' and c.get('source_type') == 'wikidata':
            continue
        for u in c.get('attempted_urls') or []:
            attempted_urls.add(canonical_url(u))
        for o in c.get('attempted_orcids') or []:
            attempted_orcids.add(o)
        if c.get('step') in ('profile', 'links', 'search') and c.get('url'):
            if c.get('source_type') != 'orcid_api':
                attempted_urls.add(canonical_url(c['url']))
            if c.get('final_url'):
                attempted_urls.add(canonical_url(c['final_url']))

    wikidata_attempted = any(
        c.get('step') == 'search' and c.get('source_type') == 'wikidata' and not c.get('retryable')
        for c in person_claims
    )

    # 2. Normalize doctorates (manual_verified authority overrides lower-rank conflicting claims).
    has_manual = any(c.get('source_type') == 'manual_verified' for c in doc_claims)
    ranked_doc_claims = [c for c in doc_claims if not has_manual or c.get('source_type') == 'manual_verified']
    doctorates: list[dict] = []
    for c in sorted(ranked_doc_claims, key=lambda x: -SOURCE_RANK.get(x.get('source_type', ''), 1)):
        raw_inst = c.get('raw_institution')
        norm = normalizer.resolve(raw_inst)
        cid = c.get('claim_id')
        ver = (verifications or {}).get(cid) if cid else None
        rec = {
            'claim_id': cid,
            'degree_type': c.get('degree_type') or 'PhD',
            'raw_institution': raw_inst,
            'institution_id': norm['institution_id'] if norm else None,
            'institution_name': norm['institution_name'] if norm else None,
            'country_code': norm['country_code'] if norm else None,
            'match_source': norm['match_source'] if norm else None,
            'year': c.get('year'),
            'field': c.get('field'),
            'source_type': c.get('source_type'),
            'step': c.get('step'),
            'url': c.get('url'),
            'verbatim_quote': c.get('verbatim_quote'),
            'verification': ver['verdict'] if ver else 'unverified',
        }
        doctorates.append(rec)
    doctorates = _merge_repeats(doctorates)

    resolved_docs = [d for d in doctorates if d['institution_id']]
    pending_side = _pending_side_links(lead, extra_links, attempted_orcids, attempted_urls)
    pending_official = _pending_official_urls(lead, extra_links, attempted_urls)
    has_pending_side = any(pending_side.values())

    # 3. Single state decision.
    if _has_conflict(resolved_docs):
        state, next_step = 'conflict', 'review_conflict'
    elif resolved_docs:
        state, next_step = 'resolved', 'done'
    elif doctorates:
        state, next_step = 'found_unnormalized', 'review_alias'
    elif no_doc:
        state, next_step = 'no_doctorate_confirmed', 'done'
    elif in_prog:
        state, next_step = 'in_progress', 'done'
    elif lead.get('api') and 'api' not in steps_attempted:
        state, next_step = 'pending', 'api'
    elif pending_official and not lead.get('browser_dom_school'):
        state = 'pending' if not (not_stated or blocked) else ('not_stated' if not_stated else 'source_blocked')
        next_step = 'profile'
    elif has_pending_side:
        state = 'not_stated' if not_stated else ('source_blocked' if blocked else 'pending')
        next_step = 'links'
    elif blocked and not not_stated:
        state, next_step = 'source_blocked', 'search'
    elif not_stated:
        state, next_step = 'not_stated', 'search'
    else:
        state, next_step = 'needs_discovery', 'search'

    return {
        'person_id': lead['person_id'],
        'school': lead['school'],
        'school_name': lead.get('school_name') or lead['school'],
        'institution_id': lead['institution_id'],
        'clean_name': lead['clean_name'],
        'appointment_category': lead['appointment_category'],
        'current_state': lead['current_state'],
        'rank_observed': lead['rank_observed'],
        'state': state,
        'next_step': next_step,
        'doctorates': doctorates,
        'first_faculty_year': first_fac_years[0] if first_fac_years else None,
        'pending_official_urls': pending_official if not lead.get('browser_dom_school') else [],
        'pending_side_links': pending_side,
        'wikidata_attempted': wikidata_attempted,
        'steps_attempted': sorted(steps_attempted),
        'claim_count': len(person_claims),
    }


def build_state(
    out_dir: Path = DEFAULT_OUT_DIR,
    affil_map_path: Path = DEFAULT_AFFIL_MAP,
    aliases_path: Path = DEFAULT_ALIASES,
    schools: set[str] | None = None,
    write: bool = False,
) -> dict:
    leads = load_leads(out_dir, schools=schools)
    claims = load_claims(out_dir, schools=schools)
    links = load_links(out_dir)
    verifications = load_verifications(out_dir)
    normalizer = InstitutionNormalizer(affil_map_path, aliases_path)

    reduced = [
        reduce_person(lead, claims.get(lead['person_id'], []), normalizer, links.get(lead['person_id']), verifications)
        for lead in leads
    ]
    ver_counts: Counter = Counter()
    for r in reduced:
        for d in r['doctorates']:
            ver_counts[d['verification']] += 1
    state_counts = Counter(r['state'] for r in reduced)
    next_counts = Counter(r['next_step'] for r in reduced)
    unmatched: Counter = Counter()
    for r in reduced:
        for d in r['doctorates']:
            if not d['institution_id'] and d['raw_institution']:
                unmatched[d['raw_institution']] += 1

    if write:
        atomic_write_jsonl(out_dir / 'state.jsonl', reduced)
        unmatched_path = out_dir / 'unmatched-institutions.csv'
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator='\n')
        w.writerow(['raw_name', 'count', 'folded'])
        for raw, cnt in unmatched.most_common():
            w.writerow([raw, cnt, fold(raw)])
        atomic_write_bytes(unmatched_path, buf.getvalue().encode('utf8'))

    return {
        'total': len(reduced),
        'states': dict(state_counts),
        'next_steps': dict(next_counts),
        'verifications': dict(ver_counts),
        'ambiguous_manual_keys_quarantined': normalizer.ambiguous_collisions,
        'unmatched_unique': len(unmatched),
        'unmatched_top': unmatched.most_common(25),
        'reduced': reduced,
    }
