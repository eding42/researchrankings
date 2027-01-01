"""Exact counted-paper lists for venue-years whose source query is too broad.

A year entry in data/areas.json may point at a venue file with ``paper_list``.
Both harvest_crossref.py and refresh_conferences.py load that list through
this helper. Inline ``dois`` lists remain supported for years that already
store membership in the registry.
"""
from __future__ import annotations

import json
from pathlib import Path

if __package__:
    from .workkey import norm_doi
else:
    from workkey import norm_doi

ROOT = Path(__file__).resolve().parents[1]


class PaperListError(ValueError):
    """The saved list is missing, unreadable, or does not match the year entry."""


def membership_key(work):
    """DOI when the cached paper has one; otherwise the cached record id."""
    doi = norm_doi(work.get("doi") if isinstance(work, dict) else None)
    if doi:
        return doi
    ident = str((work or {}).get("id") or "").strip()
    if ident:
        return "id:" + ident
    raise PaperListError("cached paper has neither a DOI nor an id")


def normalize_key(value):
    text = str(value or "").strip()
    if not text:
        return None
    if text.lower().startswith("id:"):
        ident = text[3:].strip()
        return "id:" + ident if ident else None
    return norm_doi(text)


def has_saved_list(entry):
    return entry.get("paper_list") is not None or entry.get("dois") is not None


def _resolve_list_path(relative, root):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise PaperListError(f"paper list path must stay inside the repository: {relative}")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise PaperListError(f"paper list path must stay inside the repository: {relative}")
    return resolved


def _keys_from_values(values, venue_key, year, entry):
    keys = [normalize_key(value) for value in values]
    if any(not key for key in keys):
        raise PaperListError(f"{venue_key}/{year}: saved paper list has an empty or invalid key")
    if len(set(keys)) != len(keys):
        raise PaperListError(f"{venue_key}/{year}: saved paper list has duplicate papers")
    expected_count = entry.get("count")
    if expected_count is not None and expected_count != len(keys):
        raise PaperListError(
            f"{venue_key}/{year}: saved paper list has {len(keys)} papers, registry count is {expected_count}"
        )
    prefixes = tuple(part.strip().lower() for part in (entry.get("doi_prefix") or "").split(",") if part.strip())
    if prefixes:
        allowed_prefixes = ("id:", *prefixes)
        for key in keys:
            if not key.startswith(allowed_prefixes):
                raise PaperListError(f"{venue_key}/{year}: {key} is outside the registered DOI prefix")
    return keys


def saved_keys(entry, venue_key, year, root=None):
    """Return the saved membership keys, or None when the year has no saved list.

    Raises PaperListError if a pointed-to file is missing or does not match
    the year entry's count or DOI prefix scope.
    """
    root = Path(root) if root is not None else ROOT
    relative = entry.get("paper_list")
    inline = entry.get("dois")
    if relative is not None and inline is not None:
        raise PaperListError(f"{venue_key}/{year}: year entry has both paper_list and dois")
    if relative is not None:
        if not str(relative).strip():
            raise PaperListError(f"{venue_key}/{year}: paper_list path is empty")
        path = _resolve_list_path(relative, root)
        if not path.is_file():
            raise PaperListError(f"{venue_key}/{year}: paper list file is missing: {relative}")
        try:
            payload = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise PaperListError(f"{venue_key}/{year}: paper list file is unreadable: {relative}") from exc
        if not isinstance(payload, dict):
            raise PaperListError(f"{venue_key}/{year}: paper list file is not an object: {relative}")
        file_venue = payload.get("venue")
        if file_venue != venue_key:
            raise PaperListError(
                f"{venue_key}/{year}: paper list file is for {file_venue!r}, not {venue_key}"
            )
        years = payload.get("years")
        if not isinstance(years, dict) or str(year) not in years:
            raise PaperListError(f"{venue_key}/{year}: paper list file has no entry for this year")
        year_payload = years[str(year)]
        if not isinstance(year_payload, dict) or not isinstance(year_payload.get("papers"), list):
            raise PaperListError(f"{venue_key}/{year}: paper list year entry is missing papers")
        papers = year_payload["papers"]
        file_count = year_payload.get("count")
        if file_count is not None and file_count != len(papers):
            raise PaperListError(
                f"{venue_key}/{year}: paper list count {file_count} differs from {len(papers)} papers"
            )
        return _keys_from_values(papers, venue_key, year, entry)
    if inline is not None:
        if not isinstance(inline, list):
            raise PaperListError(f"{venue_key}/{year}: dois must be a list")
        return _keys_from_values(inline, venue_key, year, entry)
    return None


def read_works(path):
    path = Path(path)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().split("\n") if line.strip()]


def works_for_keys(keys, venue_key, year, cache_path, fetch_doi):
    """Resolve a saved list to work records.

    DOI keys are fetched with ``fetch_doi``. Papers recorded as ``id:…`` are
    copied from ``cache_path`` so a re-collection cannot drop them.
    """
    cached_by_key = {}
    if any(key.startswith("id:") for key in keys) and Path(cache_path).is_file():
        try:
            for work in read_works(cache_path):
                cached_by_key[membership_key(work)] = work
        except (OSError, ValueError, TypeError, json.JSONDecodeError, PaperListError) as exc:
            raise PaperListError(f"{venue_key}/{year}: cannot read cached papers for saved id keys") from exc
    missing = [key for key in keys if key.startswith("id:") and key not in cached_by_key]
    if missing:
        raise PaperListError(
            f"{venue_key}/{year}: saved paper {missing[0]} is not in the cache and cannot be fetched"
        )
    works = []
    for key in keys:
        if key.startswith("id:"):
            works.append(cached_by_key[key])
            continue
        works.append(fetch_doi(key))
    return works
