#!/usr/bin/env python3
"""Update stored OpenAlex institution matches where the printed address supports the change.

A cached work keeps the institutions OpenAlex had when it was collected. OpenAlex
has since corrected many of them and broken others, so neither copy is right by
itself. For each author this compares the stored institutions with a newer
snapshot and lets the printed address decide:

  add   an institution only the snapshot has, when the address names it
  drop  an institution only the cache has, when the address does not name it and
        does name another institution the author keeps

Everything else stays. In particular, an author is never left without an
institution, and nothing is taken from OpenAlex on trust. An institution the
address names is kept even when OpenAlex dropped it.

A parent, unit or multi-campus system of an institution the author already has is
not added, except a university whose laboratory is listed: that is a question of
how to count units, not of a wrong match. A work is skipped when its author list
differs from the snapshot, or when a person corrected it against the paper.

The Jet Propulsion Laboratory prints "California Institute of Technology" as part
of its own address. Caltech is kept beside it only when a separate address names
Caltech without the laboratory.

    python3 pipeline/refresh_matches.py --cache-dir cache --snapshot <dir> --report out.json
    python3 pipeline/refresh_matches.py --cache-dir cache --snapshot <dir> --apply

The snapshot is a folder of .jsonl or .jsonl.gz files with one work per line:
{"id": "W1", "a": [{"n": author, "r": [addresses], "i": [institutions]}]}.
Reads local files only. Stdlib only.
"""

import argparse
import gzip
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audit_bylines import family_key, name_tokens  # noqa: E402
from workkey import short_id  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
JPL, CALTECH = 'I1334627681', 'I122411786'
# Alliances that beside a member would take part of its credit, and records of
# universities that have since merged. OpenAlex lists both; adding them here would
# count one university twice. docs/refresh-runbook.md has the system rule.
NOT_ADDED = {
    'I4210125355': 'Scottish Universities Physics Alliance',
    'I203339264': 'Université de Lyon',
    'I17866349': 'Université Fédérale de Toulouse Midi-Pyrénées',
    'I4210149833': 'Université Bretagne Loire',
    'I4210118524': 'Université Bourgogne Franche-Comté',
    'I102197404': 'Université Paris-Sud',
}
# Names the index lacks for institutions we already credit: short forms, and the
# names of universities that merged into them.
MORE_NAMES = {
    'I17866349': ('Université de Toulouse', 'Univ. de Toulouse', 'Univ. Toulouse'),
    'I203339264': ('Univ. Lyon', 'Université Lyon', 'Univ. de Lyon'),
    'I277688954': (
        'Université Paris-Sud', 'Univ. Paris-Sud', 'University of Paris-Sud', 'Univ Paris Sud', 'Paris XI',
        'Paris 11'),
    'I899635006': ('Univ. Grenoble Alpes', 'Université Joseph Fourier', 'UJF'),
    'I90183372': ('Univ. Lorraine', 'Université Henri Poincaré'),
    'I100532134': ('Univ. Claude Bernard Lyon 1', 'Université Claude Bernard', 'Univ. Lyon 1'),
    'I21491767': ('Aix-Marseille Univ', 'Aix Marseille Univ'),
    'I2279609970': ('Univ. Lille', 'Université Lille 1'),
    'I19894307': ('Université Montpellier 2', 'Univ. Montpellier', 'Montpellier II'),
    'I68947357': ('Université Louis Pasteur', 'Unistra'),
    'I56067802': ('Université de Rennes 1', 'Univ. Rennes', 'Univ Rennes 1'),
    'I39804081': (
        'Université Pierre et Marie Curie', 'UPMC', 'Univ. Paris 6', 'Université Paris 6', 'Paris VI',
        'Univ. Paris 06', 'Université Paris-Sorbonne'),
    'I204730241': (
        'Université Paris Diderot', 'Univ. Paris Diderot', 'Université Paris Descartes',
        'Univ. Paris Descartes', 'Université de Paris', 'University of Paris', 'Univ. Paris 7', 'Paris VII',
        'Sorbonne Paris Cité', 'Univ. de Paris'),
    'I15057530': ('Univ. Bordeaux', 'Université Bordeaux 1', 'Bordeaux I'),
}
STOPWORDS = frozenset('of the and de la du des di da do for at in und der et y e a an'.split())


def plain(text):
    text = re.sub("['’‘`]", ' ', text or '')
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()
    return ' ' + re.sub(r'[^a-z0-9]+', ' ', text).strip() + ' '


@lru_cache(maxsize=1)
def index():
    records = json.loads((ROOT / 'data/institutions.json').read_text(encoding='utf-8'))['by_id']
    return {short_id(key): value for key, value in records.items()}


@lru_cache(maxsize=1)
def names_in_index():
    """(country, plain name) -> id, for names only one institution of a country has."""
    found = {}
    for iid, record in index().items():
        for name in {record.get('display_name'), *(record.get('alternatives') or [])}:
            key = record.get('country_code'), plain(name)
            found[key] = iid if found.get(key, iid) == iid else None
    return found


def in_index(institution):
    """The indexed record for an institution, or None.

    OpenAlex has given some universities a second, newer id. The indexed one is
    used, so their credit stays in one row. An institution the index does not
    know at all needs a review before it can receive credit."""
    iid = short_id(institution.get('id'))
    if iid not in index():
        iid = names_in_index().get((institution.get('country_code'), plain(institution.get('display_name'))))
    if not iid or iid in NOT_ADDED:
        return None
    record = index()[iid]
    return {key: record.get(key) for key in ('id', 'display_name', 'country_code', 'type', 'lineage')}


@lru_cache(maxsize=None)
def spellings(iid, display_name):
    record = index().get(iid) or {}
    names = {display_name, record.get('display_name'), *(record.get('alternatives') or []),
             *MORE_NAMES.get(iid, ())}
    phrases = {plain(re.sub(r'\(.*?\)', '', name)) for name in names if name}
    # A one-word name must be long enough not to be an ordinary word or an acronym.
    phrases = {p for p in phrases if len(p.split()) > 1 or len(p.strip()) > 4}
    words = {tuple(w for w in p.split() if w not in STOPWORDS) for p in phrases}
    acronyms = [re.compile(rf'(?<![A-Za-z]){re.escape(a)}(?![A-Za-z])')
                for a in record.get('acronyms') or [] if len(a) >= 3]
    return phrases, {w for w in words if len(w) > 1}, acronyms


def named(institution, addresses):
    """True when one printed address names the institution."""
    phrases, words, acronyms = spellings(short_id(institution.get('id')), institution.get('display_name') or '')
    for address in addresses:
        text = plain(address)
        if any(p in text for p in phrases) or any(a.search(address) for a in acronyms):
            return True
        tokens = set(text.split())
        if any(tokens.issuperset(w) for w in words):
            return True
    return False


GENERIC = frozenset('university universitat universite universidad universita universidade college institute school '
                    'state technology national medical center system health sciences science'.split()) | STOPWORDS
PARTS = '(?:medical|medicine|school|college|hospital|univ|university|universitat|health|law|business|institute|cancer)'


def partly_named(institution, addresses):
    """True for a school named through one of its parts, as in "Harvard Medical School".

    The city alone is not enough: "Broad Institute, Cambridge, MA" does not name
    the University of Cambridge."""
    own = ' '.join(w for w in plain(institution.get('display_name')).split() if w not in GENERIC)
    pattern = re.compile(rf' {own} {PARTS} | univ(?:ersity)?(?: of)? {own} ')
    return bool(own) and is_school(institution) and any(
        pattern.search(plain(part)) for address in addresses for part in re.split('[,;]', address))


def ancestors(institution):
    iid = short_id(institution.get('id'))
    lineage = institution.get('lineage') or (index().get(iid) or {}).get('lineage') or []
    return {short_id(i) for i in lineage} - {iid}


def is_school(institution):
    return institution.get('type') == 'education'


def countable(new, held):
    """False for a parent, unit, system or second record of an institution the author already has."""
    iid = short_id(new.get('id'))
    for other in held:
        if plain(new.get('display_name')) == plain(other.get('display_name')):
            return False  # OpenAlex has two records for some institutions.
        if iid in ancestors(other):
            if not is_school(new) or is_school(other):
                return False
        elif short_id(other.get('id')) in ancestors(new) and (is_school(other) or not is_school(new)):
            return False
    return True


def without_laboratory_parent(institutions, addresses):
    ids = {short_id(i.get('id')) for i in institutions}
    if not {JPL, CALTECH} <= ids or not addresses:
        return institutions
    caltech = next(i for i in institutions if short_id(i.get('id')) == CALTECH)
    laboratory = next(i for i in institutions if short_id(i.get('id')) == JPL)
    separate = [a for a in addresses if not named(laboratory, [a])]
    if named(caltech, separate):
        return institutions
    return [i for i in institutions if i is not caltech]


def merge(stored, fresh, addresses):
    """The institutions one author should have."""
    if not addresses:
        return stored
    old = {short_id(i.get('id')): i for i in stored}
    new = {short_id(i.get('id')): i for i in fresh}
    # A university stays when the address names an institute that belongs to it.
    owners = set().union(*(ancestors(i) for i in [*stored, *fresh] if named(i, addresses)))
    kept = [i for key, i in old.items()
            if key in new or key in owners or named(i, addresses) or partly_named(i, addresses)]
    doubtful = [i for key, i in old.items() if key not in new and i not in kept]
    result = list(kept)
    for key, institution in new.items():
        record = None if key in old else in_index(institution)
        if (record and short_id(record['id']) not in {short_id(i.get('id')) for i in result}
                and (named(institution, addresses) or named(record, addresses)) and countable(record, result)):
            result.append(record)
    if doubtful and not any(named(i, addresses) for i in result):
        result = [i for i in old.values()] + [i for i in result if i not in kept]
    return without_laboratory_parent(result, addresses)


def same_people(stored, fresh):
    return len(stored) == len(fresh) and all(
        family_key(a.get('author_name') or '') == family_key(b['n'] or '')
        or name_tokens(a.get('author_name') or '') == name_tokens(b['n'] or '')
        for a, b in zip(stored, fresh))


def refresh_work(work, snapshot):
    """Return (outcome, changes) and update the work in place."""
    authors = work.get('authorships') or []
    if any(a.get('affiliation_correction') or a.get('name_correction')
           or a.get('affiliation_source', 'openalex') != 'openalex' for a in authors):
        return 'checked against the paper', []
    if not same_people(authors, snapshot['a']):
        return 'different author list', []
    changes = []
    for position, (author, fresh) in enumerate(zip(authors, snapshot['a'])):
        stored = author.get('institutions') or []
        if not stored and (author.get('raw_affiliations') or author.get('raw_affiliation_strings')):
            continue  # The affiliation map handles printed addresses without a match.
        result = merge(stored, fresh['i'], fresh['r'])
        before, after = ({short_id(i.get('id')) for i in x} for x in (stored, result))
        if before != after:
            author['institutions'] = result
            changes.append((position, sorted(before - after), sorted(after - before)))
    if changes:
        work['matches_refreshed_from'] = 'openalex'
    return ('changed' if changes else 'unchanged'), changes


def snapshot_files(folder):
    return sorted(p for p in Path(folder).iterdir() if p.name.endswith(('.jsonl', '.jsonl.gz')))


def load_snapshot(folder):
    """Work id -> raw line, parsed only when needed. A later file wins, so full author lists can replace cut ones."""
    lines = {}
    for path in snapshot_files(folder):
        opener = gzip.open if path.suffix == '.gz' else open
        with opener(path, 'rt', encoding='utf-8') as handle:
            for line in handle:
                lines[re.match(r'\{"id": ?"(W\d+)"', line)[1]] = line
    return lines


def refresh_file(path, snapshot, apply):
    outcomes, changes, output = Counter(), [], []
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            work = json.loads(line)
            match = re.search(r'W\d+$', str(work.get('id') or ''))
            fresh = snapshot.get(match[0]) if match else None
            if fresh is None:
                outcomes['not in snapshot'] += 1
            else:
                outcome, changed = refresh_work(work, json.loads(fresh))
                outcomes[outcome] += 1
                if changed:
                    line = json.dumps(work, ensure_ascii=False) + '\n'
                    changes.append((match[0], len(work['authorships']), changed))
            output.append(line)
    if apply and changes:
        temporary = str(path) + '.tmp'
        with open(temporary, 'w', encoding='utf-8') as handle:
            handle.writelines(output)
        os.replace(temporary, path)
    return outcomes, changes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--cache-dir', required=True, type=Path)
    parser.add_argument('--snapshot', required=True, type=Path)
    parser.add_argument('--venue', action='append', help='limit to this venue; repeatable')
    parser.add_argument('--report', type=Path, help='write every change as JSON lines')
    parser.add_argument('--apply', action='store_true', help='write the cache; without it nothing changes')
    args = parser.parse_args()
    from cache_store import require_current
    require_current(args.cache_dir)
    snapshot = load_snapshot(args.snapshot)
    outcomes, changed = Counter(), 0
    report = open(args.report, 'w', encoding='utf-8') if args.report else None
    for path in sorted(args.cache_dir.glob('*/*/works.jsonl')):
        venue, year = path.parts[-3], path.parts[-2]
        if args.venue and venue not in args.venue:
            continue
        counts, changes = refresh_file(path, snapshot, args.apply)
        outcomes += counts
        changed += len(changes)
        for work, authors, items in changes if report else ():
            report.write(json.dumps({'venue': venue, 'year': year, 'work': work, 'authors': authors,
                                     'changes': items}) + '\n')
    if report:
        report.close()
    print(', '.join(f'{name} {count:,}' for name, count in outcomes.most_common()))
    print(f'{changed:,} works ' + ('updated' if args.apply else 'would change; nothing was written'))


if __name__ == '__main__':
    main()
