# Turkish localization review

## 2026-12-24 · Preview

The `/tr/` pilot covers rankings in all three fields, methodology, data coverage,
the institution directory and profiles, and the 404 page. Codex drafted and
checked the catalog against the English source. Independent review is pending.
No fluent speaker has reviewed the wording.

Search folds dotted and dotless i using Turkish casing for localized aliases. Canonical English search still uses English casing. Region names already sort using Turkish collation. Ranking ties retain their existing order. Uppercase type badges use the document language.

The [institution name registry](../../site/locales/institutions.json) records the
official sources and aliases against published OpenAlex IDs. Institutions without
a verified local name display their English name.

- [x] Every public page type is translated and catalog validation passes (109 preview pages)
- [ ] The user chose the review models for this run
- [ ] A reviewer from a different model family checked the rendered pages and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules (draft author's check)
- [x] Each local university name has an official source; the rest use English
- [x] Chromium preview checks passed, including desktop and mobile screenshots for each field, localized and English search, filter preservation, and the localized 404
- [x] Fluent-speaker review recorded as not done
- [ ] The user approved publication
- [ ] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [ ] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [ ] The CI commands and browser suite pass on the published build
- [ ] The publication PR is open; merging it deploys the edition
- [ ] After the merge, the live edition, its language menu, and its 404 page work
