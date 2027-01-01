#!/usr/bin/env python3
"""Refresh affiliations for works that OpenAlex itself supplied but had no affiliations for.

`backfill_openalex.py` repairs Crossref and S2 works and skips any work that
already carries an OpenAlex id, on the finding that OpenAlex "genuinely holds no
affiliations for those" (a 20-work probe in July). That stopped being true: on
2026-11-12 a sample of 146 such works found 48% now had affiliation text, 88%
for 2005. A cached OpenAlex work never hears about later enrichment.

This re-fetches those works by OpenAlex id and writes the new authorships back,
under three guards so a refresh can only add information:

  1. only works in which EVERY author lacks both institutions and raw strings,
     unless --include-partial is set, in which case a work is a candidate when
     at least one author lacks both;
  2. the fresh author list must have the same length and the same name in
     every position (family name, or the same set of name parts, since some
     cached names are stored "Family Given"), so an affiliation is never
     attached to a different person (merge_work replaces the list wholesale;
     this proves that is safe);
  3. the fresh work must carry an affiliation for at least one author.

Anything else is left alone and counted. Reruns skip works already refreshed or
found empty (`cache/.refresh-negative.txt`) unless --retry.

--include-partial also fills single authors who have no address on works where
co-authors have one. --second-addresses --snapshot <file> adds a second printed
address that names another university to authors stored with one; it requires
the newer list to repeat the stored address. Neither touches an author corrected
against the paper.

    python3 pipeline/refresh_openalex_affiliations.py --pilot 200
    python3 pipeline/refresh_openalex_affiliations.py --field biology --apply [--exclude-areas a,b] [--venue v]

Next: normalize the new raw strings (normalize_semantic.py or
normalize_affiliations_local.py), adjudicate, then verify.py --all.

--institutions I123,... instead refetches works credited to those IDs, for when
OpenAlex retires or corrects an ID. It replaces their affiliations, except in
works corrected against the paper itself.

Network. Sends the API key and work ids only. Stdlib only.
"""

import argparse
import glob
import json
import os
import random
import sys
import time
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from functools import lru_cache

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from affiliation_evidence import country_contradiction  # noqa: E402
from aggregate import (institution_id, joint_members, load_affiliation_map, raw_affiliations,  # noqa: E402
                       type_corrections)
from audit_bylines import TRANSLITERATIONS, family_key, name_tokens  # noqa: E402
from backfill_openalex import load_api_key, merge_work  # noqa: E402
from fields import add_field_argument, get_field  # noqa: E402
from front_matter import is_research  # noqa: E402
from workkey import short_id  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEGATIVE = ".refresh-negative.txt"
CHECKPOINT = ".refresh-checkpoint.jsonl"
API = "https://api.openalex.org/works"
BATCH = 50
SLEEP = 0.2
USER_AGENT = "ece-rankings-refresh/1.0"
# University systems whose names do not end in "System" (SUNY, CUNY, HESAM,
# Paris-Est Sup). A system is not a campus.
SYSTEMS = frozenset({"I1327163397", "I174216632"})
# Research clusters and academy institutes OpenAlex types as education. Beside a
# university they are not a second school.
NOT_A_SECOND_SCHOOL = frozenset({"I4210142743", "I4210097554"})
PLACEHOLDERS = frozenset(("na", "nil", "none", "null", "unknown"))


def venues_to_refresh(areas_file, exclude_areas=(), only_venue=None):
    with open(areas_file) as handle:
        registry = json.load(handle)
    venues = set()
    for key, area in registry["areas"].items():
        if key in exclude_areas:
            continue
        venues.update(v["key"] for v in area["venues"])
    return {only_venue} & venues if only_venue else venues


def missing_address(author):
    return not author.get("institutions") and not raw_affiliations(author)


def is_candidate(work, venue, institutions=frozenset(), include_partial=False):
    authors = work.get("authorships") or []
    if institutions:
        if any(a.get("affiliation_correction") or a.get("name_correction")
               or a.get("affiliation_source", "openalex") != "openalex" for a in authors):
            return False  # corrected against the paper; a refetch would undo it
        return str(work.get("id") or "").startswith("https://openalex.org/W") and any(
            short_id(i.get("id")) in institutions for a in authors for i in a.get("institutions") or [])
    if not (authors and str(work.get("id") or "").startswith("https://openalex.org/W")
            and is_research(work, venue)):
        return False
    if include_partial:
        return any(missing_address(a) for a in authors)
    return all(missing_address(a) for a in authors)


def scan(cache_dir, venues, skip=frozenset(), institutions=frozenset(), include_partial=False):
    out, lfs = [], 0
    for venue in sorted(venues):
        for path in sorted(glob.glob(os.path.join(cache_dir, venue, "*", "works.jsonl"))):
            with open(path, "rb") as handle:
                if handle.read(40).startswith(b"version https://git-lfs"):
                    lfs += 1
                    continue
            with open(path) as handle:
                for index, line in enumerate(handle):
                    work = json.loads(line)
                    if is_candidate(work, venue, institutions, include_partial) and work["id"] not in skip:
                        out.append({"path": path, "line": index, "id": work["id"], "venue": venue,
                                    "year": os.path.basename(os.path.dirname(path)),
                                    "doi": work.get("doi") or "",
                                    "names": [a.get("author_name") or "" for a in work["authorships"]]})
    return out, lfs


def fetch(ids, api_key):
    query = {"filter": "openalex_id:" + "|".join(i.rsplit("/", 1)[-1] for i in ids),
             "per-page": str(len(ids)), "select": "id,doi,authorships"}
    if api_key:
        query["api_key"] = api_key
    url = API + "?" + urllib.parse.urlencode(query)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=60) as r:
                return {w["id"]: w for w in json.load(r).get("results") or []}
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504):
                raise
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(5 * (attempt + 1))
    raise RuntimeError("OpenAlex kept failing; rerun to resume from the checkpoint")


def fetch_dois(dois, api_key):
    """Look up works by DOI when a cached OpenAlex id has been merged away."""
    cleaned = [d.lower().replace("https://doi.org/", "") for d in dois if d]
    if not cleaned:
        return {}
    query = {"filter": "doi:" + "|".join(cleaned),
             "per-page": str(len(cleaned)), "select": "id,doi,authorships"}
    if api_key:
        query["api_key"] = api_key
    url = API + "?" + urllib.parse.urlencode(query)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=60) as r:
                found = {}
                for work in json.load(r).get("results") or []:
                    doi = (work.get("doi") or "").lower().replace("https://doi.org/", "")
                    if doi:
                        found[doi] = work
                return found
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504):
                raise
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(5 * (attempt + 1))
    raise RuntimeError("OpenAlex kept failing; rerun to resume from the checkpoint")


def as_openalex_work(work):
    """Accept either a live OpenAlex work or the compact snapshot form."""
    if not work:
        return work
    if work.get("authorships") is not None:
        return work
    authorships = []
    for author in work.get("a") or []:
        authorships.append({
            "author": {"display_name": author.get("n")},
            "raw_affiliation_strings": list(author.get("raw") or author.get("r") or []),
            "institutions": list(author.get("i") or author.get("institutions") or []),
        })
    return {"id": work.get("id"), "doi": work.get("doi"), "authorships": authorships}


def corrected_type(record):
    return type_corrections().get(institution_id(record.get("id")), record.get("type"))


@lru_cache(maxsize=1)
def mapped_institutions():
    """Ids a reviewed address-map row already credits."""
    return frozenset(short_id(i) for row in load_affiliation_map().values() for i, *_ in joint_members(row) if i)


def known_institution(inst):
    """The record to credit for an OpenAlex institution, or None.

    An id the local index lacks and no address-map row credits needs a review
    first: OpenAlex has added records for schools, clinics and firms.
    """
    from refresh_matches import NOT_ADDED, in_index
    record = in_index(inst)
    if record:
        return record
    iid = short_id(inst.get("id"))
    if iid in NOT_ADDED or iid not in mapped_institutions():
        return None
    return {key: inst.get(key) for key in ("id", "display_name", "country_code", "type", "lineage")}


def is_system(record):
    return short_id(record.get("id")) in SYSTEMS or (record.get("display_name") or "").endswith(" System")


def supported_institutions(fresh_author):
    """Keep an OpenAlex institution only when the printed address names it.

    As in refresh_matches.py, only known institutions are stored, a federation
    or a parent of another kept record is not added, and neither is Caltech from
    a Jet Propulsion Laboratory address. A university system is left out too, and
    so is a school in another country than the address gives.
    """
    from refresh_matches import countable, named, partly_named, without_laboratory_parent
    addresses = list(fresh_author.get("raw_affiliation_strings") or [])
    kept = []
    if not addresses:
        return kept
    found = []
    for inst in fresh_author.get("institutions") or []:
        record = known_institution(inst)
        if record and not is_system(record):
            found.append((inst, record))
    # Schools first, so a unit listed before its university is still seen as a unit.
    found.sort(key=lambda pair: corrected_type(pair[1]) != "education")
    for inst, record in found:
        typed = {**record, "type": corrected_type(record)}
        if (any((named(inst, [a]) or partly_named(typed, [a]) or named(record, [a]))
                and not country_contradiction(a, record.get("country_code") or "")
                for a in addresses)
                and countable(typed, [{**k, "type": corrected_type(k)} for k in kept])):
            kept.append(record)
    return without_laboratory_parent(kept, addresses)


def same_person(left, right):
    """The same name, or one family name with given names that can abbreviate each other."""
    family = family_key(left)
    if not family:  # Names outside the Latin alphabet fold to nothing.
        return bool(left.strip()) and " ".join(left.casefold().split()) == " ".join(right.casefold().split())
    a, b = (name_tokens(n.casefold().translate(TRANSLITERATIONS)) for n in (left, right))
    if a == b:
        return True
    if family != family_key(right):
        return False
    given = [{t[0] for t in tokens if t != family} for tokens in (a, b)]
    return not all(given) or bool(given[0] & given[1])


def byline(authors):
    return [(new.get("author") or {}).get("display_name") or "" for new in authors]


def same_byline(cached_authors, fresh_authors):
    """Same number of authors and the same family name in every position.

    A position whose given names disagree is a different person, which the
    callers leave alone.
    """
    if len(cached_authors) != len(fresh_authors):
        return False
    for old, new in zip(cached_authors, byline(fresh_authors)):
        a = old.get("author_name") or ""
        if family_key(a) != family_key(new) and name_tokens(a) != name_tokens(new):
            return False
    return True


def corrected_by_hand(author):
    return bool(author.get("affiliation_correction") or author.get("name_correction"))


def fill_missing_authors(cached, fresh, credit_types=("education",)):
    """Add affiliations only for authors who currently have none.

    Authors who already carry an institution or a raw string, who were
    corrected against the paper, or whose record came from another source stay
    unchanged. The printed strings are always stored. Institutions are stored
    only when the address names one that the field credits; otherwise the
    affiliation map resolves the strings.
    """
    authors = cached.get("authorships") or []
    incoming = fresh.get("authorships") or []
    if not same_byline(authors, incoming):
        return None
    changed = False
    out_authors = []
    for old, new, name in zip(authors, incoming, byline(incoming)):
        raw = [r for r in new.get("raw_affiliation_strings") or [] if r and r.strip()]
        if (not missing_address(old) or corrected_by_hand(old) or not raw
                or not same_person(old.get("author_name") or "", name)
                or old.get("affiliation_source", "openalex") != "openalex"):
            out_authors.append(old)
            continue
        updated = dict(old)
        updated["raw_affiliations"] = raw
        insts = supported_institutions(new)
        if any(corrected_type(i) in credit_types for i in insts):
            updated["institutions"] = insts
        if new.get("author", {}).get("id"):
            updated["author_id"] = new["author"]["id"]
        out_authors.append(updated)
        changed = True
    if not changed:
        return None
    result = dict(cached)
    if fresh.get("id"):
        result["id"] = fresh["id"]
    result["authorships"] = out_authors
    result["refreshed_from"] = "openalex"
    return result


def address_words(text):
    from refresh_matches import STOPWORDS
    return set(name_tokens(text)) - STOPWORDS - PLACEHOLDERS


def address_overlap(left, right):
    """Share of the shorter address's words that the other address repeats.

    A one-word address, such as a company's name or a department's acronym,
    counts only when the other address is that word and nothing else.
    """
    words = address_words(left), address_words(right)
    if min(len(w) for w in words) < 2:
        return 1.0 if words[0] and words[0] == words[1] else 0.0
    a, b = set(name_tokens(left)), set(name_tokens(right))
    return len(a & b) / min(len(a), len(b))


def second_addresses(cached_author, fresh_author):
    """Printed addresses that add a university to a single stored address.

    The newer list must repeat the stored address, which shows it read the same
    author block. An address is returned only when it names a university that
    the stored one does not name and is not the same school under another record.
    """
    from refresh_matches import countable, named, partly_named
    raw = raw_affiliations(cached_author)
    if cached_author.get("institutions") or len(raw) != 1 or corrected_by_hand(cached_author):
        return []
    fresh = [r for r in fresh_author.get("raw_affiliation_strings") or [] if r and r.strip()]
    if not any(address_overlap(raw[0], text) >= 0.6 for text in fresh):
        return []
    schools = []
    for inst in fresh_author.get("institutions") or []:
        record = known_institution(inst)
        if (record and corrected_type(record) == "education" and not is_system(record)
                and short_id(record["id"]) not in NOT_A_SECOND_SCHOOL):
            schools.append({**record, "type": "education"})
    held = [i for i in schools if named(i, raw) or partly_named(i, raw)]
    extra = []
    for text in fresh:
        if address_overlap(raw[0], text) >= 0.6:
            continue
        new = [i for i in schools if short_id(i["id"]) not in {short_id(h["id"]) for h in held}
               and (named(i, [text]) or partly_named(i, [text]))
               and not country_contradiction(text, i.get("country_code") or "")
               and countable(i, held)]
        if new:
            held.extend(new)
            extra.append(text)
    return extra


def add_second_addresses(cached, fresh):
    """The work with its dropped second addresses restored, or None."""
    authors = cached.get("authorships") or []
    incoming = fresh.get("authorships") or []
    if not same_byline(authors, incoming):
        return None
    out_authors, changed = [], False
    for old, new, name in zip(authors, incoming, byline(incoming)):
        extra = second_addresses(old, new) if same_person(old.get("author_name") or "", name) else []
        if extra:
            old = {**old, "raw_affiliations": raw_affiliations(old) + extra}
            changed = True
        out_authors.append(old)
    return {**cached, "authorships": out_authors} if changed else None


def verdict(candidate, fresh):
    """accept | no_affiliation | author_count | author_names"""
    authors = fresh.get("authorships") or []
    if len(authors) != len(candidate["names"]):
        return "author_count"
    for old, new in zip(candidate["names"], authors):
        new = (new.get("author") or {}).get("display_name") or ""
        if family_key(old) != family_key(new) and name_tokens(old) != name_tokens(new):
            return "author_names"
    if not any(a.get("institutions") or a.get("raw_affiliation_strings") for a in authors):
        return "no_affiliation"
    return "accept"


def load_negative(path):
    if not os.path.exists(path):
        return set()
    with open(path) as handle:
        return {line.strip() for line in handle if line.strip()}


def load_snapshot(path):
    """Fetched works keyed by cached id or DOI, merged ids under their old id."""
    raw = json.loads(Path(path).read_text())
    return {**raw.get("works", raw), **raw.get("merged", {})}


def run_second_addresses(cache_dir, venues, snapshot, apply, report=None):
    """Restore second addresses on authors whose stored record has one."""
    changes = []
    for venue in sorted(venues):
        for path in sorted(glob.glob(os.path.join(cache_dir, venue, "*", "works.jsonl"))):
            year = os.path.basename(os.path.dirname(path))
            lines, changed = [], False
            with open(path) as handle:
                for line in handle:
                    work = json.loads(line) if line.strip() else {}
                    doi = (work.get("doi") or "").lower().replace("https://doi.org/", "")
                    fresh = snapshot.get(work.get("id")) or snapshot.get(doi)
                    merged = (add_second_addresses(work, as_openalex_work(fresh))
                              if fresh and is_research(work, venue) else None)
                    if merged:
                        for position, (old, new) in enumerate(zip(work["authorships"], merged["authorships"])):
                            if old != new:
                                changes.append({"venue": venue, "year": year, "doi": work.get("doi"),
                                                "id": work.get("id"), "position": position,
                                                "author": old.get("author_name"), "stored": raw_affiliations(old),
                                                "added": raw_affiliations(new)[len(raw_affiliations(old)):]})
                        line, changed = json.dumps(merged, ensure_ascii=False) + "\n", True
                    lines.append(line)
            if apply and changed:
                with open(path + ".tmp", "w") as dst:
                    dst.writelines(lines)
                os.replace(path + ".tmp", path)
    print(f"  second addresses restored for {len(changes):,} authorships" + ("" if apply else " (dry run)"))
    if report:
        Path(report).write_text(json.dumps(changes, ensure_ascii=False, indent=1))
    return changes


def run(candidates, api_key, apply, cache_dir, include_partial=False, snapshot=None, credit_types=("education",)):
    negative, resume = os.path.join(cache_dir, NEGATIVE), os.path.join(cache_dir, CHECKPOINT)
    fetched, outcomes = {}, Counter()
    if snapshot:
        for key, work in snapshot.items():
            fetched[key] = as_openalex_work(work)
            if isinstance(work, dict) and work.get("id"):
                fetched[work["id"]] = as_openalex_work(work)
        print(f"  using snapshot of {len(snapshot):,} works")
    elif apply and os.path.exists(resume):
        with open(resume) as handle:
            for line in handle:
                rec = json.loads(line)
                fetched[rec["id"]] = rec.get("work")
        print(f"  resuming: {len(fetched):,} works already fetched")
    todo = [c for c in candidates if c["id"] not in fetched]
    if snapshot:
        todo = []
    checkpoint = open(resume, "a") if apply and not snapshot else None
    for start in range(0, len(todo), BATCH):
        chunk = todo[start:start + BATCH]
        found = fetch([c["id"] for c in chunk], api_key)
        missing = [c for c in chunk if c["id"] not in found]
        if missing:
            by_doi = fetch_dois([c.get("doi") for c in missing], api_key)
            for c in missing:
                doi = (c.get("doi") or "").lower().replace("https://doi.org/", "")
                if doi in by_doi:
                    found[c["id"]] = by_doi[doi]
        for c in chunk:
            fetched[c["id"]] = found.get(c["id"])
            if checkpoint:
                checkpoint.write(json.dumps({"id": c["id"], "work": found.get(c["id"])}, ensure_ascii=False) + "\n")
        if checkpoint:
            checkpoint.flush()
        print(f"  fetched {min(start + BATCH, len(todo)):,}/{len(todo):,}", end="\r", flush=True)
        time.sleep(SLEEP)
    print()
    accepted, empty = {}, set()
    by_year = defaultdict(Counter)
    for c in candidates:
        doi = (c.get("doi") or "").lower().replace("https://doi.org/", "")
        fresh = fetched.get(c["id"]) or (fetched.get(doi) if snapshot and doi else None)
        result = "missing" if fresh is None else verdict(c, fresh)
        outcomes[result] += 1
        by_year[c["year"]][result] += 1
        if result == "accept":
            accepted[c["id"]] = fresh
        elif result == "no_affiliation" or (result == "missing" and not snapshot):
            empty.add(c["id"])
    print(f"  candidates {len(candidates):,}: " + ", ".join(f"{k} {v:,}" for k, v in outcomes.most_common()))
    print("  accepted by year:", {y: c["accept"] for y, c in sorted(by_year.items()) if c["accept"]})
    if not apply:
        return
    by_file = defaultdict(dict)
    for c in candidates:
        if c["id"] in accepted:
            by_file[c["path"]][c["line"]] = c["id"]
    rewritten = 0
    for path, targets in sorted(by_file.items()):
        tmp = path + ".tmp"
        with open(path) as src, open(tmp, "w") as dst:
            for index, line in enumerate(src):
                if index in targets:
                    cached = json.loads(line)
                    fresh = accepted[targets[index]]
                    merged = (fill_missing_authors(cached, fresh, credit_types) if include_partial
                              else merge_work(cached, fresh))
                    if merged is not None:
                        merged.pop("backfilled_from", None)
                        merged["refreshed_from"] = "openalex"
                        line = json.dumps(merged, ensure_ascii=False) + "\n"
                        rewritten += 1
                dst.write(line)
        os.replace(tmp, path)
    if include_partial:
        empty = set()  # a partly filled work is not "found empty"
    with open(negative, "w") as handle:
        handle.write("\n".join(sorted(load_negative(negative) | empty)) + "\n")
    if checkpoint:
        checkpoint.close()
        if os.path.exists(resume):
            os.remove(resume)
    print(f"  works rewritten: {rewritten:,} in {len(by_file):,} files; {len(empty):,} found empty -> {negative}")
    print("Next: normalize the new raw strings, adjudicate, then python3 pipeline/verify.py --all")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pilot", type=int, metavar="N", help="fetch N random candidates, report, write nothing")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--exclude-areas", default="", help="comma-separated area keys to leave untouched")
    parser.add_argument("--venue")
    parser.add_argument("--institutions", default="", metavar="I123,I456",
                        help="instead refetch works credited to these IDs, after OpenAlex retires or corrects them")
    parser.add_argument("--retry", action="store_true", help="include works previously found empty")
    parser.add_argument("--include-partial", action="store_true",
                        help="also refresh works where only some authors lack an address")
    parser.add_argument("--snapshot", help="JSON file of already fetched OpenAlex works, keyed by cached id or DOI")
    parser.add_argument("--second-addresses", action="store_true",
                        help="with --snapshot, restore a second university to authors stored with one address")
    parser.add_argument("--report", help="with --second-addresses, write each changed authorship here")
    parser.add_argument("--cache-dir")
    add_field_argument(parser)
    args = parser.parse_args()
    field = get_field(args.field)
    args.cache_dir = os.path.realpath(args.cache_dir or os.path.join(REPO_ROOT, field.cache_dir))
    from cache_store import require_current
    require_current(args.cache_dir)
    api_key = load_api_key()
    venues = venues_to_refresh(os.path.join(REPO_ROOT, field.areas_file), {a for a in args.exclude_areas.split(",") if a}, args.venue)
    if args.second_addresses:
        if not args.snapshot:
            parser.error("--second-addresses needs --snapshot")
        run_second_addresses(args.cache_dir, venues, load_snapshot(args.snapshot), args.apply, args.report)
        return
    candidates, lfs = scan(args.cache_dir, venues, set() if args.retry or args.institutions else load_negative(os.path.join(args.cache_dir, NEGATIVE)),
                           {i for i in args.institutions.split(",") if i}, args.include_partial)
    print(f"{len(venues)} venues, {len(candidates):,} candidate works" + (f" ({lfs} LFS pointer files skipped)" if lfs else ""))
    if args.pilot:
        candidates = random.Random(2026).sample(candidates, min(args.pilot, len(candidates)))
    snapshot = load_snapshot(args.snapshot) if args.snapshot else None
    run(candidates, api_key, args.apply, args.cache_dir, args.include_partial, snapshot,
        field.default_credit_types)


if __name__ == "__main__":
    main()
