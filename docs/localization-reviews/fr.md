# French localization review

## 2026-12-24 · Draft

**Drafting model** GPT-6.2 Sol. Independent review has not been done.

**Scope** `fr` (Français) at `/fr/`, with France offered as the first-visit local ranking. The catalog remains a preview-only pilot. The catalog covers the three ranking pages, the ECE and Earth & Space methodology and coverage pages, the ECE institution directory and generated profiles, and the localized 404. It includes metadata, accessible labels, filters, comparison, and expanded ranking rows.

The draft check compared the rendered methodology against the English page. It preserves equal author shares, credit to publication-time affiliations, equal division among listed institutions, the geometric-mean formula including zero-credit selected areas, and ranks for institutions hidden by the default cutoff. The draft distinguishes interdisciplinary ECE venues from multidisciplinary Biology venues and retains Cell as the journal title.

### Institution names

Every row was matched by published OpenAlex ID and country. The campus or home institution was checked against the university's own site.

| Published ID | French display name | Search alias | Location and official source |
| --- | --- | --- | --- |
| I277688954 | Université Paris-Saclay | UPSaclay | Gif-sur-Yvette, France. [Université Paris-Saclay FabLab](https://fablabdigiscope.universite-paris-saclay.fr/) |
| I4210145102 | Institut Polytechnique de Paris | IP Paris | Palaiseau, France. [Campus access](https://www.ip-paris.fr/campus/acces-et-mobilite) |
| I70931966 | Université de Montréal | UdeM | Montréal, Canada. [Montréal campus](https://www.umontreal.ca/nos-campus/montreal/) |
| I95674353 | Université catholique de Louvain | UCLouvain | Louvain-la-Neuve, Belgium. [University facts and figures](https://uclouvain.be/fr/universite/faits-chiffres) |
| I132053463 | Université libre de Bruxelles | ULB | Brussels, Belgium. [University history](https://www.ulb.be/fr/l-ulb-en-bref/origines-et-evolution-de-l-ulb) |
| I114457229 | Université de Genève | | Geneva, Switzerland. [University overview](https://www.unige.ch/universite/presentation) |
| I5124864 | École polytechnique fédérale de Lausanne | EPFL | Lausanne area, Switzerland. [EPFL bachelor overview](https://www.epfl.ch/education/bachelor/fr/) |

KU Leuven keeps its existing name and separate ID I99464096. École Polytechnique, École Normale Supérieure Paris-Saclay, and the other Paris and Sorbonne institutions keep their published names and separate IDs. [KU Leuven campus contact](https://www.kuleuven.be/english/apply/contact/index)

### Browser checks and fallbacks

- Catalog validation passed. Preview packaging produced 654 validated public files. All nine Python localization tests and all five JavaScript localization tests passed. The French candidate test ran with `ECE_REVIEW_LOCALE=fr` and zero skips. Chromium needed execution outside the workspace sandbox because the restricted launch failed at `shutdown`.
- The French candidate test covers direct page URLs, the localized 404, ranking filter retention and methodology language switching. Additional Chromium checks matched IDs, ranks and scores for the same filtered French and English ranking, found Paris-Saclay by the UPSaclay alias, expanded its row, and selected Paris-Saclay and IP Paris by canonical name and alias in comparison. The French pilot carries `noindex` in the preview and is excluded from indexed alternates.
- Inspected 1280 px and 390 px screenshots for ECE methodology, Biology rankings, the Georgia Tech profile, and an expanded Paris-Saclay row. The initially clipped adjusted-count label now reads “Ajusté”. Shortening “Publications” to “Articles” brought the tested French profile from a 406 px document width to 390 px, matching English at that viewport.
- Published institution names without a sourced French entry, canonical names shown for provenance, official journal and conference titles, product and source names, country codes, and the formula's `count` variable stay as supplied. The US appointment label “courtesy” is retained alongside its French explanation to identify the source category. Generated profile numbers still use English decimal and grouping separators in the shared generator.
- The catalog leaves country and territory names to the shared browser formatter. French runtime examples that differ orthographically or in naming style include “La Réunion”, “Viêt Nam”, “Turquie”, “Congo-Kinshasa”, “Congo-Brazzaville”, “R.A.S. chinoise de Hong Kong”, and “R.A.S. chinoise de Macao”. The underlying country and territory IDs are identical.
- Wording for independent review includes “total ajusté” (sum of fractional publication credit), “nominations secondaires dans un autre département” (secondary appointments in another department), and “Grandes revues interdisciplinaires” (flagship interdisciplinary journals).
- The remote fetch was blocked by DNS. The available `origin/main` was two commits ahead, with its intervening changes confined to graduate-placement data.

## 2026-12-24 · Cross-family review

- **Models:** GPT-6.2 Sol drafted the catalog. Claude Opus 5.6 edited it and translated the 16 paper-list phrases. The user chose Gemini Neon for the review. Neon reviewed the full draft, then every phrase changed after it. Claude checked the wording Neon proposed in the second round.
- **Meaning fixed:** the draft put a courtesy professor's extra appointment in another department. It now says the professor is based elsewhere and holds a secondary appointment in ECE.
- **Wording fixed:** the ECE discipline name, the "View", "Change" and "Source" labels, and the journals-only Earth & Space "Venues" label. UNIGE is now a search alias.
- **Second check:** approved with no findings.
- **Not taken:** one style preference, and a different source page for Paris-Saclay. The current one is official and also shows the UPSaclay alias.

- [x] Every public page type is translated and catalog validation passes: 109 pages
- [x] The user chose the review models for this run: Gemini Neon
- [x] A reviewer from a different model family checked the rendered pages and later changes, and each finding is resolved or recorded
- [x] Methodology matches the English credit, score, and inclusion rules
- [x] Each local university name has an official source; the rest use English: 7 names
- [x] The browser suite passed for this locale, and desktop and mobile screenshots were inspected: Chromium only
- [x] Fluent-speaker review: not done
- [x] The user approved publication
- [x] The normal package, built without `--preview-locale`, contains every page of the edition with no `noindex` outside the 404 page
- [x] The sitemap lists the edition, and alternate links are reciprocal across every published language
- [x] The CI commands and browser suite pass on that build
- [x] The PR is open; merging it deploys the edition
- [x] After the merge, the live edition, its language menu, and its 404 page work (2026-12-24, Chromium at 390 px).
