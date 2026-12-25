#!/usr/bin/env python3
"""Find records that repeat a paper already counted, in every field's cache.

A correction, a program abstract or a second index entry often carries the
title and authors of the full paper, so it earns the same credit again. Two
kinds of record are proposed for data/excluded-works.csv:

  * notices that Crossref links to the paper they update (--fetch-notices);
  * records with the title, author count and author names of another record in
    the same venue, when one of the rules in `repeat_of` says which is the copy.

Repeats that no rule explains are listed, never excluded: numbered series and
annual updates share titles and authors too.

    python3.12 pipeline/find_repeated_papers.py --fetch-notices
    python3.12 pipeline/find_repeated_papers.py --out .tmp/repeats
    python3.12 pipeline/find_repeated_papers.py --out .tmp/repeats --apply
"""
import argparse
import collections
import csv
import datetime
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aggregate
from cache_store import require_current
from fields import get_field, list_field_ids
from front_matter import doi_of, is_research
from workkey import record_key, short_id, work_key

ROOT = Path(__file__).resolve().parents[1]
FIELDS = [get_field(field_id) for field_id in list_field_ids()]
NOTICES = ROOT / ".tmp" / "crossref-notices.json"
DETAILS = ROOT / ".tmp" / "openalex-lengths.json"
AGENT = {"User-Agent": "research-rankings-data-check/1.0"}
COLUMNS = ("work_key", "venue", "year", "title", "n_authors", "type", "reason", "decided_by", "decided_on")
NOT_NOTICES = {"new_version", "new_edition", "clarification"}
# Repositories and data archives also hold copies of published papers.
REPOSITORY = re.compile(r"10\.(?:48550|5281|3204|18154|15120|3929|5167|7907|17863|14279|3990|21203|15488)/")
MIN_TITLE = 15
NAME_SHARE = 0.8


def fetch(url, attempts=6):
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers=AGENT)
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except Exception as error:  # noqa: BLE001 - retried, then raised
            if attempt == attempts - 1:
                raise
            time.sleep(int((getattr(error, "headers", None) or {}).get("Retry-After") or 5 * (attempt + 1)))


def openalex(path, **query):
    query["api_key"] = os.environ["OPENALEX_API_KEY"]
    return fetch(f"https://api.openalex.org/{path}?" + urllib.parse.urlencode(query))["results"]


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(value, ensure_ascii=False))
    partial.replace(path)


def fetch_notices():
    """Every update notice in each registered journal. Resumes if interrupted."""
    sources = {}
    for field in FIELDS:
        for area in json.loads(Path(field.areas_path).read_text())["areas"].values():
            for venue in area["venues"]:
                if venue["kind"] == "journal":
                    sources.update((s, venue["key"]) for s in venue["openalex_ids"] if s.startswith("S"))
    issns, ids = {}, sorted(sources)
    for start in range(0, len(ids), 50):
        for row in openalex("sources", **{"filter": "ids.openalex:" + "|".join(ids[start:start + 50]),
                                          "select": "id,issn", "per-page": 100}):
            issns[short_id(row["id"])] = row["issn"] or []
    found = json.loads(NOTICES.read_text()) if NOTICES.exists() else {}
    for source in ids:
        key = f"{sources[source]}|{source}"
        if key in found or not issns.get(source):
            continue
        rows, cursor = [], "*"
        while True:
            page = fetch("https://api.crossref.org/works?" + urllib.parse.urlencode({
                "filter": ",".join(["is-update:true", "from-pub-date:2004-06"] + [f"issn:{i}" for i in issns[source]]),
                "select": "DOI,update-to", "rows": 1000, "cursor": cursor}))["message"]
            rows += [[x["DOI"], [[u["DOI"], u.get("type")] for u in x.get("update-to", [])]] for x in page["items"]]
            if len(page["items"]) < 1000:
                break
            cursor = page["next-cursor"]
        found[key] = rows
        save(NOTICES, found)
        time.sleep(1.2)
    print(f"{sum(map(len, found.values())):,} notices in {len(found)} journals -> {NOTICES}")


def load_notices():
    """Notice DOI -> (DOI of the paper it updates, kind of notice)."""
    if not NOTICES.exists():
        sys.exit(f"{NOTICES} is missing; run --fetch-notices first")
    found = {}
    for rows in json.loads(NOTICES.read_text()).values():
        for doi, updates in (row[:2] for row in rows):
            for update in updates:
                target, kind = update[0].lower(), (update[1] or "correction").lower()
                if target != doi.lower() and kind not in NOT_NOTICES:
                    found.setdefault(doi.lower(), (target, kind))
    return found


def words(text):
    text = unicodedata.normalize("NFKD", re.sub(r"<[^>]+>", "", text or ""))
    return re.sub(r"[^a-z0-9]+", " ", text.encode("ascii", "ignore").decode().lower()).strip()


def scan(venue_dir, notices, excluded):
    """Credited records of one venue that are notices, and groups that repeat."""
    venue, listed, titles, seen = venue_dir.name, [], collections.defaultdict(list), set()
    for path in sorted(venue_dir.glob("*/works.jsonl")):
        year = int(path.parent.name)
        with path.open() as lines:
            for work in map(json.loads, lines):
                identity, authors = record_key(work, venue, year), work.get("authorships") or []
                if identity in seen:
                    continue
                seen.add(identity)
                key = work_key(work, venue, year)
                if not authors or key in excluded or not is_research(work, venue):
                    continue
                record = {
                    "key": key, "venue": venue, "year": year, "doi": doi_of(work), "id": short_id(work.get("id")),
                    "title": work.get("title") or "", "authors": len(authors), "type": work.get("type") or "",
                    "affiliated": any(a.get("institutions") or aggregate.raw_affiliations(a) for a in authors),
                    "biblio": work.get("biblio"), "references": work.get("referenced_works_count"),
                }
                if record["doi"] in notices:
                    listed.append(record)
                    continue
                title = words(work.get("title"))
                if len(title) >= MIN_TITLE:
                    names = [set(words(a.get("author_name")).split()) for a in authors]
                    titles[title, len(authors)].append((record, names))
    groups = []
    for rows in titles.values():
        first = rows[0][1]
        same = [record for record, names in rows
                if sum(bool(a & b) for a, b in zip(names, first)) >= NAME_SHARE * len(first)]
        if len(same) > 1:
            groups.append(same)
    return listed, groups


def add_lengths(groups):
    """Fill in page numbers and reference counts that the cache does not keep."""
    known = json.loads(DETAILS.read_text()) if DETAILS.exists() else {}
    records = [r for group in groups for r in group if r["biblio"] is None and re.fullmatch(r"W\d+", r["id"])]
    missing = sorted({r["id"] for r in records} - set(known))
    for start in range(0, len(missing), 100):
        batch = missing[start:start + 100]
        rows = openalex("works", **{"filter": "ids.openalex:" + "|".join(batch), "per-page": 100,
                                    "select": "id,biblio,referenced_works_count"})
        known.update({i: [None, None] for i in batch})
        known.update({short_id(r["id"]): [r["biblio"], r["referenced_works_count"]] for r in rows})
    save(DETAILS, known)
    for record in records:
        record["biblio"], record["references"] = known[record["id"]]


def page_range(record):
    pages = record["biblio"] or {}
    return pages.get("first_page"), pages.get("last_page")


def length(record):
    """Pages, or None when the numbers are article numbers such as e150."""
    first, last = (str(page or "") for page in page_range(record))
    if not (first.isdigit() and last.isdigit()):
        return None
    pages = int(last) - int(first) + 1
    return pages if 0 < pages < 200 else None


def repeat_of(record, paper):
    """Why `record` is a copy of, or a notice about, `paper`; None if unclear."""
    doi, other = record["doi"], paper["doi"]
    pages, full = length(record), length(paper)
    gap = record["year"] - paper["year"]
    if other and doi != other and doi.startswith(other) and re.fullmatch(r"(?:e|c\d*|\.\d|_\d|[a-z]?\d{4,}c)", doi[len(other):]):
        return "notice whose DOI extends that of the paper it corrects"
    if doi == other + ".eor":
        return "early online record of a paper published under the DOI without .eor"
    if doi.startswith("10.1109/cvprw.2009.") and doi.replace("cvprw", "cvpr") == other:
        return "second IEEE record of a CVPR 2009 paper"
    if pages and full and gap >= 0 and (pages <= 2 and full >= 4 or pages <= 3 and full >= 10):
        return f"item of {pages} page(s) that repeats the title and authors of a full paper"
    if pages == 1 and full and full >= 4 and gap == -1:
        return "one-page summary of a paper printed in full the next year"
    if pages and pages <= 2 and record["references"] == 0 and (paper["references"] or 0) >= 5 and gap >= 0 \
            and (full is None or full > pages):
        return "short item without references that repeats the title and authors of a full paper"
    if doi and other and paper["affiliated"] and not record["affiliated"] and gap >= 0 and record["authors"] > 1:
        return "later record without affiliations that repeats the title and authors of a full paper"
    if not doi and not other and paper["affiliated"] and not record["affiliated"] and abs(gap) <= 2:
        return "index record without DOI or affiliations of a paper already counted"
    if other and not REPOSITORY.match(other) and abs(gap) <= 1 and (not doi or REPOSITORY.match(doi)):
        return "repository or index record of a paper already counted"
    if record["venue"] == "vlsi-circuits" and gap == -3 and not doi and not other:
        return "record of a 2009 paper that is misdated 2006"
    same_length = pages and pages == full and pages >= 3
    if same_length and page_range(record) == page_range(paper) and abs(gap) <= 1:
        first = (not record["affiliated"], record["year"], doi) > (not paper["affiliated"], paper["year"], other)
        return "second record with the same pages" if first else None
    volumes = [(r["biblio"] or {}).get("volume") for r in (record, paper)]
    if same_length and all(volumes) and gap in (0, 1) and (gap or doi > other) \
            and record["references"] == paper["references"] and (record["references"] or 0) >= 5:
        return "reprint with the same length and reference list"
    if doi.startswith("10.1109/infocom.2006.") and other.startswith("10.1109/infcom.2005.") and pages == full:
        return "INFOCOM 2005 paper recorded again under 2006"
    if doi and other and doi.split("/")[0] != other.split("/")[0] and gap == 0 and record["venue"] in ("cleo", "dac"):
        copy = (not record["affiliated"], doi) > (not paper["affiliated"], other)
        return "second publisher's record of the same conference paper" if copy else None
    return None


def resolve(group):
    """Split one group into (record, paper it repeats, reason) and the rest."""
    copies, gone = [], set()
    for record in group:
        for paper in group:
            if paper is record or paper["key"] in gone or paper["key"] == record["key"]:
                continue
            reason = repeat_of(record, paper)
            if reason:
                gone.add(record["key"])
                copies.append((record, paper, reason))
                break
    return copies, [r for r in group if r["key"] not in gone]


def name(record):
    return f"https://doi.org/{record['doi']}" if record["doi"] else record["key"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fetch-notices", action="store_true", help="download Crossref's update notices and stop")
    parser.add_argument("--out", type=Path, default=ROOT / ".tmp" / "repeats")
    parser.add_argument("--apply", action="store_true", help="append the proposals to data/excluded-works.csv")
    parser.add_argument("--decided-by", default="find_repeated_papers.py")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.fetch_notices:
        return fetch_notices()

    notices, excluded = load_notices(), aggregate.load_exclusions()
    roots = sorted({Path(field.cache_path) for field in FIELDS})
    for root in roots:
        require_current(root)
    venues = [d for root in roots for d in sorted(root.iterdir()) if d.is_dir()]
    listed, groups = [], []
    with ProcessPoolExecutor(args.workers) as pool:
        for found, same in pool.map(scan, venues, [notices] * len(venues), [excluded] * len(venues)):
            listed += found
            groups += same
    add_lengths(groups)
    today, rows, unclear = datetime.date.today().isoformat(), {}, []
    for record in listed:
        target, kind = notices[record["doi"]]
        rows[record["key"]] = (record, f"Crossref lists it as a notice ({kind.replace('_', ' ')}) about https://doi.org/{target}")
    for group in groups:
        copies, rest = resolve(group)
        for record, paper, reason in copies:
            rows.setdefault(record["key"], (record, f"{reason}: {name(paper)}"))
        if len(rest) > 1:
            unclear.append(rest)

    args.out.mkdir(parents=True, exist_ok=True)
    proposals = [{"work_key": key, "venue": r["venue"], "year": r["year"], "title": r["title"], "n_authors": r["authors"],
                  "type": r["type"], "reason": reason, "decided_by": args.decided_by, "decided_on": today}
                 for key, (r, reason) in sorted(rows.items(), key=lambda item: (item[1][0]["venue"], item[1][0]["year"], item[0]))]
    with (args.out / "proposed.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(proposals)
    with (args.out / "unclear.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("group", "venue", "year", "record", "first_page", "last_page", "references", "title"))
        for number, group in enumerate(unclear, 1):
            writer.writerows((number, r["venue"], r["year"], name(r), *page_range(r), r["references"], r["title"]) for r in group)
    kinds = collections.Counter(re.split(r" about |: ", row["reason"])[0] for row in proposals)
    for kind, count in kinds.most_common():
        print(f"{count:6,}  {kind}")
    print(f"{len(proposals):,} proposed, {len(unclear):,} groups unclear -> {args.out}")
    if args.apply:
        with open(aggregate.EXCLUDED_CSV, "a", newline="") as handle:
            csv.DictWriter(handle, COLUMNS, lineterminator="\r\n").writerows(proposals)
        print(f"appended to {aggregate.EXCLUDED_CSV}")


if __name__ == "__main__":
    main()
