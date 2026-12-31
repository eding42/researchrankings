---
name: verify-data
description: Verify the data we collect end to end — harvest, authors and bylines, affiliation mappings, dropped credit, aggregates, and the release — with deterministic checks plus seeded random audits against independent judges. Use after any harvest, backfill, normalizer run, adjudication, or aggregation, and before promoting any release.
---

# Verify data

Answers whether what reaches the rankings matches what publishers printed across six layers:
1. Rules per stage (`verify.py` phases 1–3)
2. Credit-ranked global audit (`verify.py --phase 4`, `verify_global.py`)
3. Author byline integrity (`verify.py --phase 5`, `verify_authors.py`)
4. Dropped-credit accounting (`dropped_credit.py`, reported in phase 4)
5. Seeded blind random audits (`audit_map_sample.py`, `audit_bylines.py`, `check_stale_affiliations.py`)
6. Release diff (`compare_aggregates.py`, snapshots)

Every check that weighs credit asks the field's own rules (`pipeline/credit_rules.py`: credited types, units, aliases), so a finding means the same thing in each field. Run each check for every field you promote.

Read [phases and severity](references/phases-and-severity.md) for per-phase checks, thresholds, always-flag policy, and blind spots. Read [random audits](references/random-audits.md) for seeded map/byline/stale-affiliation procedures.

## When to run what

| After | Run |
|---|---|
| Harvest or re-harvest | `verify.py --field <id> --phase 1`, then `--phase 5`; `audit_bylines.py` on new venue-years |
| `backfill_openalex.py --apply` | `verify.py --field <id> --phase 1` then `--phase 5`; compare area totals |
| Normalizer run | `verify.py --field <id> --phase 2`, `adjudication.py check` |
| Adjudication `apply` or `replay` | `adjudication.py check`, `verify.py --field <id> --phase 4` |
| Affiliation or author changes | `audit_map_sample.py` with a **fresh seed** |
| `aggregate.py` or `build_release.py` | `verify.py --field <id> --all --cache-dir <cache> --data-dir <candidate> --report` |

## Which checker for which question

| Question | Command |
|---|---|
| Is a staged refresh sound? | `python3.12 pipeline/verify.py --field <id> --all --cache-dir <cache> --data-dir <candidate> --report` |
| What reader-visible errors move most credit? | `python3.12 pipeline/verify.py --field <id> --phase 4` |
| Are bylines right? | `python3.12 pipeline/verify.py --field <id> --phase 5` then `python3.12 pipeline/audit_bylines.py --field <id>` |
| Where does dropped credit go? | `python3.12 pipeline/dropped_credit.py --field <id>` |
| Is the affiliation map trustworthy? | `python3.12 pipeline/adjudication.py check` and `audit_map_sample.py draw --field <id>` |
| Are cached OpenAlex affiliations stale? | `python3.12 pipeline/check_stale_affiliations.py --field <id>` (repair via `refresh_openalex_affiliations.py --field <id>`) |
| Is one paper counted twice, or a correction counted as a paper? | `python3.12 pipeline/find_repeated_papers.py` (all fields; `--fetch-notices` first, `--apply` after reading the proposals) |
| Did an ML edition meet its gates? | `python3.12 pipeline/harvest_ml.py --venue <v> --year <y> --stage gates` |
| Would rankings change, and why? | `python3.12 pipeline/compare_aggregates.py --reference <ref> --candidate <cand>` |

`verify.py` is read-only by default. It compares every field with the snapshots beside that field's published data. Pass `--update-snapshots` only for a reviewed candidate, where the new baseline waits until promotion installs it, or right after a promotion; it refuses on critical findings, and on high ones unless `--accept-high` states you reviewed them. It needs `--all`, because a baseline from part of a field would hide regressions in the rest. `--report` writes the full detail file to `data/reports/verify-<field>-YYYY-MM-DD.md`.

## How to read a run

1. **Compare against the previous run, not zero.** Known external gaps (e.g., pre-2021 IEEE Crossref metadata) stay flagged on every run so new regressions cannot hide; `verify.py` exits `2` whenever critical or high findings exist. Diff the `--report` against the baseline.
2. **Check magnitude, not just order.** Compare adjusted totals per area against the last release (use low-gap areas like `comms` / `inftheory` as controls) and check `dropped_credit.py`.
3. **Treat `known-strong.json` zeroes as data bugs.** Never edit `known-strong.json`, defaults, or thresholds to clear a failure.
4. **Distinguish valid drops from bugs.** `[drop/retyped]` and `[drop/untyped]` are bugs; company/hospital exclusions are intentional for `education`-only fields.
5. **Turn random-audit catches into rules or traps** in `data/adjudication-traps.csv`.

## Gate before promotion

Run on the candidate in order:
1. `verify.py --field <id> --all --cache-dir <cache> --data-dir <candidate> --report`: no critical findings and no unexplained high findings absent from unchanged `main`.
2. `adjudication.py check`: every trap passes.
3. `audit_map_sample.py draw --field <id>` with a fresh seed: credit-weighted error rate <= 3%. Biology and Earth & Space take almost all credit from OpenAlex rather than the map; when `draw` finds little or nothing to judge, sample with `audit_credit_paths.py --field <id>` instead.
4. `audit_bylines.py --field <id>`: mismatched bylines <= 5%.
5. `compare_aggregates.py` against live data: every credit change explained; coverage has not dropped > 5 points; no `known-strong` at zero; default-on top-20 membership change <= 10% without documented cause.

## After fixing

1. Rerun the affected phase and rebuild/re-split into the candidate directory (`build_release.py` or `split.py --field <id> --out <candidate>`). Never write straight into `site/data` (follow `docs/refresh-runbook.md`).
2. Write a brief report: what was flagged, fixed, or accepted, and before/after totals for affected areas.
