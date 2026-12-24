# Paper drill-down plan

The release builder exports paper evidence for ECE and Earth & Space. The site
shows the paper links when the field's manifest includes a validated export.
Biology needs a separate export from its own aggregator. The ranking credit
rules, areas and venue inclusion stay the same.

## Goal

From an institution's expanded row (and its institution page), let a visitor open
an area and see the papers that produced its count: title, venue, year, DOI link,
and that institution's credit for the paper. Each paper gets a "Report a problem"
link that prefills the DOI. The point is that a reader can check a number and
report a wrong affiliation without asking us.

## Decisions

1. **Layout:** one file per (area, year), with papers stored once and institutions
   pointing at them. Flagship needs no special case (see the trial results).
2. **Titles are stored in the files.** No runtime call to OpenAlex or anyone else.
3. **Keep the file count low.** About 765 files across all three fields.
4. **All three fields are in scope.** ECE and Earth & Space first (shared aggregator),
   then Biology.
5. **Institution pages stay static** and link to the interactive view.

## What exists today

- Published data is aggregated per institution, area and year (`site/data/<area>.json`,
  `site/data/<area>/<venue>.json`). No paper-level data is published.
- Paper-level source data is `cache/<venue>/<year>/works.jsonl` (Git LFS, never packaged).
  Biology's is `cache_biosciences/`, also tracked in Git LFS.
- Credit is decided in `resolve_authorship()` and `process_venues()` in
  [pipeline/aggregate.py](../pipeline/aggregate.py): work-level dedupe and exclusions,
  non-research types dropped, `1/N` per author, split across that author's unique
  credited institutions, aliases applied, Crossref free text resolved through the
  affiliation map. Biology has its own `resolve_authorship()` in `aggregate_biosciences.py`
  (medical-school rollup).
- Releases are hash-gated: `build_release.py` hashes every `.csv`/`.json` it writes
  into `manifest.json`; `promote_release.py` copies only manifest artifacts and deletes
  other JSON; `package_site.py` publishes only files named by `data_files()` and checks
  each hash.

## Trial results (ECE, measured)

A scratch export (`.tmp/paper_trial.py`, not committed) ran the real credit functions
over the committed cache and wrote one file per (area, year).

| Quantity | Value |
|---|---|
| Credited (institution, paper) pairs | 1,386,932, across 9,348 institutions (median: 5 papers) |
| Files | 439 |
| Total gzip, a record per credited pair | 55.9 MB |
| Total gzip, papers stored once (chosen) | 31.6 MB |
| Largest file, papers stored once | 1.56 MB (Interdisciplinary Flagship 2025) |
| Median file, papers stored once | 37 KB |

- **Credit check:** the paper shares reproduced the published `inst-area-year.csv` exactly
  (paper count equal, adjusted count within 1e-4) for 213,241 of 215,506 rows, and the
  rows that differ are explained below.
- **The differing rows were a checkout defect.** All 2,265 were Signal Processing rows in
  seven Interspeech years whose cache entries had been committed as symlinks. Those years
  have since been rebuilt (PR #72), so a rebuild now differs slightly from the published
  counts there until the next release.
- **Why papers are stored once.** A paper with many credited institutions would repeat its
  title for each. Flagship's Nature/Science papers credit many institutions each, so
  storing the paper once cut that area from 27.1 MB to 10.2 MB.
- **Flagship needs no per-institution files.** With papers stored once its largest year is
  1.56 MB, so it uses the same layout as every other area.
- Biology (2.0M pairs, 241 area-year files) and Earth & Space (1.7M pairs, 85 files) are
  estimated from pair counts at the ECE rate. Expect roughly 45 MB and 40 MB gzip. Both get trial
  builds before their phase.

Total across all three fields is roughly 115 MB gzip of new committed JSON, and most of it
is rewritten on each refresh, since a refresh adds the newest year to nearly every area.

## Constraints that shape the design

1. **File count.** Deploys use `wrangler pages deploy`, which caps files per deployment
   (as I understand it 20,000 on the free plan). The decision is to keep the count low
   regardless: 439 + 85 + 241 = 765 new files.
2. **Repository size.** CI works from committed files, so these files are committed JSON,
   re-committed on every refresh. See the total above; the first release should measure
   the real history cost.
3. **Credit must match.** The drill-down must reproduce the published counts exactly, not
   approximate them from a second implementation of the credit rules.
4. **Release gates.** New files need manifest hashes, a promote path, a packaging entry and
   verification, like every other published dataset.

## Design

### 1. One credit path, two outputs

Refactor so `process_venues()` (or a function it calls) can yield, for each credited
(institution, paper), the same `share` it adds to `inst_area_year`. The paper export
consumes that stream. It must not re-implement filtering or attribution. The aggregation
cache is fingerprinted per venue, so the new output joins the cached payload and is
invalidated with it. (The scratch trial re-implemented the loop only to measure; it reused
`resolve_authorship()` and the dedupe keys, and matched everywhere the cache was intact.)

### 2. File layout and schema

`data/papers/<area>/<year>.json` is a release artifact. Each paper is recorded as
`[recordKey, title, venueKey, byline, sourceUrl]`. The institution index records
`[paperIndex, share, creditedBylinePositions]`, sorted by share, with credit
rounded to ten decimal places. The record key gives the DOI when available and
falls back to the provider or cache record identity. For records without a DOI,
the site links to proceedings or the provider record when available.

### 3. Client

Clicking a subfield's paper count opens the latest year with papers for that
school and selection. The year picker loads one area-year at a time. The list
uses the enabled venues and initially displays up to 50 results. Institution
pages link directly to the selected subfield. Each paper includes its credited
authors and a correction link prefilled with the paper and institution.

## Verification gates

Deterministic, run in `build_release.py` / `verify.py` for every promoted field:

1. For every (institution, area, year) the paper files' shares sum to `inst-area-year`
   adjusted count and the paper count equals `pub_count`. Zero mismatches allowed. The
   trial already passes this for every ECE row whose cache was then present.
2. Same by venue against `inst-venue-year`.
3. Every record's DOI and title exist in the source cache record it came from.
4. Manifest hashes cover every new file; `package_site.py` fails on a missing or
   unlisted `data/papers/` file.
5. Seeded random audit (per [verify-data](../.agents/skills/verify-data/SKILL.md)):
   sample papers and confirm the credited institution against the source authorships.

## Rollout

1. **ECE and Earth & Space** (shared `aggregate.py` and `cache/`): export, gates, client.
2. **Biology**: its own aggregator, with the medical-school rollup, so its export and
   gates are done separately, after phase 1 proves out.

Each phase lands through a normal release (`build_release.py`, then `promote_release.py`)
and an approved PR. This work adds no new data collection, so no field is refreshed by it.
The release report must still state, per field, that it is retained.
