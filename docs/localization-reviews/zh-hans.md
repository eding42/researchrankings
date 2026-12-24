# Simplified Chinese localization review

## 2026-12-23 · ECE rankings pilot

The first ECE pilot is packaged at `/zh-hans/` only when requested with `--preview-locale zh-Hans`. It covers the rankings and comparison UI, research areas, tooltips, and seven sourced institution names. The detailed methodology, coverage page, and institution directory open in English and are labeled accordingly. Other institution names use their existing display names. Language suggestions use browser preferences and saved language choices. IP-based hints remain optional follow-up work.

- An independent reviewer checked the Chinese copy in the rendered page and verified all seven institution identities. We standardized **对比** for comparison actions, made the count tooltips explicit about the affiliations listed on each paper, and used **折算论文数** for fractional publication credit and **论文数** for distinct papers.
- Beijing’s **清华大学** and Hsinchu’s **國立清華大學** retain separate institution IDs. Hsinchu uses the university’s official spelling and can also be found by its Simplified alias. Sources for all seven names are in the [name registry](../../site/locales/institutions.json).
- The browser pilot exposed stale year-strip indexes after a range change and a focus loss while opening comparison. Both were corrected and covered by the packaged browser checks. The checks compare English and Chinese rankings for the same filters and test localized names, comparison search, shared links, and language switching. Desktop and mobile layouts were inspected in Chromium. Biology and Earth & Space were exercised in English.
- A second subagent used a Spanish dry run to check whether the workflow generalizes. The [add-language skill](../../.agents/skills/add-language/SKILL.md) now specifies separate drafting and review roles, all four catalog maps, and a candidate-specific browser check.


## 2026-12-24 · Full-site preview

The Simplified Chinese package now includes 109 public pages under `/zh-hans/`. It covers the three rankings, ECE and Earth & Space methodology and data coverage, the ECE institution directory and its 100 generated profiles, and the localized 404. The language switcher opens the corresponding page in the other language. Ranking data, scores, venue names, and source identifiers are shared. Institution names without a verified localization use their existing names.

- The independent reviewer checked the generated pages against English. The methodology preserves publication-time credit, the score formula, the treatment of zero-paper areas, and field eligibility. The review confirmed that local page links resolve and identified an English methodology tooltip and the need to accept localized institution names from all three datasets. Both were fixed.
- Chromium verified the three ranking views, static formula parity, coverage loading in Chinese, navigation between languages, institution links, and the localized 404. Desktop and mobile screenshots were inspected.
- The [add-language skill](../../.agents/skills/add-language/SKILL.md) now requires the full public site, static prose and metadata, and review of every page template. The Chinese catalog remains preview-only.

## 2026-12-24 · Region offer

The three region buttons repeated the country or region menu and were removed. A first visit now gets one line, **查看中国机构排名** (“View China institution rankings”), with a dismiss control. An independent reviewer found that the first draft could mean the country’s own rank, so the wording now names institutions.

## 2026-12-24 · Publication sign-off

- [x] Every public page type is translated and catalog validation passes: 109 pages
- [x] A separate reviewer checked the rendered pages, and each finding is resolved or recorded: AI reviewer, findings above
- [x] Methodology matches the English credit, score, and inclusion rules
- [x] Each local university name has an official source; the rest use English: seven names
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
- **Meaning errors fixed:** "courtesy" appointments used a word that suggests an honored guest, and now read **礼节性聘任（courtesy）**. The Biology area "Elite Multidisciplinary & Cell" treated the journal *Cell* as cell biology, and now names the journal.
- **Wording fixed:** "partial year" now reads **数据不完整**.
- **Result:** Neon approved all six changes and the region offer, and found nothing else that changes the meaning. The credit rules and score formula match the English.

## 2026-12-24 · Courtesy wording

Courtesy appointments now read **跨系兼聘（courtesy）** (“concurrent appointment across departments”). The earlier **礼节性聘任** suggested a ceremonial title. Claude Opus 5.6 proposed the change after checking terms on university sites, and Gemini Neon approved all three sentences.
