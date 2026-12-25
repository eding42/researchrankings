# Persian localization review

## 2026-12-24 · Preview

The `/fa/` pilot covers rankings in all three fields, methodology, data coverage,
the institution directory and profiles, and the 404 page. Codex drafted and
checked the catalog against the English source. Independent review is pending.
No fluent speaker has reviewed the wording.

Pages read right to left. Timelines retain their left-to-right chronological
axis, so the keyboard arrows continue to move in the direction of the chart.
Formulae and data values use Latin digits. This keeps years, ranks, scores,
dates, and examples consistent across static and interactive content. Display
dates use the Gregorian calendar to match the site's publication years.
Names, paper titles and interpolated values use bidirectional isolation where
they appear alongside Persian text.

The [institution name registry](../../site/locales/institutions.json) records the
official sources for the University of Tehran, Amirkabir University of
Technology and Isfahan University of Technology. Institutions without a verified
local name display their English name.

## 2026-12-24 review

The user chose Claude Sonnet 5.6 (high effort) to review the GPT-6.2 draft. It read the catalog against the English source and inspected Chromium pages at 320, 390 and 1280 px. This is an AI review; no fluent speaker has read the wording.

Fixed: search now accepts the yeh and kaf typed on Arabic keyboards, two notes no longer blur how areas and hidden institutions count, two table headings no longer overlap or scroll sideways on phones, and the coverage page keeps its earlier height in every language. Added four university names, each found on the cited official page. The University of Tehran page showed a bot check; its [press site](https://press.ut.ac.ir/) confirms the spelling. The coverage table follows the page and runs right to left, unlike the interactive timelines.

Second review, 2026-12-25: the user chose Gemini 4 Neon (high) to check Claude's corrections. It passed every corrected line and added university name, then skimmed the rest of the catalog. It asked for no fixes. It could not open the University of Tehran page either. Neon read the text and the code that shows it, not rendered pages; Claude checked those in Chromium.

- [x] Every public page type is translated and catalog validation passes (109 preview pages)
- [x] The user chose the review models for this run
- [x] A reviewer from a different model family checked the text and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules (draft author's check)
- [x] Each local university name has an official source; the rest use English
- [x] Chromium preview checks passed, including desktop and mobile screenshots for each field, localized and English search, keyboard year controls, tooltips, comparison, paper details, and the 404
- [x] Fluent-speaker review recorded as not done
- [x] The user approved publication
- [x] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [x] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [x] The CI commands and browser suite pass on the published build
- [ ] The publication PR is open; merging it deploys the edition
- [ ] After the merge, the live edition, its language menu, and its 404 page work
