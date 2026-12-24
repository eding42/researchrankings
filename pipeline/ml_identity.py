"""Decide whether two records describe the same ML paper: names, bylines, DOIs, years."""
from __future__ import annotations

import html
import re
import unicodedata

ARXIV_PREFIX = "10.48550/arxiv."
_FOLD = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "ß": "ss", "æ": "ae", "œ": "oe", "ı": "i", "þ": "th"})
_SUFFIXES = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv"}


def name_tokens(name):
    text = unicodedata.normalize("NFKD", html.unescape(str(name or "")).casefold().translate(_FOLD))
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("'", "").replace("’", "")
    return [t for t in re.findall(r"[a-z0-9]+", text) if t not in _SUFFIXES]


def names_match(left, right):
    a, b = name_tokens(left), name_tokens(right)
    if not a or not b:
        return False
    if a[-1] == b[-1] and a[0][0] == b[0][0]:
        return True
    if set(a) == set(b):
        return True
    # OpenReview handles typed without spaces ("BinChen" vs "Bin Chen").
    if "".join(a) in ("".join(b), "".join(reversed(b))):
        return True
    # Family-name-first order on one side ("Zhang Wei" vs "Wei Zhang").
    return a[-1] == b[0] and a[0][0] == b[-1][0]


def align_bylines(publisher, candidate):
    """Order-preserving alignment (LCS under names_match). Returns [(i, j)]."""
    n, m = len(publisher), len(candidate)
    if not n or not m or n * m > 250_000:
        return []
    table = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if names_match(publisher[i], candidate[j]):
                table[i][j] = table[i + 1][j + 1] + 1
            else:
                table[i][j] = max(table[i + 1][j], table[i][j + 1])
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if names_match(publisher[i], candidate[j]) and table[i][j] == table[i + 1][j + 1] + 1:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif table[i + 1][j] >= table[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def byline_overlap(publisher, candidate):
    if not publisher:
        return 0.0
    return sum(any(names_match(p, c) for c in candidate) for p in publisher) / len(publisher)


def arxiv_doi(arxiv_id):
    arxiv_id = re.sub(r"v\d+$", "", str(arxiv_id or "").strip().lower())
    return ARXIV_PREFIX + arxiv_id if arxiv_id else None


def is_arxiv(doi):
    return bool(doi) and doi.startswith(ARXIV_PREFIX)


def year_plausible(doi, oa_year, edition):
    if oa_year is None:
        return False
    if is_arxiv(doi):
        # Preprints precede the edition; a camera-ready may be posted after.
        return edition - 2 <= oa_year <= edition + 1
    return edition - 1 <= oa_year <= edition + 1
