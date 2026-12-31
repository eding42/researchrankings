# Random audits and stale-affiliation checks

Sampling is seeded (replayable) and judged blind (the judge cannot agree with the current answer by copying it).

## Affiliation map: how often is it wrong?

```bash
python3.12 pipeline/audit_map_sample.py draw --field <id> --seed <new seed> --size 300
# judge every .tmp/map-audit/<id>/seed-<seed>/blind-batch-*.json, save decisions-NN.json beside them
python3.12 pipeline/audit_map_sample.py score --field <id> --seed <seed>
```

Fields share one map, and `draw` samples only the rows the field's papers use. The map serves authors OpenAlex gave no institution, which is most of ECE's conference papers but almost no credit in Biology or Earth & Space. When `draw` finds little or nothing to judge, use `audit_credit_paths.py --field <id>`, which samples credited authors whichever way they were resolved.

The sample is stratified: **credit** (drawn in proportion to the credit a string carries; this stratum alone estimates misassigned credits), **short** strings, **manual** rows, rows with **no academic evidence**, rows **not credited** (the false-negative direction), and **unmatched** rows.

`score` writes `data/reports/map-audit-<id>-<date>-seed<seed>.md` and `disagreements.json` in adjudication format without applying changes.
- Above 3% credit-weighted error, `score` exits `2` and the map is not promotable.
- Review `disagreements.json` with `adjudicate-affiliations`, dry-run, then apply.
- Add a trap row in `data/adjudication-traps.csv` or a new rule for every confirmed error.
- **Use a fresh seed after fixing.** Re-scoring a repaired sample measures nothing.

**Judging contract:** Give a judge one blind batch (`key` and `raw_affiliation` only), have it search locally with `python3.12 pipeline/adjudication.py search "<name>"`, and return JSON only:

```json
[{"key": "...", "decision": "education", "institution_id": "I...", "evidence": "...", "decided_by": "<model>"}]
```

`decision` is `education` (with `institution_id`), `noneducation`, or `unresolved`. Never show a judge the map's answer, the stratum, or a previous verdict. Escalate unresolved disagreements to a stronger model or the user.

## Bylines: are authors in the right places?

```bash
python3.12 pipeline/audit_bylines.py --field <id> --seed <seed> --size 200
```

Compares a random sample of cached bylines against Crossref's publisher-deposited author list, position by position (`exact`, `reordered`, `names_differ`, `cache_short`, `cache_long`, `different`). Exits `2` when more than 5% mismatch. Inspect examples before acting (Crossref sometimes stores single-letter family names).

## Stale affiliations and negative list

```bash
python3.12 pipeline/check_stale_affiliations.py --field <id>
```

Measures how many all-empty OpenAlex-native works have since gained affiliations (read-only). To repair, run `python3.12 pipeline/refresh_openalex_affiliations.py --field <id> --pilot 200`, then `--apply` (accepts updates only when the author list matches position by position), then normalize, adjudicate, and re-verify.

Stored matches also age: OpenAlex corrects some and breaks others. `python3.12 pipeline/refresh_matches.py --cache-dir <cache> --snapshot <dir>` compares them with a newer copy and accepts a change only where the printed address supports it. Copying OpenAlex wholesale would lose correct matches such as "Cavendish Laboratory, Cambridge". Read a sample of the added, removed and replaced schools and the largest losers before `--apply`.

`.backfill-negative.txt` in the cache records DOIs OpenAlex once lacked so `backfill_openalex.py` skips them. After a new year's proceedings land or when a venue-year's coverage collapses, probe a sample of its negatives and clear stale entries.
