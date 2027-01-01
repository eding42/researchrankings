---
name: add-language
description: Add or update a ResearchRankings interface language through the locale catalog, sourced university names, independent review, and packaged preview.
---

# Add a ResearchRankings language

Follow these six steps for each new or updated locale. A locale covers the site's public pages under its language path. Use the packager's page inventory as the source of truth. The ranking engine, institution IDs, and published dataset are shared across languages. Language switching preserves ranking geography and URL filters.

## 1. Register the language

Set the language tag, native display name, and scope. For ECE, start a lowercase-tag JSON file in `site/locales/` with `status: "pilot"`. Use an existing [locale catalog](../../../site/locales/) as a schema example. Set `localRegion` only when offering that country’s ranking on a first visit is useful. Record the locale tag, URL, and page types in the review journal. Cover each ranking, methodology and coverage page, the institution directory and generated profiles, and the locale's error page.

## 2. Translate the interface

Assign one subagent to draft the translation. Record its model. Reserve a reviewer from another model family for step 4. Every pilot catalog needs four maps.

- `messages` uses the English keys printed by `python3.12 pipeline/localize_site.py --messages`.
- `areas` uses the area IDs in `site/data/areas.json` and the Biology and Earth & Space field registries.
- `clusters` uses the English `cluster` values in those registries.
- `regions` uses the IDs in `REGIONS` in `site/core/rank.js`, excluding `world`, whose label is in `messages`.

Preserve every placeholder and translate whole phrases so each language can set its word order. Apply [clean-copy](../clean-copy/SKILL.md). Add text only when it helps readers act, understand a consequential choice, or navigate. Reuse controls. Translate complete page content, including static prose, navigation, metadata, headings, accessible labels, and error text. Read [methodology](../../../docs/methodology.md) before translating scores and publication credit. Preserve the English source's policy, formula, scope, and citations. Keep official publication titles, proper names without a verified localized name, and data identifiers recognizable.

## 3. Add verified university names

In `site/locales/institutions.json`, key each name by the published OpenAlex ID and locale. Record the official source, display name, and evidenced aliases. Confirm the campus and country even when names look alike. Maintain the university’s official spelling and put useful script variants in search aliases. If evidence is unresolved, keep the English display name.

## 4. Obtain independent review

**Always ask the user which models to use for the review.** Ask on every run, even if they chose before, and wait for the answer. List the models available now, name the model that drafted the text, and recommend one from another family.

The reviewer must come from a different model family than the drafter. Another model from the same family, or another provider running the same family, does not count. If the user picks the same family or no other is available, record the review as same-family. Text changed after a review is new text, so a family other than its author's checks it too.

Build a candidate using the command in step 5. Ask the reviewer to inspect the rendered page with the English keys, methodology glossary or pilot terminology, and name sources. Ask for an English review of naturalness, technical meaning, screen context, and institution identity. Review every page template, including a generated profile. Compare methodology against its English counterpart for credit, score, and inclusion rules. Resolve findings before sign-off. Add a dated English entry to `docs/localization-reviews/<lowercase-tag>.md`. Record the drafting and reviewing models, scope, reviewer findings and resolutions, sources for name decisions, deliberate fallbacks, and anything unresolved. Append an entry for each later review so prior decisions remain traceable.

## 5. Build and test the preview

Run these from the repository root. Set `ece_review_locale` to the catalog’s language tag.

```sh
ece_review_locale=es
python3.12 pipeline/localize_site.py
python3.12 pipeline/package_site.py --all-fields --preview-locale "$ece_review_locale" --out .tmp/locale-preview
python3.12 -m unittest discover -s tests -p 'test_localization.py'
PLAYWRIGHT_MODULE=/tmp/ece-browser-check/node_modules/playwright \
  ECE_REVIEW_LOCALE="$ece_review_locale" ECE_SCREENSHOTS=.tmp/locale-screens \
  node --test tests/frontend/localization.test.mjs
```

Install Playwright and Chromium as described in [frontend tests](../../../tests/frontend/README.md), and point `PLAYWRIGHT_MODULE` at that installation. Confirm the candidate browser test ran for `ECE_REVIEW_LOCALE`. Inspect the candidate’s generated desktop and mobile screenshots with the locale’s fonts. Exercise candidate-specific names and copy in the preview, especially where the generic browser case cannot judge them. Repeat `--preview-locale` to preview several pilots together and check the header language menu at 320px and desktop widths. Test the default and shared ranking URLs, switching languages with filters, local and canonical names in both ranking and comparison search, and matching scores and ranks across locales. Open comparison, narrow the year range, and expand an institution. These exercise different messages and state from the default homepage. Follow links between rankings, methodology, coverage, and institution pages. Switch language on a static page and verify it opens the equivalent page. Check direct locale URLs, the localized 404, alternate links, and both sister rankings. Check that navigation stays in the chosen language. Rebuild and retest after review changes. Record the test results and preview status in the journal entry.

## 6. Sign off and publish

Copy this checklist into the journal entry and check off each item with its result. A language stays `pilot` until every item before approval is checked.

- [ ] Every public page type is translated and catalog validation passes
- [ ] The user chose the review models for this run
- [ ] A reviewer from a different model family checked the rendered pages and later changes, and each finding is resolved or recorded
- [ ] Methodology matches the English credit, score, and inclusion rules
- [ ] Each local university name has an official source; the rest use English
- [ ] The browser suite passed for this locale, and desktop and mobile screenshots were inspected
- [ ] Fluent-speaker review: done, or recorded as not done (optional)
- [ ] The user approved publication

When only approval is missing, show the user the checklist and preview and ask to publish. After approval, set `status` to `published`, then finish the list.

- [ ] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [ ] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [ ] The CI commands and browser suite pass on that build
- [ ] The PR is open; merging it deploys the edition
- [ ] After the merge, the live edition, its language menu, and its 404 page work
