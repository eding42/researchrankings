# Hindi localization review

## 2026-12-24 · Full-site preview

The pilot adds 109 pages at `/hi/`, including the three rankings, methodology and coverage, the ECE institution directory and its 100 profiles, and the 404 page. The preview reuses the published ranking datasets. It keeps original institution display names where a Hindi name has not been verified.

The first-visit offer is the link **हिंदी में देखें** (“View in Hindi”) and a dismiss control. The subsequent ranking choice is **अमेरिका**, **भारत**, or **विश्व** (“United States”, “India”, or “World”). The language choice and dismissal are stored in the browser's local storage. Pages are static and cacheable by URL. The browser tests verify an empty cookie jar and that the saved preference applies to the bare homepage while a shared ranking URL retains its language and filters.

### Verified institution names

| Published OpenAlex ID | Official Hindi display name | Identity evidence |
| --- | --- | --- |
| `I162827531` | भारतीय प्रौद्योगिकी संस्थान मुंबई | IIT Bombay, Powai, Mumbai. [Official Hindi profile](https://iitb.ac.in/hi/hamaarae-baarae-maen) · [IIT Mumbai and IIT Bombay aliases](https://www.iitb.ac.in/newacadhome/UCEED2017FINAL201712July.pdf#page=14) |
| `I24676775` | भारतीय प्रौद्योगिकी संस्थान मद्रास | IIT Madras, Chennai. [Bilingual campus sign](https://civil.iitm.ac.in/pcoe/tlc/img/WHY%20IIT%20MADRAS_Summary_.pdf#page=1) · [Official Hindi short name](https://www.iitm.ac.in/hi/the-institute/about-iit-madras/heritage-centre) |
| `I59270414` | भारतीय विज्ञान संस्थान | Indian Institute of Science, Bengaluru. [Official bilingual notice and abbreviations](https://www.iisc.ac.in/wp-content/uploads/2025/07/Special-Drive-Advertisement-2025-Hindi.pdf#page=1) · [Bengaluru campus profile](https://www.iisc.ac.in/about/%E0%A4%A8%E0%A4%BF%E0%A4%A6%E0%A5%87%E0%A4%B6%E0%A4%95-%E0%A4%B8%E0%A5%87/?lang=hi) |
| `I68891433` | भारतीय प्रौद्योगिकी संस्थान दिल्ली | IIT Delhi. The name belongs to IIT Delhi rather than NIT Delhi or a separately listed campus. [Official bilingual home page](https://home.iitd.ac.in/index-hindi.php) · [Hindi institute profile](https://home.iitd.ac.in/about-hindi.php) |

The [name registry](../../site/locales/institutions.json) stores names and aliases against the existing India records.

### Review and checks

- An independent reviewer checked the visible Hindi, the scoring and publication-credit explanations, and the four official institution names against the published records and campus sources. The reviewer identified two abbreviated geographic labels. The Hindi labels now preserve the United States and Canada scope and include the Caribbean in Latin America. The methodology now states that each author’s share is credited to the institutions listed on the paper and describes the +1 and −1 steps in the same order as the formula. The source acknowledgment is phrased as a short label before the CSRankings link.
- Catalog validation, full-site preview packaging, and production packaging passed. All 109 preview pages declare Hindi, and an independent link crawl verified that their local links resolve. The regular production package omits the Hindi pilot.
- The Chromium candidate test exercised all public page templates. A Hindi-specific test exercised the browser-language offer, dismissal, saved preference, direct link and filter preservation, localized and English aliases, and comparison search. Desktop and mobile screenshots were inspected with Devanagari font coverage.

## 2026-12-24 · Language menu

The row of language links is now one menu in the site header, shared by every edition. It shows the current language and lists each edition by its native name. A preview with Hindi and Simplified Chinese together was checked at 320, 390, 768, and 1280px. The first-visit offer is unchanged.

## 2026-12-24 · Region offer

The three region buttons repeated the country or region menu and were removed. A first visit now gets one line, **भारत के संस्थानों की रैंकिंग देखें** (“View the ranking of India’s institutions”), with a dismiss control. An independent reviewer found that the first draft could mean the country’s own rank, so the wording now names institutions.

## 2026-12-24 · Publication sign-off

- [x] Every public page type is translated and catalog validation passes: 109 pages
- [x] A separate reviewer checked the rendered pages, and each finding is resolved or recorded: AI reviewer, findings above
- [x] Methodology matches the English credit, score, and inclusion rules
- [x] Each local university name has an official source; the rest use English: four names
- [x] The browser suite passed for this locale, and desktop and mobile screenshots were inspected: Chromium only
- [x] Fluent-speaker review: not done
- [x] The user approved publication
- [x] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [x] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [x] The CI commands and browser suite pass on that build
- [x] The PR is open; merging it deploys the edition: #86
- [x] After the merge, the live edition, its language menu, and its 404 page work: checked 2026-12-24

## 2026-12-24 · Cross-family review

- **Models:** Codex drafted the catalog and did the first review. Claude Opus 5.6 drafted the region offer. For this review the user chose Claude for the full catalog and Gemini Neon for the region offer and every change Claude proposed. Claude checked Neon's own proposals.
- **Method:** Both reviewers compared the catalog with the English text. Claude also inspected the changed wording on rendered pages.
- **Meaning errors fixed:** "courtesy" appointments read as "honorary", and now use **कर्टसी (courtesy)**. The Biology area "Elite Multidisciplinary & Cell" treated the journal *Cell* as cell biology, and now names the journal. "Interdisciplinary" read as "multidisciplinary". The Embedded area had lost "Real-Time" (found by Neon).
- **Wording fixed:** the hidden-by-default rule, the region wording in rank history, the trend status, the light and dark mode labels, "translational medicine", the Earth & Space "Venues" heading, and the "Institution totals" label (found by Neon).
- **Result:** Neon approved all 13 of Claude's changes and the region offer. The credit rules and score formula match the English.
