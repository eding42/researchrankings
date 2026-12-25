# Brazilian Portuguese localization review

## 2026-12-24 pilot

The `/pt-br/` preview covers ECE, Biology, and Earth & Space rankings, the methodology and coverage pages, the institution directory and profiles, and the 404 page.

Drafted and checked against the English source in Codex using GPT-6.2. The independent review is pending. No fluent speaker has reviewed the wording. Brazilian Portuguese uses `pt-BR`. The browser language matcher also offers it for `pt-PT`. Review the wording for courtesy appointments.

The Chromium preview checked 10 page templates at 320, 390, and 1280 px. It exercised language and region offers, the language menu, shared filters, the localized 404, both institution-name forms in ranking and comparison search, and the expanded institution view. I inspected 20 phone and desktop screenshots for this edition. A package test simulates publication and checks 108 sitemap URLs and alternate links for the edition.

The catalog retains the English publication-credit rules, the geometric mean formula, and each field’s inclusion rules. Official publication names use their source spelling. The verified localized institution name is [Universidade de São Paulo (I17974374)](https://www5.usp.br/institucional/a-usp/). Its ID and country match all three field registries. Institution names without a verified entry use their registry names.

## 2026-12-24 review

The user chose Claude Sonnet 5.6 (high effort) to review the GPT-6.2 draft. It read the catalog against the English source and inspected Chromium pages at 320, 390 and 1280 px. This is an AI review; no fluent speaker has read the wording. The corrected text comes from Claude, so a model from another family still has to check it.

Fixed: "change" and "source" used the wrong word, the regional ranking label was ungrammatical for many countries, and two table headings were cut off on phones. Added five university names, each found on the cited official page.

- [x] Every public page type is translated and catalog validation passes
- [x] The user chose the review models for this run
- [ ] A reviewer from a different model family checked the rendered pages and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules
- [x] Each local university name has an official source; the rest use English
- [x] The browser suite passed for this locale, and desktop and mobile screenshots were inspected
- [x] Fluent-speaker review: recorded as not done
- [ ] The user approved publication

- [ ] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [ ] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [ ] The CI commands and browser suite pass on that build
- [ ] The PR is open; merging it deploys the edition
- [ ] After the merge, the live edition, its language menu, and its 404 page work
