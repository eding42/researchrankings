# Traditional Chinese localization review

## 2026-12-24 draft

GPT-6.2 Sol drafted the `zh-Hant` pilot for readers in Taiwan, with wording intended to be clear in Hong Kong. The native display name is 繁體中文, the URL prefix is `/zh-hant/`, and the first-visit geography offer uses `TW`. Independent review has yet to take place.

The draft covers the ECE, Biology, and Earth & Space rankings, ECE and Earth & Space methodology and coverage, the ECE institution directory and generated profiles, and the localized 404. It includes UI states, metadata, accessible labels, area and cluster names, and region labels.

### Terminology and methodology

- 加權篇數 means adjusted publication count. The draft describes one unit of credit per paper, split across authors and then across each author's on-paper affiliations. Institutions below one adjusted paper remain ranked and are hidden by default.
- The score uses the geometric mean of one plus the adjusted count across the selected areas, minus one. Areas with zero papers remain in the denominator. The translation preserves the scope of the ECE and Earth & Space methodology pages, including the Biology unit attribution and non-research exclusions in ECE's methodology.
- 在其他系所另有次要聘任 means a secondary appointment in another department. It describes a courtesy appointment in the faculty sentences. 次要聘任 may sound more literal than a local appointment title and is worth a fluency check.
- 頂尖綜合性期刊與《Cell》 means elite multidisciplinary journals and the journal *Cell*. 跨領域 means interdisciplinary. 嵌入式與即時系統 means embedded and real-time systems.
- The annual history reads 依所選領域與地區逐年排名 or 依所選領域、期刊與會議，以及地區逐年排名. The Taiwan offer reads 查看台灣的機構排名, meaning “View the rankings of institutions in Taiwan.”

### University names

Each ID and geography code was checked against the published institution dataset. The source identifies the university and its campus or home location.

| Published ID | Display name | Location | Official university source |
| --- | --- | --- | --- |
| I16733864 | 國立臺灣大學 | Taipei, TW | [University site](https://www.ntu.edu.tw/contact.html) |
| I25846049 | 國立清華大學 | Hsinchu, TW | [University site](https://www.nthu.edu.tw/about/nthuIntro) |
| I148366613 | 國立陽明交通大學 | Hsinchu and Taipei, TW | [University site](https://www.nycu.edu.tw/nycu/ch/app/artwebsite/view?id=3981&module=artwebsite&serno=c7e74691-8e3b-4ce5-bc4c-bf801f78b1fe) |
| I91807558 | 國立成功大學 | Tainan, TW | [University site](https://web.ncku.edu.tw/) |
| I154864474 | 國立臺灣科技大學 | Taipei, TW | [University site](https://www.ntust.edu.tw/p/412-1000-95.php?Lang=zh-tw) |
| I22265921 | 國立中央大學 | Taoyuan, TW | [University site](https://www.ncu.edu.tw/p/412-1000-321.php) |
| I142974352 | 國立中山大學 | Kaohsiung, TW | [University site](https://oga.nsysu.edu.tw/p/404-1005-330051.php?Lang=zh-tw) |
| I889458895 | 香港大學 | Pok Fu Lam, HK | [University site](https://www.hku.hk/tc/contact-us) |
| I177725633 | 香港中文大學 | Sha Tin, HK | [University site](https://www.cuhk.edu.hk/tc/campus/) |
| I200769079 | 香港科技大學 | Clear Water Bay, HK | [University site](https://hkust.edu.hk/zh-hant/contact-us) |
| I168719708 | 香港城市大學 | Kowloon Tong, HK | [University site](https://www.cityu.edu.hk/zh-hk/about/campus) |
| I14243506 | 香港理工大學 | Hung Hom, HK | [University site](https://www.polyu.edu.hk/cpeo/ccst/visitor-info/?sc_lang=tc) |
| I99065089 | 清華大學 | Beijing, CN | [University site](https://www.tsinghua.edu.cn/) |
| I183067930 | 上海交通大學 | Shanghai, CN | [University site](https://gk.sjtu.edu.cn/Data/List/bxdd) |

National Tsing Hua University in Hsinchu and Tsinghua University in Beijing have distinct IDs and full display names. A search for the short shared name can legitimately find both. National Yang Ming Chiao Tung University and Shanghai Jiao Tong University use their own full names and separate IDs. The new records omit ambiguous shared short aliases.

### Geography labels

The catalog translates the same regions and country labels as the English source. Country options and the Taiwan offer use the shared Chromium `Intl.DisplayNames` labels. Taiwan, Hong Kong, Macao, and China appeared as 台灣, 香港, 澳門, and 中國 respectively, with the same geography codes and scope as in English. United States and US both appear as 美國 in catalog copy. Ranking rows still use the dataset's geography codes.

The table lists wording differences beyond straight translations observed in the country selector. English and Traditional Chinese use the same codes in each case.

| Code | English | Chromium zh-Hant | Difference |
| --- | --- | --- | --- |
| CI | Côte d’Ivoire | 象牙海岸 | Translates the name as Ivory Coast. |
| MM | Myanmar (Burma) | 緬甸 | Shows one name and omits the separate parenthetical alias. |
| SJ | Svalbard & Jan Mayen | 挪威屬斯瓦巴及尖棉 | Adds Norwegian affiliation. |
| SX | Sint Maarten | 荷屬聖馬丁 | Adds Dutch affiliation. |

### Deliberate English fallbacks

Institution names without a sourced Traditional Chinese display name use the published name. Expanded rows also retain the canonical name alongside a localized one. Journal, conference, and publisher names, project and source brands, personal names, technical identifiers such as CSV, date-time zone codes, and formula variables retain their source spelling where applicable.

### Verification

- Catalog validation passed for three locale catalogs and 22 institution records. The preview packager validated 654 files.
- Python localization tests passed (9). The Chromium localization suite passed (5, zero skipped), including the candidate test selected by `ECE_REVIEW_LOCALE=zh-Hant`. That test covers direct URLs, both sister rankings, coverage, methodology, the directory, a generated profile, localized 404, and language switching with ranking filters.
- The script matcher selected `zh-Hant` for `zh-Hant`, `zh-TW`, and `zh-HK` when available. With only `zh-Hans` installed, those preferences did not match it. Chromium also showed the Traditional Chinese offer for a `zh-TW` browser on an initial English visit. Accepting the separate geography offer selected `TW`.
- Captured 1280 px and 390 px Chromium screenshots with Noto Sans TC. Inspected ECE methodology, Biology rankings, the Georgia Tech profile, and an expanded National Tsing Hua University row. Observed no missing glyphs, stray Simplified Chinese, or unexpected English interface copy in those frames.
- The draft uses the assigned worktree base. A scratch fetch confirmed that remote `main` was two commits ahead. Its changes were confined to faculty-placement data and did not touch localization inputs.
- Additional Chromium checks confirmed matching institution IDs, ranks, and scores after switching from Traditional Chinese to English with shared filters in all three fields. Ranking search found Hsinchu's university by both its localized and canonical names. Comparison search selected the Taiwanese and Shanghai Chiao Tung / Jiao Tong institutions separately. The checks also narrowed the year range and expanded a ranking row.
- The language menu stayed within the viewport at 320 px and 1280 px. At 320 px, the closed year selectors clipped their numeric values in the ECE ranking screenshot. At 390 px the inspected years, ranking headers, and generated profile fit. The pilot includes `noindex` and is absent from the English page's SEO alternate links.

## 2026-12-24 · Cross-family review

- **Models:** GPT-6.2 Sol drafted the catalog. Claude Opus 5.6 edited it and translated the 16 paper-list phrases. The user chose Gemini Neon for the review. Neon reviewed the full draft, then every phrase changed after it. Claude checked the wording Neon proposed in the second round.
- **Meaning fixed:** courtesy faculty are now **主聘於他系的從聘（courtesy）**, based in another department with a secondary appointment here. The second check found that Claude's shorter **他系從聘** could be read the other way round in Taiwan.
- **Wording fixed:** adjusted count is now **折算篇數**, replacing the 加權篇數 described in the draft entry. "Change", "View", "Source" and the journals-only "Venues" label were corrected. The 台 spellings of two university names are now search aliases.
- **Second check:** ready after the courtesy fix, which was applied as proposed.
- **Not taken:** a different label for the country column.
- **Geography labels:** the first review noted that the draft's table omits Aruba (AW) and the Palestinian Territories (PS). Hong Kong and Macao appear as 香港 and 澳門 in the tested Chromium.

- [x] Every public page type is translated and catalog validation passes: 109 pages
- [x] The user chose the review models for this run: Gemini Neon
- [x] A reviewer from a different model family checked the rendered pages and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules
- [x] Each local university name has an official source; the rest use English: 14 names
- [x] The browser suite passed for this locale, and desktop and mobile screenshots were inspected: Chromium only
- [x] Fluent-speaker review: not done
- [x] The user approved publication
- [x] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [x] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [x] The CI commands and browser suite pass on that build
- [x] The PR is open; merging it deploys the edition
- [x] After the merge, the live edition, its language menu, and its 404 page work (2026-12-24, Chromium at 390 px).
