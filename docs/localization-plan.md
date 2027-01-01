# ResearchRankings localization plan

## Rollout

1. Use the existing country or region menu for scope in every language. Keep United States as the default scope and make language and scope independent.
2. Simplified Chinese and Hindi cover the full site. Spanish and Telugu are the next candidates, followed by French, Korean, and Traditional Chinese. Consider Japanese and German as demand for research benchmarking becomes clearer.
3. Measure uptake with language switches and ranking filter or comparison use, if aggregate analytics are available. Use the results to choose the next languages.

## Static build and hosting

- Generate localized HTML through the existing build and packaging pipeline for Cloudflare Pages. Keep English at the current homepage and use explicit URLs such as `/zh-hans/`, `/es/`, `/hi/`, and `/te/`. Share the frontend modules and field datasets across editions. Version translation catalogs with the source and use a reviewed glossary for ECE terms. Format dates and numbers with `Intl`.
- Keep a small registry of verified university names and aliases keyed by existing institution ID. Record language or script, display name, search aliases, and the source. Index verified aliases in every language, keep the location visible for ambiguous matches, and fall back to the English name when a reviewed display name is unavailable.
- Give published pages accurate HTML language tags and self-referencing canonical URLs. Add reciprocal `hreflang` links for equivalent published pages, with English as `x-default`. Link all published languages through a visible switcher. Include the selected region, years, research areas, and other existing URL state when switching languages. [Google Search guidance on localized pages](https://developers.google.com/search/docs/specialty/international/localized-versions)
- A database and user accounts are unnecessary for this rollout. Save explicit language preferences and suggestion dismissal in first-party browser storage. Keep the base experience functional when storage or a suggestion service is unavailable.

## Language suggestions and optional routing

Use this order to resolve or suggest a language.

1. **Explicit URL.** A language in the URL is authoritative. Open direct links in their specified language and scope. Links carrying ranking state should open directly. The browser checks fragments because the request at the edge does not contain them.
2. **Saved choice.** Restore the reader's language on an unqualified homepage visit. Keep the language switcher available and preserve ranking filters when switching.
3. **Browser preference.** On a first visit to the unqualified homepage, suggest the best published match from the browser's ordered language preferences. Respect script distinctions such as Simplified and Traditional Chinese.
4. **IP-derived country.** If the browser provides no usable preference, an optional Cloudflare Pages Function can return a language suggestion from a small country-to-language allowlist using `request.cf.country`. For example, mainland China could suggest Simplified Chinese and Mexico could suggest Spanish once those editions are published. In a multilingual market such as India, show the available choices or use the English fallback when the browser gives no match. Use country only as a coarse hint, discard it after the lookup, and avoid storing raw IPs for localization. Limit invocation to the suggestion endpoint and prevent shared caching of its per-request response. [Cloudflare request metadata](https://developers.cloudflare.com/workers/runtime-apis/request/#incomingrequestcfproperties) · [Pages Functions routing](https://developers.cloudflare.com/pages/functions/routing/)
5. **Fallback.** Serve the English homepage when no suggestion applies. A country hint affects only the language suggestion. Once on a translated page, a one-line dismissible offer can open the local ranking.

Launch with a dismissible suggestion. If automatic routing is tested later, confine it to visits to the unqualified homepage where the reader explicitly enabled automatic selection. Keep locale URLs directly accessible, preserve URL state, and provide an immediate switch back. The initial static release can use browser preferences alone and add the optional country hint afterward. [Google Search guidance on multilingual sites](https://developers.google.com/search/docs/specialty/international/managing-multi-regional-sites)

## Handoff

Use the [add-language skill](../.agents/skills/add-language/SKILL.md) for routine locale work. Each locale now covers the full public site. The [Simplified Chinese pilot review](localization-reviews/zh-hans.md) records the first run.
