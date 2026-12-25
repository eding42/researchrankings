# Telugu localization review

## 2026-12-24 draft

GPT-6.2 Sol drafted the Telugu pilot (`te`, తెలుగు, `/te/`, suggested region `IN`). Independent review has not been done. The catalog covers the ECE, Biology and Earth & Space rankings, the ECE and Earth & Space methodology and coverage pages, the ECE institution directory and generated profiles, and the localized 404. It includes metadata, accessibility strings, ranking controls and expanded rows.

### Verified institution names

All five IDs were checked against the published ECE institution registry, with country `IN`.

| Institution | Telugu display name | Campus and official source |
| --- | --- | --- |
| IIT Hyderabad (I65181880) | భారతీయ సాంకేతిక విజ్ఞాన సంస్థ హైదరాబాద్ | Kandi, Sangareddy, Telangana. [Institute tender](https://iith.ac.in/assets/files/tenders/Tender_SWM_12.10.2026.pdf#page=1) and [Telugu short form](https://code.design.iith.ac.in/guidelines.pdf#page=10) |
| University of Hyderabad (I36893310) | హైదరాబాద్ విశ్వవిద్యాలయం | Gachibowli, Telangana. [University recruitment notice](https://uohyd.ac.in/?mdocs-file=4702#page=1) |
| Osmania University (I8975392) | ఉస్మానియా విశ్వవిద్యాలయం | Hyderabad, Telangana. [University Telugu department](https://www.osmania.ac.in/telugu/contact.php) |
| Andhra University (I100887729) | ఆంధ్ర విశ్వకళాపరిషత్ | Visakhapatnam, Andhra Pradesh. [University annual report](https://andhrauniversity.edu.in/img/95th%20AR%20Final%20Copy.pdf#page=3) and [campus address](https://www.andhrauniversity.edu.in/img/national%20-%20final.pdf#page=1) |
| NIT Warangal (I121750182) | జాతీయ సాంకేతిక విజ్ఞాన సంస్థ వరంగల్ | Hanumakonda, Telangana. [Institute recruitment notice](https://nitw.ac.in/api/static/files/Insterviews_Dec_2026_2026-12-3-12-38-34.pdf#page=1) |

IIIT Hyderabad remains in English pending an official Telugu spelling. It remains a separate record from IIT Hyderabad, the University of Hyderabad and NIT Warangal.

### Checks and findings

- Catalog validation passed for all three catalogs and 16 institution records. ECE preview packaging passed with 654 validated files. All nine Python localization tests passed.
- All five localization browser tests passed. The Telugu candidate test ran, checked locale routes and the 404, preserved filters and row order across language switching, and checked the methodology language switch.
- Used Noto Sans Telugu through a local Fontconfig file. Visually inspected desktop (1280 px) and mobile (390 px) screenshots of ECE methodology, Biology, a generated profile and an expanded ECE row. No clipped labels or missing Telugu glyphs were visible at those widths. At 320 px, the profile's area table extended the page to 321 px. Reported as a shared layout issue.
- Confirmed IIT Hyderabad appears in ranking searches by its Telugu alias and canonical English name and in comparison search by its Telugu alias.
- Checked that the methodology describes publication-time credit, the geometric-mean formula and the default hiding of institutions below 1 while retaining their ranks. Reviewed the scope substitutions and surrounding link text in context.

### Deliberate fallbacks and wording for review

Official publication and venue names, including Cell, remain as published. Site and source names, acronyms, identifiers, country codes and formula notation remain recognizable. Institutions without a verified local name use the registry name. Country labels use the shared browser locale data, with no catalog country overrides. Localized labels can vary with browser CLDR versions.

Review whether రంగాల కలయిక is specific enough for interdisciplinary (work combining disciplines). The Biology label uses బహుళరంగ for multidisciplinary (covering several disciplines). Review whether మరో విభాగంలో అదనపు (కర్టసీ) నియామకం is sufficiently precise for a secondary appointment in another department. The date text comes from shared locale formatting and can include Latin time tokens such as AM and GMT.

## 2026-12-24 · Cross-family review

- **Models:** GPT-6.2 Sol drafted the catalog. Claude Opus 5.6 edited it and translated the 16 paper-list phrases. The user chose Gemini Neon for the review. Neon reviewed the full draft, then every phrase changed after it. Claude checked the wording Neon proposed in the second round.
- **Meaning fixed:** the courtesy sentences now say the professors are based in other departments and hold an additional ECE appointment. The first review also caught a grammar error in Claude's edit of them. The journal *Cell* and the four Earth & Space areas are now unambiguous.
- **Wording fixed:** "Change", "View", "Source", the journals-only "Venues" label, and the full scope of the two Americas regions.
- **Names:** the University of Hyderabad now follows its [official logo](https://uohyd.ac.in/images/logo/uoh-logo.png), and NIT Warangal cites its [home page](https://www.nitw.ac.in/); these replace the draft's spelling and sources. IIT Tirupati (I4210109292) was added from its [home page](https://www.iittp.ac.in/). IIIT Hyderabad and IISc stay in English because no official Telugu spelling was found.
- **Second check:** approved. Two optional wording suggestions were taken.
- **Unresolved:** the Andhra University site timed out, so its source was not reopened.

- [x] Every public page type is translated and catalog validation passes: 109 pages
- [x] The user chose the review models for this run: Gemini Neon
- [x] A reviewer from a different model family checked the rendered pages and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules
- [x] Each local university name has an official source; the rest use English: 6 names
- [x] The browser suite passed for this locale, and desktop and mobile screenshots were inspected: Chromium only
- [x] Fluent-speaker review: not done
- [x] The user approved publication
- [x] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [x] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [x] The CI commands and browser suite pass on that build
- [x] The PR is open; merging it deploys the edition
- [x] After the merge, the live edition, its language menu, and its 404 page work (2026-12-24, Chromium at 390 px).
