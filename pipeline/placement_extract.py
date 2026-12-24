#!/usr/bin/env python3
"""Read doctorates, side links and ORCID IDs out of web pages and PDF CVs.

Stdlib only (Python 3.11+); PDFs also need the `pdftotext` command.
"""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
import urllib.parse

from placement_http import compact

SKIP_TAGS = frozenset({'script', 'style', 'noscript', 'svg', 'iframe'})
BLOCK_TAGS = frozenset({
    'p', 'div', 'section', 'article', 'main', 'header', 'footer', 'aside', 'nav',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'ul', 'ol', 'dl', 'dt', 'dd',
    'tr', 'br', 'hr', 'table', 'blockquote', 'pre',
})
CELL_TAGS = frozenset({'td', 'th'})
MULTI_NL_RE = re.compile(r'\n{3,}')
MULTI_WS_RE = re.compile(r'[ \t\r\f\v]+')

ORCID_RAW_RE = re.compile(r'\b(\d{4}-\d{4}-\d{4}-\d{3}[\dX])\b', re.I)
TERMINAL_DEGREES = (
    r'Ph\.?\s*D\.?|D\.?\s*Phil\.?|Sc\.?\s*D\.?|D\.?\s*Sc\.?|D\.?\s*Eng\.?|'
    r'Dr\.?\s*-?\s*Ing\.?|Ed\.?\s*D\.?|Doctor\s+of\s+Philosophy|'
    r'Doctor\s+of\s+Science|Doctor\s+of\s+Engineering'
)
DEGREE_RE = re.compile(rf'(?<![A-Za-z])(?:{TERMINAL_DEGREES})(?![A-Za-z])', re.I)
YEAR_RE = re.compile(r'\b(19[4-9]\d|20[0-3]\d)\b')

# Note: bare "School" and "College" intentionally excluded so departments do not match.
INST_WORD_RE = re.compile(
    r'\b(?:'
    r'University|Univ\.?|Institute\s+of\s+Technology|Polytechnic|MIT|Caltech|ETH|EPFL|CMU|'
    r'UCLA|UCSD|UCSB|UCSF|UCSC|UCR|UCI|UC\s+[A-Z][a-z]+|UIUC|UIC|UMBC|UT\s+[A-Z][a-z]+|'
    r'NYU|USC|PSU|OSU|MSU|ASU|VT|Georgia\s+Tech|Virginia\s+Tech|Texas\s+A&M|'
    r'Cornell|Stanford|Harvard|Princeton|Yale|Columbia|Brown|Dartmouth|Duke|'
    r'Northwestern|Vanderbilt|Rice|Purdue|Clemson|Lehigh|Rensselaer|RPI|Stevens|'
    r'Carnegie\s+Mellon|Johns\s+Hopkins|Tsinghua|Peking|Technion|KAIST|POSTECH|'
    r'NTU|NUS|IIT\s+[A-Z][a-z]+|IISc|TU\s+[A-Z][a-z]+|RWTH|KTH|CNRS|INRIA|'
    r'Imperial\s+College|Boston\s+College|Dartmouth\s+College|College\s+of\s+William|'
    r'Oxford|Cambridge|McGill|Waterloo|Toronto|Sorbonne|Sup[eé]lec|CentraleSup[eé]lec|'
    r'Delft|Eindhoven|Leuven|Chalmers|Politecnico|Scuola|Max\s+Planck|Weizmann|'
    r'Hebrew\s+Univ|Seoul\s+National|Tokyo\s+Tech|Kyoto|Osaka|Tohoku|Fudan|Zhejiang|'
    r'SJTU|USTC|Nanjing|HKUST|CUHK|HKU|National\s+Taiwan|Academia\s+Sinica|'
    r'École|Ecole|Universität|Universitat|Université|Universite|Università|Universita|'
    r'Universidad|Universidade|Høgskole|Skoltech|Sabanc[ıi]|Bilkent|Ko[çc]|Boğaziçi|'
    r'Sharif|Amirkabir|Aalto|DTU|Institute\s+of\s+Science|Inst\.?\s+of\s+Tech'
    r')\b',
    re.I,
)
# Only multi-campus systems may absorb a comma-separated campus qualifier.
MULTICAMPUS_RE = re.compile(
    r'^(?:the\s+)?(?:'
    r'university\s+of\s+(?:california|illinois|texas|maryland|wisconsin|massachusetts|'
    r'north\s+carolina|michigan|minnesota|missouri|colorado|nebraska|nevada|tennessee|'
    r'florida|washington|alabama|arizona|georgia|arkansas|connecticut|houston)|'
    r'california\s+state\s+university|state\s+university\s+of\s+new\s+york|'
    r'pennsylvania\s+state|penn\s+state|purdue\s+university|rutgers|'
    r'washington\s+university|indian\s+institute\s+of\s+technology|iit|'
    r'university\s+of\s+london|university\s+of\s+paris'
    r')$',
    re.I,
)
CAMPUS_TOKENS_RE = re.compile(
    r'^(?:Berkeley|Los\s+Angeles|San\s+Diego|Santa\s+Barbara|Davis|Irvine|Santa\s+Cruz|'
    r'Riverside|Merced|San\s+Francisco|Urbana[- ]Champaign|Chicago|Springfield|'
    r'Austin|Dallas|Arlington|San\s+Antonio|El\s+Paso|College\s+Park|Baltimore\s+County|'
    r'Baltimore|Ann\s+Arbor|Dearborn|Flint|Madison|Milwaukee|Amherst|Lowell|Dartmouth|'
    r'Chapel\s+Hill|Charlotte|Raleigh|St\.?\s*Louis|West\s+Lafayette|Fort\s+Wayne|'
    r'Northwest|Twin\s+Cities|Duluth|University\s+Park|New\s+Brunswick|Newark|Camden|'
    r'Piscataway|Boulder|Colorado\s+Springs|Denver|Lincoln|Omaha|Reno|Las\s+Vegas|'
    r'Knoxville|Memphis|Chattanooga|Tucson|Gainesville|Orlando|Tampa|Miami|'
    r'Bombay|Mumbai|Delhi|Madras|Chennai|Kanpur|Kharagpur|Roorkee|Guwahati|'
    r'Hyderabad|Bangalore|Bengaluru|Palakkad|Indore|Bhubaneswar|Gandhinagar|Mandi|'
    r'Patna|Ropar|Jodhpur|Varanasi|Dhanbad|Tirupati|Jammu|Dharwad|Bhilai|Goa)$',
    re.I,
)
EDU_HEADING_RE = re.compile(
    r'^(?:education|academic\s+background|degrees?|training|education\s*(?:&|and)\s*training|'
    r'academic\s+credentials|qualifications|academic\s+degrees?)\s*:?\s*$',
    re.I,
)
SECTION_STOP_RE = re.compile(
    r'^(?:research|publications?|selected\s+publications?|teaching|courses?|biography|bio|'
    r'experience|appointments?|honors?|awards?|patents?|service|contact|news|projects?|'
    r'(?:former\s+|current\s+|graduated?\s+|past\s+)?students?|group|lab|grants?|funding|'
    r'alumni|phd\s+alumni|advisees?|mentees?|professional\s+activities|links?|affiliations?)\s*:?\s*$',
    re.I,
)
NOW_AT_STUDENT_RE = re.compile(r'\(\s*now\s+at\s+[^)]{2,80}\)', re.I)
NEWS_WELCOME_RE = re.compile(r'\b(?:welcomes?|congratulates?|announces?|mourns?|remembers?)\b', re.I)
FIRST_FACULTY_RE = re.compile(
    r'(?:joined|became|appointed)\s+[^.;]{0,80}?\bassistant\s+professor\b[^.;]{0,40}?\b(19[6-9]\d|20[0-3]\d)\b',
    re.I,
)
IN_PROGRESS_EDU_RE = re.compile(
    r'\b(?:ph\.?\s*d\.?\s*(?:expected|in\s+progress|candidate)|abd\b|expected\s+ph\.?\s*d\.?)\b',
    re.I,
)
ADVISING_NOISE_RE = re.compile(
    r'\b(?:ph\.?\s*d\.?|doctoral)\s+(?:students?|candidates?|fellows?|advisees?|advis[oe]rs?|'
    r'committees?|programs?|dissertations?|theses|thesis|research|work|positions?|openings?|'
    r'applicants?|graduates?|forums?|symposi\w+|workshops?|fellowships?|colloqui\w+|awards?|'
    r'prizes?|posters?|panels?|talks?|sessions?)\b',
    re.I,
)
DEGREE_VERB_RE = re.compile(
    r'\b(?:received|earned|obtained|completed|awarded|holds?|graduated|alumn\w*)\b',
    re.I,
)
ABBREV_DOT_RE = re.compile(
    r'\b(Ph|D|M|B|S|Sc|Ed|Dr|Prof|Jr|Sr|St|Mt|Univ|Inst|Dept|Eng|Phil|No|Vol|pp|vs|e\.g|i\.e)\.',
    re.I,
)
COUNTRY_SUFFIX_RE = re.compile(
    r',\s*(?:[A-Z]{2}|USA|U\.S\.A\.?|U\.S\.?|United\s+States|UK|U\.K\.?|Canada|China|India|'
    r'Germany|France|Switzerland|Japan|Korea|South\s+Korea|Taiwan|Singapore|Israel|Italy|'
    r'Spain|Netherlands|Sweden|Finland|Denmark|Norway|Australia|Belgium|Austria|Hong\s+Kong)\s*$',
    re.I,
)
NON_PERSONAL_HOSTS = ('google.com', 'linkedin.com', 'twitter.com', 'x.com', 'youtube.com', 'facebook.com', 'instagram.com')


def fold(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text or '')
    ascii_ish = ''.join(c for c in nfkd if not unicodedata.combining(c)).casefold()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', ascii_ish).split())


def valid_orcid(raw: str) -> bool:
    """Validate ISO 7064 MOD 11-2 checksum on a bare ORCID ID."""
    digits = raw.replace('-', '').upper()
    if len(digits) != 16 or not re.fullmatch(r'\d{15}[\dX]', digits):
        return False
    total = 0
    for ch in digits[:15]:
        total = (total + int(ch)) * 2
    rem = total % 11
    check = (12 - rem) % 11
    expected = 'X' if check == 10 else str(check)
    return digits[15] == expected


def extract_bare_orcid(value: str | None) -> str | None:
    """Extract and validate a bare `0000-0000-0000-000X` ORCID ID from URL or string."""
    if not value:
        return None
    m = ORCID_RAW_RE.search(str(value))
    if not m:
        return None
    oid = m.group(1).upper()
    return oid if valid_orcid(oid) else None


def canonical_degree_type(raw_deg: str) -> str:
    d = fold(raw_deg).replace(' ', '')
    if d in ('phd', 'dphil', 'doctorofphilosophy'):
        return 'PhD'
    if d in ('scd', 'dsc', 'doctorofscience'):
        return 'ScD'
    if d in ('deng', 'doctorofengineering'):
        return 'DEng'
    if d == 'dring':
        return 'Dr-Ing'
    if d == 'edd':
        return 'EdD'
    return compact(raw_deg)


def clean_raw_institution(raw: str) -> str:
    """Trim trailing years, `in <YEAR>`, country notes, and balance parentheses."""
    s = compact(raw)
    # Strip "in 2012", "(2012)", "[2012]", "in May, 2016", "(UK)", trailing year + punctuation.
    s = re.sub(r'\s*[\(\[]\s*(?:19|20)\d{2}[^\)\]]*[\)\]]', '', s)
    s = re.sub(r'\s*\(\s*(?:USA|U\.S\.A\.?|U\.S\.?|United\s+States|UK|U\.K\.?|Canada|China|India|Germany|France|Switzerland|Japan|Korea|South\s+Korea|Taiwan|Singapore|Israel|Italy|Spain|Netherlands|Sweden|Finland|Denmark|Norway|Australia|Belgium|Austria|Hong\s+Kong)\s*\)\s*$', '', s, flags=re.I)
    s = re.sub(r'[\s,;:\-–—]+(?:in\s+)?(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|Spring|Summer|Fall|Autumn|Winter)[\s,]+)?(?:19[4-9]\d|20[0-3]\d)\b.*$', '', s, flags=re.I)
    s = re.sub(r'\s+\bin\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|Spring|Summer|Fall|Autumn|Winter)\b.*$', '', s, flags=re.I)
    s = re.sub(r'\s+\bin\s+(?:electrical|computer|mechanical|physics|mathematics|bio\w*|materials?|aerospace|chemical|nuclear|applied|information|systems|engineering|science).*$', '', s, flags=re.I)
    s = re.sub(r'^(?:(?:(?:in|from|at|of)\b(?:\s+the\b)?|[,;:\-–—\s])+)', '', s, flags=re.I)
    s = COUNTRY_SUFFIX_RE.sub('', s)
    s = re.sub(r'[\s,;:\-–—]+(?:with\s+honors?|honors?|summa\s+cum\s+laude|magna\s+cum\s+laude|cum\s+laude|with\s+distinction|thesis|dissertation|advisor|adviser|supervisor|gpa)\b.*$', '', s, flags=re.I)
    s = s.strip(' ,;:.-–—')
    # Balance parentheses: drop trailing unbalanced "(" chunk or strip dangling parens.
    while '(' in s and s.count('(') > s.count(')'):
        idx = s.rfind('(')
        s = s[:idx].strip(' ,;:.-–—')
    while ')' in s and s.count(')') > s.count('('):
        s = s.replace(')', '', 1).strip(' ,;:.-–—')
    return compact(s).strip(' ,;:.')


def _extract_year(chunk: str) -> int | None:
    m = YEAR_RE.search(chunk)
    return int(m.group(1)) if m else None


def _extract_field(chunk: str) -> str | None:
    m = re.search(
        r'\bin\s+([A-Z][A-Za-z &/\-]{2,65}?)(?:\s*(?:,|;|\bfrom\b|\bat\b|\(\d{4}\)|\b(?:19|20)\d{2}\b|$))',
        chunk,
    )
    if m:
        val = compact(m.group(1)).strip(' ,;:.')
        if val and not INST_WORD_RE.search(val):
            return val
    return None


def _maybe_attach_campus(base: str, next_clause: str) -> str:
    if MULTICAMPUS_RE.match(base.strip()) and CAMPUS_TOKENS_RE.match(next_clause.strip()):
        return f'{base}, {next_clause}'
    return base


def _extract_institution_from_segment(segment: str) -> str | None:
    # Pattern A: "... from <Inst>" or "... at <Inst>"
    m_prep = re.search(r'\b(?:from|at)\s+(?:the\s+)?([^;\n]{3,120})', segment, re.I)
    if m_prep:
        parts = [compact(p) for p in m_prep.group(1).split(',') if compact(p)]
        if parts:
            base = clean_raw_institution(parts[0])
            if len(parts) >= 2:
                base = clean_raw_institution(_maybe_attach_campus(base, parts[1]))
            if base and INST_WORD_RE.search(base):
                return base

    # Pattern B: comma/pipe-split clauses (handles degree-before-inst, inst-before-degree, and HTML table rows).
    clauses = [compact(c) for c in re.split(r'[,\n|]+|\s+[-–—]\s+', segment) if compact(c)]
    for i, clause in enumerate(clauses):
        if DEGREE_RE.fullmatch(clause.strip(' .')) or re.match(r'^(?:19|20)\d{2}$', clause):
            continue
        if INST_WORD_RE.search(clause):
            # Strip inline degree tokens so comma-less "Ph.D. Stanford University" yields "Stanford University".
            without_deg = DEGREE_RE.sub('', clause).strip(' ,;:.')
            base = clean_raw_institution(without_deg if INST_WORD_RE.search(without_deg) else clause)
            if i + 1 < len(clauses):
                base = clean_raw_institution(_maybe_attach_campus(base, clauses[i + 1]))
            if base and INST_WORD_RE.search(base):
                return base
        # Handle comma-less "Ph.D. Stanford University" inside one clause.
        stripped = DEGREE_RE.sub('', clause).strip(' ,;:.')
        if stripped != clause and INST_WORD_RE.search(stripped):
            base = clean_raw_institution(stripped)
            if base and INST_WORD_RE.search(base):
                return base
    return None


def _split_sentences(region: str) -> list[str]:
    """Split on newlines and true sentence boundaries, protecting degree/title dots."""
    sentinel = '\u0000'
    protected = ABBREV_DOT_RE.sub(lambda m: m.group(1) + sentinel, region)
    # Also protect dotted acronyms like "Ph.D.", "M.S.", "B.S.", "D.Sc.", "U.S."
    protected = re.sub(r'\b([A-Za-z])\.([A-Za-z])\.', lambda m: m.group(1) + sentinel + m.group(2) + sentinel, protected)
    raw_parts = re.split(r'\n+|(?<=[.!?])\s+(?=[A-Z0-9])', protected)
    return [p.replace(sentinel, '.').strip() for p in raw_parts if p.strip()]


def _employer_matches_word(text: str, employer_name: str | None) -> bool:
    if not employer_name:
        return False
    emp = fold(employer_name)
    if not emp or len(emp) < 3:
        return False
    return bool(re.search(rf'\b{re.escape(emp)}\b', fold(text)))


def _is_false_suffix_line(line: str, employer_name: str | None) -> bool:
    if _employer_matches_word(line, employer_name) and DEGREE_RE.search(line):
        if not re.search(r'\b(?:from|received|earned|obtained|graduated|completed|degree|education)\b', line, re.I):
            if re.search(r'\b(?:professor|chair|director|dean|fellow|lecturer|instructor)\b', line, re.I):
                return True
    # "Name, PhD Professor" or "Name, Ph.D., Associate Professor"
    if re.match(r'^(?:dr\.?\s+)?[A-Z][a-zA-Z.\-]+\s+(?:[A-Z]\.?\s+)?[A-Z][a-zA-Z.\-]+,\s*(?:Ph\.?\s*D\.?|M\.?\s*D\.?|Sc\.?\s*D\.?|D\.?\s*Sc\.?)(?:[,\s]+(?:Professor|Associate|Assistant|Chair|Fellow|IEEE|PE|Dir\w*|Dept\w*).*)?$', line.strip(), re.I):
        return True
    return False


def education_blocks(text: str) -> list[str]:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        if EDU_HEADING_RE.match(lines[i]):
            collected = []
            j = i + 1
            while j < len(lines) and len(collected) < 12:
                if SECTION_STOP_RE.match(lines[j]) and j > i + 1:
                    break
                collected.append(lines[j])
                j += 1
            if collected:
                blocks.append('\n'.join(collected))
            i = j
        else:
            i += 1
    return blocks


def detect_in_progress(text: str) -> bool:
    """Only detect in-progress doctorates inside an explicit Education block."""
    for blk in education_blocks(text):
        if IN_PROGRESS_EDU_RE.search(blk) and not DEGREE_VERB_RE.search(blk):
            return True
    return False


def extract_doctorates_from_text(
    text: str,
    *,
    person_name: str | None = None,
    employer_name: str | None = None,
    structured_field: bool = False,
) -> list[dict]:
    if not text or not text.strip():
        return []

    regions = []
    if structured_field:
        regions.append(('structured', text))
    else:
        for blk in education_blocks(text):
            regions.append(('education_block', blk))
        regions.append(('full_text', text))

    found: list[dict] = []
    seen_keys: set[tuple[str, str, int | None]] = set()

    for region_kind, region in regions:
        if region_kind == 'full_text' and found:
            break
        last_inst: str | None = None
        for seg in _split_sentences(region):
            subclauses = [c.strip() for c in seg.split(';') if c.strip()]
            local_last_inst = last_inst
            for sub in subclauses:
                sub_inst = _extract_institution_from_segment(sub)
                if sub_inst:
                    local_last_inst = sub_inst
                    last_inst = sub_inst
                deg_m = DEGREE_RE.search(sub)
                if not deg_m:
                    continue
                if region_kind == 'full_text' and _is_false_suffix_line(sub, employer_name):
                    continue
                if ADVISING_NOISE_RE.search(sub) and not DEGREE_VERB_RE.search(sub):
                    continue
                if NOW_AT_STUDENT_RE.search(sub) and not (person_name and fold(person_name) in fold(sub)):
                    continue
                if NEWS_WELCOME_RE.search(sub) and not DEGREE_VERB_RE.search(sub):
                    continue
                if IN_PROGRESS_EDU_RE.search(sub) and not DEGREE_VERB_RE.search(sub):
                    continue
                inst = sub_inst or (local_last_inst if len(subclauses) > 1 or region_kind in ('education_block', 'structured') else None)
                if not inst:
                    continue
                # Guard against employer-only prose line with no verb or year.
                year = _extract_year(sub)
                if region_kind == 'full_text' and employer_name and fold(inst) == fold(employer_name):
                    if not DEGREE_VERB_RE.search(sub) and not re.search(r'\b(?:from|at)\b', sub, re.I) and year is None:
                        continue
                quote = sub if sub in text else seg if seg in text else compact(sub)
                if len(quote) > 320:
                    start = max(0, deg_m.start() - 100)
                    quote = compact(sub[start:start + 280])
                deg_type = canonical_degree_type(deg_m.group(0))
                field = _extract_field(sub)
                dedup_key = (deg_type, fold(inst), year)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                found.append({
                    'degree_type': deg_type,
                    'raw_institution': inst,
                    'year': year,
                    'field': field,
                    'verbatim_quote': quote,
                    'extraction_method': f'rule:{region_kind}',
                })
    return found


def extract_first_faculty_year(text: str) -> int | None:
    if not text:
        return None
    m = FIRST_FACULTY_RE.search(text)
    return int(m.group(1)) if m else None


def surname_present(clean_name: str, page_text: str) -> bool:
    tokens = [t for t in fold(clean_name).split() if len(t) >= 2]
    if not tokens:
        return True
    surname = tokens[-1]
    if surname in ('jr', 'sr', 'ii', 'iii', 'iv', 'v') and len(tokens) >= 2:
        surname = tokens[-2]
    return bool(re.search(rf'\b{re.escape(surname)}\b', fold(page_text)))


class _SinglePassHTMLParser(HTMLParser):
    """Extract clean text (preserving table rows) AND side-channel links in one pass."""

    def __init__(self, base_url: str | None) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self._skip_depth = 0
        self._chunks: list[str] = []
        self._links: list[tuple[str, str]] = []
        self._cur_href: str | None = None
        self._cur_label: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t in BLOCK_TAGS:
            self._chunks.append('\n')
        elif t in CELL_TAGS:
            self._chunks.append(' | ')
        if t == 'a' and self.base_url:
            href = dict(attrs).get('href')
            if href:
                self._cur_href = urllib.parse.urljoin(self.base_url, href.strip())
                self._cur_label = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t in BLOCK_TAGS:
            self._chunks.append('\n')
        elif t == 'a' and self._cur_href is not None:
            self._links.append((self._cur_href, compact(''.join(self._cur_label))))
            self._cur_href = None
            self._cur_label = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0 or not data:
            return
        self._chunks.append(data)
        if self._cur_href is not None:
            self._cur_label.append(data)

    def result(self) -> tuple[str, dict]:
        raw = ''.join(self._chunks)
        lines = []
        for line in raw.splitlines():
            cleaned = MULTI_WS_RE.sub(' ', line).strip(' |')
            if cleaned:
                lines.append(cleaned)
        text = MULTI_NL_RE.sub('\n\n', '\n'.join(lines)).strip()

        orcids: list[str] = []
        cv_urls: list[str] = []
        personal_urls: list[str] = []
        for href, label in self._links:
            parts = urllib.parse.urlsplit(href)
            if parts.scheme not in ('http', 'https'):
                continue
            host = parts.netloc.lower().removeprefix('www.')
            path_l = parts.path.lower()
            label_l = label.lower()
            if 'orcid.org' in host:
                oid = extract_bare_orcid(parts.path)
                if oid and oid not in orcids:
                    orcids.append(oid)
                continue
            if re.search(r'(?:^|/|\b)(?:cv|curriculum[\s_-]*vitae|resume)(?:\b|/|\.pdf)', path_l) or re.fullmatch(
                r'(?:cv|my cv|download cv|full cv|curriculum vitae|resume|vita)(?:\s*\(pdf\))?', label_l
            ):
                if href not in cv_urls:
                    cv_urls.append(href)
                continue
            if re.search(
                r'\b(?:personal\s+(?:web)?page|home\s*page|personal\s+site|website|lab\s+(?:web)?site|research\s+group|'
                r'(?:[a-z0-9&()’\'-]+\s+){1,8}lab|(?:me|cs|ee|ece|faculty|full|my)\s+profile)\b',
                label_l,
            ) and not re.search(
                r'\b(?:facilities|safety|equipment|resources|directory|news|events|contact|courses?|teaching|'
                r'handbook|manual|policies|policy|jobs?|careers?|openings?|admissions?|giving|donate|login|admin|'
                r'feedback|concerns?|accessibility|report|update|support|request|helpdesk|ticket|service|'
                r'student\s+groups?|all\s+labs?|lab\s+safety|lab\s+tour|lab\s+manual|research\s+labs?|'
                r'department\s+profile|company\s+profile|university\s+profile|faculty\s+profiles?)\b',
                label_l,
            ):
                if not any(b in host for b in NON_PERSONAL_HOSTS):
                    if href != self.base_url and href not in personal_urls:
                        personal_urls.append(href)
                continue
            if host.endswith('.github.io') or host.endswith('.pages.dev') or 'sites.google.com' in host:
                if href not in personal_urls:
                    personal_urls.append(href)

        # Visible text ORCID check (MOD 11-2 validated; NOT raw HTML attributes/scripts).
        for m in ORCID_RAW_RE.finditer(text):
            oid = m.group(1).upper()
            if valid_orcid(oid) and oid not in orcids:
                orcids.append(oid)

        return text, {
            'orcids': orcids[:3],
            'cv_urls': cv_urls[:5],
            'personal_site_urls': personal_urls[:5],
        }


def parse_html(html_bytes_or_str: bytes | str, base_url: str | None = None) -> tuple[str, dict]:
    """Single-pass HTML parse returning `(clean_text, side_links)`."""
    content = html_bytes_or_str.decode('utf-8', errors='replace') if isinstance(html_bytes_or_str, (bytes, bytearray)) else html_bytes_or_str
    parser = _SinglePassHTMLParser(base_url)
    parser.feed(content)
    parser.close()
    return parser.result()


def html_to_text(html_bytes_or_str: bytes | str) -> str:
    return parse_html(html_bytes_or_str, base_url=None)[0]


def pdf_bytes_to_text(data: bytes, timeout: float = 30.0) -> str:
    pdftotext = shutil.which('pdftotext')
    if not pdftotext:
        raise RuntimeError('pdftotext binary not available on PATH')
    if not data.startswith(b'%PDF'):
        raise ValueError('Response bytes do not start with %PDF signature')
    with tempfile.TemporaryDirectory(prefix='placement-pdf-') as tmpdir:
        pdf_path = Path(tmpdir) / 'cv.pdf'
        pdf_path.write_bytes(data)
        proc = subprocess.run([pdftotext, '-layout', str(pdf_path), '-'], capture_output=True, timeout=timeout, check=False)
        if proc.returncode != 0:
            raise ValueError(f'pdftotext exited with status {proc.returncode}')
        return proc.stdout.decode('utf-8', errors='replace')
