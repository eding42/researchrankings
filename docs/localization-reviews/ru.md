# Russian localization review

## 2026-12-24 · Preview

The `/ru/` pilot covers rankings in all three fields, methodology, data coverage,
the institution directory and profiles, and the 404 page. Codex drafted and
checked the catalog against the English source. Independent review is pending.
No fluent speaker has reviewed the wording.

Variable counts use labels such as «Статьи: {count}» or parenthetical counts. These forms work with all Russian plural categories.

The [institution name registry](../../site/locales/institutions.json) records the
official sources and aliases against published OpenAlex IDs. Institutions without
a verified local name display their English name.

## 2026-12-24 review

The user chose Claude Sonnet 5.6 (high effort) to review the GPT-6.2 draft. It read the catalog against the English source and inspected Chromium pages at 320, 390 and 1280 px. This is an AI review; no fluent speaker has read the wording.

Fixed: the Earth & Space rule for multidisciplinary journals was missing a comma, the facility badge read as "infrastructure", the rank-change note lost its comparison, countries were called regions, and two table headings were cut off on phones. Added four university names, each found on the cited official page. MIPT keeps its English name because its site could not be opened.

Second review, 2026-12-25: the user chose Gemini 4 Neon (high) to check Claude's corrections. It passed every corrected line and added university name, then skimmed the rest of the catalog. It asked for one fix: four sentences gave each paper one "балл", the word the site uses for Score. They now say "единицу". Static pages now group digits and mark decimals the way the interactive table does. Neon read the text and the code that shows it, not rendered pages; Claude checked those in Chromium.

- [x] Every public page type is translated and catalog validation passes (109 preview pages)
- [x] The user chose the review models for this run
- [x] A reviewer from a different model family checked the text and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules (draft author's check)
- [x] Each local university name has an official source; the rest use English
- [x] Chromium preview checks passed, including desktop and mobile screenshots for each field, localized and English search, filter preservation, and the localized 404
- [x] Fluent-speaker review recorded as not done
- [x] The user approved publication
- [x] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [x] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [x] The CI commands and browser suite pass on the published build
- [ ] The publication PR is open; merging it deploys the edition
- [ ] After the merge, the live edition, its language menu, and its 404 page work
