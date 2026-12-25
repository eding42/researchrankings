#!/usr/bin/env python3
"""Compare cached bylines with an independent source, one work at a time.

verify_authors.py finds author-list problems the cache can show on its own.
This finds the ones it cannot: a byline in the wrong order, authors missing or
added, a list cut short. It draws a seeded random sample of works with a DOI,
asks Crossref for the publisher-deposited author list, and compares position
by position on normalized family names, with full-name checks for spelling
and reviewed publication-name variants.

Credit is 1/N per author and the affiliation belongs to a position, so a
shifted or truncated list moves credit even when every institution is right.

    python3 pipeline/audit_bylines.py [--field biology] [--seed 2026] [--size 200] [--max-bad 0.05]

Per work the outcome is one of:
    exact        same authors in the same order
    name_variant same author positions after resolving name variants
    reordered    same authors, different order (positions are wrong)
    names_differ same length and mostly the same authors, but a name is wrong or cut
    cache_short  the cache has fewer authors than Crossref (list cut or authors lost)
    cache_long   the cache has more authors than Crossref
    different    the lists share too few names to be the same byline
    no_reference Crossref has no authors for the DOI (not counted)

Network, opt-in. Sends only DOIs. Writes data/reports/byline-audit-*.md.
Stdlib only.
"""

import argparse
import json
import os
import random
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audit_map_sample import wilson  # noqa: E402
from front_matter import is_research  # noqa: E402
from fields import add_field_argument, get_field  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_DIR = os.path.join(REPO_ROOT, "data", "reports")
USER_AGENT = "ece-rankings-byline-audit/1.0"
BAD = ("reordered", "names_differ", "cache_short", "cache_long", "different")
MIN_OVERLAP = 0.6
TRANSLITERATIONS = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "æ": "ae", "œ": "oe", "ı": "i", "ß": "ss"})
GERMAN_DIGRAPHS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})

# Reviewed short publication names are pinned to a DOI and one-based author
# position. Both names must match the reviewed forms.
REVIEWED_VARIANTS = {
    # Crossref affiliation and https://loop.frontiersin.org/people/2715395/overview
    ("10.1109/lra.2022.3162021", 5): ("Pablo E. Tortós-Vinocour", "Pablo Enrique Tortos"),
    # Crossref ORCID 0000-0003-2414-2874 and https://posautomacao.ufsc.br/artigos-cientificos/
    ("10.1109/tpel.2020.3019402", 1): ("Kevin Eduardo Lucas Marcillo", "Kevin E. Lucas"),
    # The paper and fuller author name are at https://www.researchgate.net/publication/224220199
    ("10.1109/cdc.2010.5716974", 1): ("Fernando Ornelas Tellez", "Fernando Ornelas"),
}


def family_key(name):
    """Last token of a name, ASCII-folded. 'Hector J. Sussmann' -> 'sussmann'."""
    name = re.sub("[\u2010-\u2015\u2212]", "-", name or "").casefold().translate(TRANSLITERATIONS)
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"\b(jr|sr|ii|iii|phd|sj)\b\.?", "", name)
    parts = re.findall(r"[a-z]+", name)
    return parts[-1] if parts else ""


def name_tokens(name):
    """Sorted name parts, so "Hwang Wan Sik" equals "Wan-Sik Hwang" and "Vincent K. N. Lau"."""
    name = re.sub("[\u2010-\u2015\u2212]", "-", name or "")
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return sorted(re.findall(r"[a-z]+", name))


def crossref_names(message, people_only=False):
    """Crossref files a consortium as an author with a `name` and no family name."""
    return [" ".join(filter(None, [a.get("given"), a.get("family") or a.get("name")]))
            for a in message.get("author") or [] if a.get("family") or not people_only]


def reference_names(message, cached):
    """Crossref's byline, without the consortium when only the people match in number."""
    names, people = crossref_names(message), crossref_names(message, people_only=True)
    return people if len(names) != len(cached) == len(people) else names


def compare(cached, reference):
    """Outcome of comparing two lists of family-name keys."""
    if not reference:
        return "no_reference"
    if cached == reference:
        return "exact"
    if reference[:len(cached)] == cached:
        return "cache_short"
    if cached[:len(reference)] == reference:
        return "cache_long"
    overlap = len(Counter(cached) & Counter(reference)) / max(len(set(reference)), 1)
    if overlap < MIN_OVERLAP:
        return "different"
    if sorted(cached) == sorted(reference):
        return "reordered"
    if len(cached) == len(reference):
        return "names_differ"
    return "cache_short" if len(cached) < len(reference) else "cache_long"


def variant_tokens(name, *, digraphs=False):
    """Fold spelling and punctuation while preserving complete name parts."""
    name = name.casefold().translate(TRANSLITERATIONS)
    if digraphs:
        name = name.translate(GERMAN_DIGRAPHS)
    folded = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return tuple(sorted(re.findall(r"[^\W\d_]+", folded)))


def compare_bylines(doi, cached, reference):
    """Recognize variants at the same position without forgiving structural errors."""
    cached_keys = [family_key(name) for name in cached]
    reference_keys = [family_key(name) for name in reference]
    outcome = compare(cached_keys, reference_keys)
    if not reference or len(cached) != len(reference):
        return outcome

    cached_names = [variant_tokens(name) for name in cached]
    reference_names = [variant_tokens(name) for name in reference]
    if cached_names != reference_names and Counter(cached_names) == Counter(reference_names):
        return "reordered"
    if outcome in ("exact", "reordered"):
        return outcome

    return outcome if wrong_authors(doi, cached, reference) else "name_variant"


def same_author(doi, position, old, new):
    """Whether two names at one position are the same name, spelling aside."""
    if family_key(old) == family_key(new):
        return True
    names = variant_tokens(old)
    if names and names == variant_tokens(new):
        return True
    digraphs = variant_tokens(old, digraphs=True)
    if digraphs and digraphs == variant_tokens(new, digraphs=True):
        return True
    return REVIEWED_VARIANTS.get((doi.lower(), position)) == (old, new)


def wrong_authors(doi, cached, reference):
    """How many authors differ. One missing author does not count against everyone after them.

    A paper-level rate grows with the length of the byline, so fields with
    long bylines need this to be compared with the others.
    """
    if len(cached) == len(reference):
        return sum(not same_author(doi, i + 1, old, new) for i, (old, new) in enumerate(zip(cached, reference)))
    ours, theirs = (Counter(map(family_key, names)) for names in (cached, reference))
    return max(sum((ours - theirs).values()), sum((theirs - ours).values()))


def collect(cache_dir, registry, seed, size, all_areas=False):
    venues = sorted({v["key"] for a in registry["areas"].values() if all_areas or a.get("default_on", True)
                     for v in a["venues"]})
    pool = []
    for venue in venues:
        base = os.path.join(cache_dir, venue)
        if not os.path.isdir(base):
            continue
        for year in sorted(os.listdir(base)):
            path = os.path.join(base, year, "works.jsonl")
            if not year.isdigit() or not os.path.exists(path):
                continue
            with open(path) as handle:
                for line in handle:
                    work = json.loads(line)
                    authors = work.get("authorships") or []
                    if work.get("doi") and authors and is_research(work, venue):
                        pool.append((venue, int(year), work["doi"].replace("https://doi.org/", ""),
                                     [a.get("author_name") or "" for a in authors]))
    random.Random(seed).shuffle(pool)
    return pool[:size], len(pool)


def fetch(doi):
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as r:
                return json.load(r)["message"]
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            time.sleep(3 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError):
            time.sleep(3 * (attempt + 1))
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_field_argument(parser, default="ece")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--size", type=int, default=200)
    parser.add_argument("--cache-dir", help="default: the field's cache")
    parser.add_argument("--all-areas", action="store_true")
    parser.add_argument("--max-bad", type=float, default=0.05, help="exit 2 above this share of mismatched bylines")
    args = parser.parse_args()
    from cache_store import require_current
    field = get_field(args.field)
    cache_dir = args.cache_dir or str(field.cache_path)
    require_current(cache_dir)
    with open(field.areas_path) as handle:
        registry = json.load(handle)
    sample, pool_size = collect(os.path.realpath(cache_dir), registry, args.seed, args.size, args.all_areas)
    results, by_venue, examples = Counter(), defaultdict(Counter), defaultdict(list)
    authors = wrong = 0
    for venue, year, doi, cached in sample:
        message = fetch(doi)
        reference = reference_names(message, cached) if message else []
        outcome = compare_bylines(doi, cached, reference)
        if reference:
            authors += len(reference)
            wrong += wrong_authors(doi, cached, reference)
        results[outcome] += 1
        by_venue[venue][outcome] += 1
        if (outcome in BAD or outcome == "name_variant") and len(examples[outcome]) < 6:
            examples[outcome].append(f"{venue} {year} {doi}: cache {len(cached)} authors, "
                                     f"Crossref {len(reference)}")
        time.sleep(0.15)
    judged = sum(v for k, v in results.items() if k != "no_reference")
    bad = sum(results[k] for k in BAD)
    p, low, high = wilson(bad, judged)
    lines = [f"# Byline audit, {field.id}, seed {args.seed}, {date.today().isoformat()}", "",
             f"{len(sample)} works sampled from {pool_size:,}; {judged} had a Crossref author list.", "",
             "Recognized name variants count as matches. Author positions and byline length still matter.", "",
             "| outcome | works |", "|---|---|"] + [f"| {k} | {v} |" for k, v in results.most_common()]
    lines += ["", f"**Mismatched bylines: {p:.1%} (95% interval {low:.1%} to {high:.1%}).**", "",
              f"Authors that differ: {wrong} of {authors:,} ({wrong / max(authors, 1):.2%}).", ""]
    for outcome, rows in examples.items():
        lines += [f"## {outcome}"] + [f"- {r}" for r in rows] + [""]
    worst = sorted(((sum(c[k] for k in BAD) / max(sum(v for kk, v in c.items() if kk != 'no_reference'), 1), v, sum(c.values()))
                    for v, c in by_venue.items() if sum(c.values()) >= 5), reverse=True)[:8]
    if worst:
        lines += ["## Worst venues (at least 5 sampled)"] + [f"- {v}: {100 * r:.0f}% of {n}" for r, v, n in worst]
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, f"byline-audit-{field.id}-{date.today().isoformat()}-seed{args.seed}.md")
    with open(path, "w", encoding="utf8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nreport: {os.path.relpath(path, REPO_ROOT)}")
    return 2 if p > args.max_bad else 0


if __name__ == "__main__":
    sys.exit(main())
