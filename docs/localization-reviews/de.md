# German localization review

## 2026-12-24 pilot

The `/de/` preview covers ECE, Biology, and Earth & Space rankings, the methodology and coverage pages, the institution directory and profiles, and the 404 page.

Drafted and checked against the English source in Codex using GPT-6.2. The independent review is pending. No fluent speaker has reviewed the wording. Review the German wording for courtesy appointments and the distinction between publication credit and score.

The Chromium preview checked 10 page templates at 320, 390, and 1280 px. It exercised language and region offers, the language menu, shared filters, the localized 404, both institution-name forms in ranking and comparison search, and the expanded institution view. I inspected 20 phone and desktop screenshots for this edition. A package test simulates publication and checks 108 sitemap URLs and alternate links for the edition.

The catalog retains the English publication-credit rules, the geometric mean formula, and each field’s inclusion rules. Official publication names use their source spelling. The verified localized institution name is [Technische Universität München (Technical University of Munich, I62916508)](https://www.tum.de/ueber-die-tum). Its ID and country match all three field registries. Institution names without a verified entry use their registry names.

## 2026-12-24 review

The user chose Claude Sonnet 5.6 (high effort) to review the GPT-6.2 draft. It read the catalog against the English source and inspected Chromium pages at 320, 390 and 1280 px. This is an AI review; no fluent speaker has read the wording.

Fixed: "change" and "source" used the wrong word, and table headings were cut off on phones. "TU München" now finds the university. Added six university names, each found on the cited official page.

Second review, 2026-12-25: the user chose Gemini 4 Neon (high) to check Claude's corrections. It passed every corrected line and added university name, then skimmed the rest of the catalog. It asked for two fixes: the North America and Latin America filters now name the countries they cover, as the English does. It noted that the Swiss University of Fribourg shares the German name "Universität Freiburg"; that university has no German name here, and the country badge tells them apart. "Ausgewählte" stays as the word for selective journals. Static pages now group digits and mark decimals the way the interactive table does. Neon read the text and the code that shows it, not rendered pages; Claude checked those in Chromium.

- [x] Every public page type is translated and catalog validation passes
- [x] The user chose the review models for this run
- [x] A reviewer from a different model family checked the text and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules
- [x] Each local university name has an official source; the rest use English
- [x] The browser suite passed for this locale, and desktop and mobile screenshots were inspected
- [x] Fluent-speaker review: recorded as not done
- [x] The user approved publication

- [x] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [x] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [x] The CI commands and browser suite pass on that build
- [ ] The PR is open; merging it deploys the edition
- [ ] After the merge, the live edition, its language menu, and its 404 page work
