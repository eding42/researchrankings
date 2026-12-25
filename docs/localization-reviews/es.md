# Spanish localization review

## 2026-12-24 draft

GPT-6.2 Sol drafted Español (`es`) as a pilot at `/es/`. Independent review has not been done. The candidate includes ECE, Biology and Earth & Space rankings, the ECE and Earth & Space methodology and coverage pages, the ECE institution directory and 100 generated profiles, and the localized 404. The catalog includes metadata, accessibility labels and interactive states. The edition has no `localRegion`.

### University names

The published data already uses these three Spanish names. Each entry adds an evidenced search alias for the university record in the listed country.

- Universidad Nacional Autónoma de México (UNAM), Mexico, I8961855. The university council lists the rectorate at Ciudad Universitaria, Coyoacán, Mexico City. [University council contact](https://consejo.unam.mx/contacto.php)
- Universidad de Buenos Aires (UBA), Argentina, I24354313. The institutional overview and the faculty guide identify the Buenos Aires university. [Institutional overview](https://www.uba.ar/datosuba) · [Faculty guide](https://exactas.uba.ar/wp-content/uploads/2020/05/Guia-del-Ingresante-CBC-EXACTAS-2020.pdf#page=16)
- Universidad Complutense de Madrid (UCM), Spain, I121748325. The university describes its Madrid campuses and the Moncloa rectorate. [Faculty overview](https://informatica.ucm.es/la-ucm)

### Checks

- Catalog validation passed for 3 locales and 14 institution records. Preview packaging validated 654 files, including 109 Spanish HTML pages. All 9 Python localization tests passed.
- All 5 frontend localization tests passed with `ECE_REVIEW_LOCALE=es`, including the candidate browser case and its filter retention, equivalent routes and localized 404. Playwright 1.65.2 came from the local npm cache and used the installed Chromium build 1255. Chromium needed to run outside the shell sandbox.
- The published UNAM name and alias each returned the matching Mexican institution in both ranking and comparison search.
- Inspected desktop and mobile screenshots of methodology, Biology, the Georgia Tech profile and an expanded ECE row. At 390 px the profile document extended to 438 px and clipped its rightmost table header. The Biology ranking and expanded ECE row also showed clipped table headers. Desktop screenshots fit at 1280 px. Generated profile numbers used English separators while interactive rankings used Spanish separators. These shared layout and prerendering issues are open.
- The methodology preserves publication-time credit, the geometric mean with zero-count areas, the display cutoff and the source's institution and venue rules. Linked fragments and the two history scope variants were checked in context. The formula retains the template tokens `score` and `count`.
- The browser supplies country names via `Intl.DisplayNames`. Examples include Taiwan → Taiwán, Palestinian Territories → Territorios Palestinos, Hong Kong SAR China → RAE de Hong Kong (China), and Macao SAR China → RAE de Macao (China). The catalog adds no territory overrides.
- The final fetch showed that upstream main was two commits ahead. Their changes were confined to placement data.

### Fallbacks and wording for review

Official journal and conference titles, site and source brands, acronyms, country codes and institution names without verified Spanish entries retain the source spelling. «Courtesy» remains in parentheses after “nombramiento secundario en otro departamento” to distinguish the source appointment category. “Nombramientos en residencia” means “in-residence appointments” and merits a regional usage check. “Ingeniería eléctrica e informática” means “electrical and computer engineering” and merits a check that readers associate it with the engineering discipline. “Revistas multidisciplinarias de referencia y Cell” means “leading multidisciplinary journals and the journal Cell.”

## 2026-12-24 · Cross-family review

- **Models:** GPT-6.2 Sol drafted the catalog. Claude Opus 5.6 edited it and translated the 16 paper-list phrases. The user chose Gemini Neon for the review. Neon reviewed the full draft, then every phrase changed after it. Claude checked the wording Neon proposed in the second round.
- **Meaning fixed:** the draft put a courtesy professor's extra appointment in another department. It now says the professor is based elsewhere and holds a secondary appointment in ECE.
- **Wording fixed:** the ECE discipline name, the "View" and "Change" labels, the journals-only Earth & Space "Venues" label, and shorter table headings, which now fit at 390px.
- **Second check:** approved. The "All institutions" option now agrees with its label, and the venue-list label no longer repeats "Publicaciones".
- **Not taken:** **Puntuación** for "Score". It measured 89px in a 76px phone column, so **Puntaje** stays although it is more common in Latin America. The capital in "Ver en Español" comes from shared code.

- [x] Every public page type is translated and catalog validation passes: 109 pages
- [x] The user chose the review models for this run: Gemini Neon
- [x] A reviewer from a different model family checked the rendered pages and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules
- [x] Each local university name has an official source; the rest use English: 3 names
- [x] The browser suite passed for this locale, and desktop and mobile screenshots were inspected: Chromium only
- [x] Fluent-speaker review: not done
- [x] The user approved publication
- [x] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [x] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [x] The CI commands and browser suite pass on that build
- [x] The PR is open; merging it deploys the edition
- [x] After the merge, the live edition, its language menu, and its 404 page work (2026-12-24, Chromium at 390 px).
