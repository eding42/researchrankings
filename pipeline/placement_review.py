#!/usr/bin/env python3
"""Exchange PhD origins work with people and agents: export what is open, import what they found.

Exports are scratch files under .tmp/placement/. Imports validate every row before writing any.
Stdlib only (Python 3.11+).
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

import placement_collect as pc
import placement_extract as px
import placement_http as phttp
import placement_store as ps

WORK_DIR = Path(__file__).resolve().parents[1] / '.tmp' / 'placement'
REQUIRED_CLAIM_FIELDS = ('person_id', 'kind', 'source_type', 'url', 'observed_at', 'verbatim_quote')
QUEUE_ORDER = ('needs_browser', 'source_blocked', 'nothing_found', 'no_profile_url')


def _read_rows(path: Path):
    with path.open(encoding='utf8') as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                yield number, json.loads(line)


def export_queue(out_dir: Path = ps.DEFAULT_OUT_DIR, work_dir: Path = WORK_DIR, schools: set[str] | None = None) -> dict:
    """List people whose doctorate the automatic collectors could not find."""
    selected, _ = pc.select_for_step(out_dir, 'search', schools=schools)
    links = ps.load_links(out_dir)
    rows = []
    for lead, reduced in selected:
        if lead.get('browser_dom_school'):
            group = 'needs_browser'
        elif not lead.get('candidates') and not lead.get('api'):
            group = 'no_profile_url'
        else:
            group = 'source_blocked' if reduced['state'] == 'source_blocked' else 'nothing_found'
        rows.append({
            **{k: lead.get(k) for k in ('person_id', 'school', 'school_name', 'clean_name', 'search_name',
                                        'appointment_category', 'rank_observed', 'scholar_url', 'orcid')},
            'group': group,
            'steps_attempted': reduced['steps_attempted'],
            'candidate_urls': [c['url'] for c in lead.get('candidates') or []],
            'discovered_links': links.get(lead['person_id'], {}),
        })
    rows.sort(key=lambda r: (QUEUE_ORDER.index(r['group']), r['school'], r['clean_name'].lower()))
    path = work_dir / 'queue.jsonl'
    ps.atomic_write_jsonl(path, rows)
    return {'total': len(rows), 'groups': dict(Counter(r['group'] for r in rows)), 'file': str(path)}


def import_html(html_dir: Path, out_dir: Path = ps.DEFAULT_OUT_DIR, schools: set[str] | None = None) -> dict:
    """Read browser captures named <person_id>.html, each with an optional .meta.json (url, observed_at)."""
    leads = {r['person_id']: r for r in ps.load_leads(out_dir, schools=schools)}
    seen_ids = ps.claim_ids(ps.load_claims(out_dir, schools=schools))
    kinds: Counter = Counter()
    processed = mismatched = claims_written = links_written = 0
    for path in sorted(html_dir.glob('*.html')):
        lead = leads.get(path.stem)
        if not lead:
            continue
        processed += 1
        body = path.read_bytes()
        meta_path = path.with_suffix('.meta.json')
        meta = json.loads(meta_path.read_text(encoding='utf8')) if meta_path.exists() else {}
        source = {
            'person_id': lead['person_id'], 'step': 'search', 'source_type': 'browser_capture',
            'url': meta.get('url') or next((c['url'] for c in lead.get('candidates') or []), ''),
            'capture_sha256': phttp.sha256_bytes(body), 'observed_at': meta.get('observed_at') or phttp.utc_now(),
        }
        text, side = px.parse_html(body, source['url'] or None)
        links = []
        if not px.surname_present(lead['clean_name'], text):
            mismatched += 1
            claims = [ps.status_claim(kind='source_blocked', reason='surname_mismatch', **source)]
        else:
            if any(side.values()):
                links = [ps.link_record(person_id=lead['person_id'], step='search', source_url=source['url'], **side)]
            docs = px.extract_doctorates_from_text(
                text, person_name=lead['clean_name'], employer_name=lead.get('school_name') or lead['school'])
            first_year = px.extract_first_faculty_year(text)
            claims = [ps.doctorate_claim(**d, first_faculty_year=first_year, **source) for d in docs] or [
                ps.status_claim(kind='not_stated', reason='no_doctorate_in_browser_capture', first_faculty_year=first_year, **source)]
        claims_written += ps.append_claims(out_dir, lead['school'], claims, existing_ids=seen_ids)
        links_written += ps.append_links(out_dir, links)
        kinds.update(c['kind'] for c in claims)
    return {'processed': processed, 'skipped_surname_mismatch': mismatched, 'claims_written': claims_written,
            'links_written': links_written, 'claims_by_kind': dict(kinds)}


def import_claims(input_path: Path, out_dir: Path = ps.DEFAULT_OUT_DIR) -> dict:
    """Add researched claims. Doctorates need an institution and quote; every claim needs a source hash."""
    leads = {r['person_id']: r for r in ps.load_leads(out_dir)}
    seen_ids = ps.claim_ids(ps.load_claims(out_dir))
    by_school: dict[str, list[dict]] = {}
    for line, row in _read_rows(input_path):
        missing = [k for k in REQUIRED_CLAIM_FIELDS if k not in row]
        if missing:
            raise ValueError(f'Line {line}: missing required fields {missing}')
        if row['person_id'] not in leads:
            raise ValueError(f"Line {line}: unknown person_id {row['person_id']}")
        if row['kind'] not in ps.CLAIM_KINDS:
            raise ValueError(f"Line {line}: invalid kind {row['kind']}")
        if row['kind'] == 'doctorate':
            if not row.get('raw_institution') or not row['verbatim_quote'].strip():
                raise ValueError(f'Line {line}: a doctorate needs raw_institution and verbatim_quote')
            row['degree_type'] = px.canonical_degree_type(row.get('degree_type') or 'PhD')
        if not (row.get('response_sha256') or row.get('capture_sha256')):
            raise ValueError(f'Line {line}: response_sha256 or capture_sha256 is required')
        row.setdefault('step', 'search')
        row['claim_id'] = ps.claim_id(row)
        ps.stored_claim(row)  # Rejects unknown fields before anything is written.
        by_school.setdefault(leads[row['person_id']]['school'], []).append(row)
    written = sum(ps.append_claims(out_dir, school, rows, existing_ids=seen_ids) for school, rows in sorted(by_school.items()))
    return {'claims_written': written, 'schools': sorted(by_school)}


def export_review(out_dir: Path = ps.DEFAULT_OUT_DIR, work_dir: Path = WORK_DIR,
                  schools: set[str] | None = None, include_reviewed: bool = False) -> dict:
    """Write each school's current doctorate claims that have no verdict yet."""
    verdicts = ps.load_verifications(out_dir)
    claims_by_person = ps.load_claims(out_dir, schools=schools)
    by_school: dict[str, list[dict]] = {}
    for lead in ps.load_leads(out_dir, schools=schools):
        claims = claims_by_person.get(lead['person_id'], [])
        superseded = {old for c in claims for old in c.get('supersedes') or []}
        for claim in claims:
            if claim['kind'] != 'doctorate' or claim['claim_id'] in superseded:
                continue
            if claim['claim_id'] in verdicts and not include_reviewed:
                continue
            by_school.setdefault(lead['school'], []).append({
                **{k: lead.get(k) for k in ('person_id', 'school', 'school_name', 'clean_name')},
                **{k: claim.get(k) for k in ('claim_id', 'source_type', 'degree_type', 'raw_institution',
                                             'year', 'field', 'url', 'verbatim_quote')},
            })
    files = []
    for school, rows in sorted(by_school.items()):
        path = work_dir / 'review' / f'{school}.jsonl'
        ps.atomic_write_jsonl(path, sorted(rows, key=lambda r: (r['clean_name'].lower(), r['claim_id'])))
        files.append({'school': school, 'claims': len(rows), 'file': str(path)})
    return {'total_claims': sum(f['claims'] for f in files), 'schools': files}


def _claim_after_verdict(original: dict, verdict: str, note: str, corrected: dict | None, line: int) -> dict | None:
    """Return the claim that replaces a rejected or corrected one, or None when it stands."""
    if verdict not in ('wrong_person', 'not_a_degree', 'wrong_institution', 'wrong_year'):
        return None
    common = {
        'person_id': original['person_id'], 'step': 'review', 'source_type': 'llm_audit',
        'url': original.get('url') or '', 'observed_at': phttp.utc_now(), 'supersedes': [original['claim_id']],
    }
    if verdict in ('wrong_institution', 'wrong_year') and isinstance(corrected, dict):
        merged = {**original, **corrected}
        quote = str(corrected.get('verbatim_quote') or original.get('verbatim_quote') or '').strip()
        institution = corrected.get('raw_institution') or original.get('raw_institution')
        if not institution or not quote:
            raise ValueError(f'Line {line}: a correction needs raw_institution and verbatim_quote')
        return ps.doctorate_claim(
            degree_type=merged.get('degree_type') or 'PhD', raw_institution=institution, year=merged.get('year'),
            field=merged.get('field'), verbatim_quote=quote, extraction_method='review_correction',
            response_sha256=original.get('response_sha256'), capture_sha256=original.get('capture_sha256'),
            first_faculty_year=original.get('first_faculty_year'), **common,
        )
    if verdict == 'wrong_year':
        return None
    return ps.status_claim(kind='supersede', reason=f'llm_rejected:{verdict}', verbatim_quote=note, **common)


def import_review(input_path: Path, out_dir: Path = ps.DEFAULT_OUT_DIR, reviewer: str | None = None, method: str | None = None) -> dict:
    """Record verdicts, and supersede the claims they reject or correct.

    Every verdict must name its reviewer; there is no default, so results are never credited to the wrong one.
    """
    leads = {r['person_id']: r for r in ps.load_leads(out_dir)}
    claims_by_person = ps.load_claims(out_dir)
    by_id = {c['claim_id']: c for claims in claims_by_person.values() for c in claims}
    verdicts: list[dict] = []
    replacements: dict[str, list[dict]] = {}
    for line, row in _read_rows(input_path):
        original = by_id.get(row.get('claim_id'))
        if not original:
            raise ValueError(f"Line {line}: unknown claim_id {row.get('claim_id')}")
        verdict = row.get('verdict')
        if verdict not in ps.VERIFICATION_VERDICTS:
            raise ValueError(f'Line {line}: invalid verdict {verdict}')
        named = row.get('reviewer') or reviewer
        if not named:
            raise ValueError(f'Line {line}: missing reviewer')
        note = str(row.get('note') or '').strip()
        school = leads[original['person_id']]['school']
        verdicts.append({
            'claim_id': original['claim_id'], 'person_id': original['person_id'], 'school': school,
            'verdict': verdict, 'note': note, 'reviewer': named, 'method': row.get('method') or method or 'single',
            'verified_at': row.get('verified_at') or phttp.utc_now(),
        })
        replacement = _claim_after_verdict(original, verdict, note, row.get('corrected'), line)
        if replacement:
            replacements.setdefault(school, []).append(replacement)
    seen_ids = set(by_id)
    return {
        'verifications_written': ps.append_verifications(out_dir, verdicts),
        'superseding_claims_written': sum(
            ps.append_claims(out_dir, school, claims, existing_ids=seen_ids) for school, claims in sorted(replacements.items())),
        'verdicts': dict(Counter(v['verdict'] for v in verdicts)),
    }
