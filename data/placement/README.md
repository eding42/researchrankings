# Faculty PhD origins

Where the faculty in `data/faculty/` earned their doctorates. This dataset is not published on the
site and does not affect rankings.

| File | Contents |
| --- | --- |
| `leads.jsonl`, `leads-manifest.json` | One row per faculty member, built from the accepted rosters |
| `claims/<school>.jsonl` | Append-only evidence: source URL, quote and extracted degree; later claims can supersede earlier ones |
| `discovered-links.jsonl` | ORCID, CV and personal-site links found while collecting |
| `verifications.jsonl` | Review verdicts per claim |
| `phd-institution-aliases.csv` | Reviewed institution names beyond the shared affiliation map |
| `state.jsonl`, `unmatched-institutions.csv` | Generated from the files above |

Run `python3.12 pipeline/placement_run.py -h` for the collection and review commands. After any
change, `placement_run.py build --write` regenerates the last row.

## Claim fields

- `step`: where the claim came from: `api`, `profile`, `links`, `search` or `review`.
- `extraction_method`: a parsing `rule:*`, an ORCID or Wikidata lookup, `web_research` by the
  language model in `model`, or a `review_correction`.
- `supersedes`: earlier claims this one replaces. Empty fields are left out.

Each verdict names its `reviewer` and `method`: `agreement` between two models, a `tiebreak`, a
`single` review, a check of the `live_page`, or a `homonym_check`. The reviewer is `unrecorded` for
84 verdicts whose original files did not name one.

## What counts

Italian engineering doctorates (Dr. Ing., Dr. Eng.) from before Italy introduced the research
doctorate count as doctorates.

## Limits

- It covers current faculty at the schools in `leads-manifest.json`, so it is not a placement rate.
- Verdicts come from language-model reviewers, not people. Filter on `verification`: `unverified`
  and `unclear` degrees need review before any published use.
- `first_faculty_year` is mostly empty.
- Emails and phone numbers are removed from quotes and notes when claims are stored.
