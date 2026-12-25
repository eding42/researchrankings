# Korean localization review journal

## 2026-12-24 — Pilot draft

GPT-6.2 Sol drafted the Korean (한국어, `ko`) edition at `/ko/`, with `KR` as the offered local region. Independent review has not been done. The draft covers all 241 catalog messages, 36 research areas, 10 research clusters and six geographic regions. It covers the ECE, Biology and Earth & Space rankings, both methodology and coverage page pairs, the ECE institution directory and generated profiles, and the localized 404 page. Metadata and accessible labels use the same catalog.

The methodology copy preserves publication-time affiliation, equal division of each author's share across listed institutions, the geometric mean of one plus the adjusted count in each selected area (including zero-paper areas), and the default display cutoff below one. It preserves Biology's publication-time ownership and operation rules, including priority for directly listed universities, and Earth & Space's institution and journal scope.

### Institution names

Each entry matches a separate education ID with country `KR` in the published institution index. Sources identify the university and its campus location, with supplemental official pages where needed. No campus records were consolidated.

| Published OpenAlex ID | Korean name | Campus and official sources |
| --- | --- | --- |
| I157485424 | 한국과학기술원 | KAIST, Daejeon. [Official audit report](https://kaist.ac.kr/kr/html/footer/080611.html?file_id=66709&mode=D&no=89ab4c800a5b69705ac40f8a2611cce2#page=17) |
| I139264467 | 서울대학교 | SNU, Seoul. [University identity and aliases](https://www.snu.ac.kr/about/symbol/ui), [Gwanak campus](https://snu.ac.kr/about/gwanak/transportation/public) |
| I39534123 | 광주과학기술원 | GIST, Gwangju. [University introduction](https://www.gist.ac.kr/kr/intro.html), [Graduate admissions campus directions](https://ipa.gist.ac.kr/gadm/html/sub04/0407.html) |
| I193352282 | 대구경북과학기술원 | DGIST, Hyeonpung, Daegu. [University lab campus directions](https://datalab.dgist.ac.kr/index.php/contact-us/), [University registrar service](https://certi.dgist.ac.kr/icerti/jsp/main/user/supportcenter.jsp) |
| I48566637 | 울산과학기술원 | UNIST, Ulju, Ulsan. [University campus directions](https://www.unist.ac.kr/unist/introduction/location.do) |
| I123900574 | 포항공과대학교 | POSTECH, Pohang. [University welfare office directions](https://dining.postech.ac.kr/dining/abo/contact-info.do) |

### Wording to review

- `타 학과 소속으로 ECE에 추가 임용된 교원` means faculty whose home department is elsewhere and who hold an additional ECE appointment. It is the descriptive translation of a courtesy appointment for this draft.
- `상주 임용` means an in-residence appointment. This US appointment category may benefit from a more idiomatic Korean label.
- `대표 융합 학술지` means flagship interdisciplinary journals. `최상위 종합 학술지 및 Cell` means top multidisciplinary journals and the journal *Cell*.
- `보정 논문 수` means adjusted paper count, with `보정 건수` as the table abbreviation. The methodology defines how fractional credit is calculated.
- The Korea option is rendered as `대한민국`, the Korean country name corresponding to the English South Korea entry. Geographic names use the shared country and territory registry and browser display names. The draft adds no custom country or territory spellings.

### Deliberate English fallbacks

Institution names without verified Korean entries use their registry names. Expanded rows retain the canonical name alongside sourced Korean names. Site and source brands, author names, journal and conference titles, acronyms, country codes and equation identifiers retain their original forms. Shared metadata and CSV field identifiers remain machine-readable. The draft keeps the preview pilot status and its noindex behavior.

### Draft verification

- Catalog validation passed for all three catalogs and 17 institution records. The ECE pilot package validated 654 public files. The Python localization suite passed all nine tests.
- The Playwright localization suite passed all five tests with `ECE_REVIEW_LOCALE=ko`, including the candidate browser test, with zero skips. A separate scratch Playwright check passed for the Korean first-visit region offer, rank and score parity after switching to English with a filtered URL, local and canonical institution search, comparison and expansion, direct template routes and localized 404, the 320 px static language menu, and language switching to the equivalent static page. The preview has noindex metadata. The published alternate-link set excludes the pilot.
- Inspected the default ranking, expanded KAIST row, ECE and Earth & Space methodology pages, Biology ranking and Georgia Tech profile with Noto Sans KR at 1280 and 390 px. Korean glyphs rendered. No added overflow or clipping was observed in the checked layouts. Shared line wrapping sometimes breaks inside Korean words in body copy. The compact coverage label keeps the ECE navigation and theme control on one row at 390 px.
- The supplied Playwright path was absent, so the checks used the existing installation at `/tmp/ece-es-browser/node_modules/playwright`. The font and screenshots are in the worktree's `.tmp` directory. GitHub main was verified at `acba2eab4830cc778d7902ef54ded73420da35be`. The assigned worktree is two commits behind, both limited to placement data and documentation outside the localization work.

## 2026-12-24 · Cross-family review

- **Models:** GPT-6.2 Sol drafted the catalog. Claude Opus 5.6 edited it and translated the 16 paper-list phrases. The user chose Gemini Neon for the review. Neon reviewed the full draft, then every phrase changed after it. Claude checked the wording Neon proposed in the second round.
- **Meaning fixed:** the courtesy wording now uses **겸무**, a term Korean universities use for a concurrent internal appointment, for faculty based in another department.
- **Names:** 카이스트 and 유니스트 were confirmed on the universities' sites and added as aliases. The DGIST source is now its registrar page. Suggested Hangul aliases for GIST and DGIST were not added because no official page showed them.
- **Layout fixed:** Korean text now breaks between words. This closes the line-wrapping note in the draft entry.
- **Second check:** approved. Year ranges in the paper list now use the Korean form.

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
