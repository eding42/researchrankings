#!/usr/bin/env node
// Write each field's default ranking into its index.html, so the institution names
// are in the page before any script runs, plus one page per institution in the top
// 100 (or ever in it) under institution/, its coverage data, and the sitemap. Every
// field goes through the same code. Uses site/core/rank.js, so the numbers are the
// ones the browser computes for the default selection.
//
//   node pipeline/prerender_site.mjs           rewrite the generated files
//   node pipeline/prerender_site.mjs --check   exit 1 if any is out of date

import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const PAGE_SIZE = 100; // matches site/main.js
const DEFAULT_REGION = 'US';
// Every institution that has had a page, by field, with its address. Pages stay
// up after a school leaves the top 100 or is renamed, so links to them still work.
export const PAGE_LIST = path.join(ROOT, 'data', 'institution-pages.json');
// What differs between fields. Names, titles and addresses come from each index.html.
// `subject` and `short` are message keys: every locale translates them once.
export const FIELDS = [
  { id: 'ece', dir: '', subject: 'electrical and computer engineering', short: 'ECE',
    keywords: ['electrical and computer engineering', 'ECE rankings', 'graduate program rankings'],
    sources: ['https://openalex.org/', 'https://www.crossref.org/'],
    areasFile: 'data/areas.json' },
  { id: 'biology', dir: 'biology/', subject: 'biology', short: 'biology',
    keywords: ['biology', 'biosciences', 'biomedical research', 'biology rankings'],
    sources: ['https://openalex.org/'],
    areasFile: 'data/areas_biosciences.json' },
  { id: 'earth-space', dir: 'earth-space/', subject: 'Earth and space science', short: 'Earth and space science',
    keywords: ['astronomy', 'planetary science', 'geosciences', 'climate science'],
    sources: ['https://openalex.org/'],
    areasFile: 'data/areas_earth_space.json' },
];
const TYPE_BADGES = {
  facility: ['Facility', 'Research facility / observatory'],
  government: ['Gov', 'Government agency / survey'],
  nonprofit: ['Non-profit', 'Non-profit research institute'],
};
const OPENALEX_PREFIX = 'https://openalex.org/';

const fmt1 = new Intl.NumberFormat('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const fmt2 = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fmtInt = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const countryNames = new Intl.DisplayNames(['en'], { type: 'region' });
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function replaceOnce(html, pattern, replacement, what) {
  const found = html.match(new RegExp(pattern.source, pattern.flags.replace('g', '') + 'g')) || [];
  if (found.length !== 1) throw new Error(`index.html: expected one ${what}, found ${found.length}`);
  return html.replace(pattern, () => replacement);
}

// Same markup as renderTable() in site/main.js, for a collapsed row.
function rowHtml(r) {
  const did = `detail-${r.id.replace(/\\W/g, '')}`;
  return '<tr class="inst-row">' +
    `<td class="num rank">${r.tied ? `<span title="Tied">${r.rank}</span>` : r.rank}</td>` +
    `<td class="name"><div class="inst-name-line"><span class="inst-name-main"><button type="button" class="inst" data-id="${esc(r.id)}" aria-expanded="false" aria-controls="${did}">` +
    `<span class="tri" aria-hidden="true">▸</span>${esc(r.name)}</button>` +
    (r.country ? ` <abbr class="cc" title="${esc(countryNames.of(r.country) || r.country)}">${esc(r.country)}</abbr>` : '') +
    (TYPE_BADGES[r.type] ? ` <abbr class="inst-type" title="${TYPE_BADGES[r.type][1]}">${TYPE_BADGES[r.type][0]}</abbr>` : '') +
    '</span></div></td>' +
    `<td class="num score">${fmt2.format(r.score)}</td>` +
    `<td class="num opt">${fmt1.format(r.adjTotal)}</td>` +
    `<td class="num opt">${fmtInt.format(r.pubTotal)}</td>` +
    '<td class="num opt trend-cell"></td></tr>'; // main.js fills the trend in once it has computed it
}

export const slugOf = (name) => name.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  .replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

// The recorded addresses plus any institution that has just entered the top 100.
// New ones go last, so the file changes only where a school was added.
export function pageSlugs(recorded, rows) {
  const slugs = new Map(Object.entries(recorded));
  for (const r of rows) {
    const id = r.id.replace(OPENALEX_PREFIX, '');
    if (!slugs.has(id)) slugs.set(id, slugOf(r.name));
  }
  const all = [...slugs.values()];
  if (new Set(all).size !== all.length || all.some((s) => !s)) throw new Error('Institution page addresses are not unique');
  return slugs;
}

// Relative links in a fragment of a field's index.html, made root-relative.
const rooted = (html, dir) => html
  .replace(/ aria-current="page"/g, '')
  .replace(/href="(?!https?:|\/|#)([^"]*)"/g, (m, href) => {
    const { pathname, search } = new URL(href, `https://site/${dir}`);
    return `href="${pathname.replace(/\.html$/, '')}${search}"`;
  });

// The generated institution pages are static snapshots. Point visitors back to
// the interactive rankings, where the filters, comparison, and breakdowns live.
const rankingsCta = (href) => `    <div class="rank-cta">
      <div class="rank-cta-copy">
        <h2>Build your own ranking</h2>
        <p>Filter by research area and year, compare institutions side by side, and open the score breakdown for any of them.</p>
      </div>
      <a class="cta-button" href="${href}">Open the interactive rankings <span aria-hidden="true">→</span></a>
    </div>`;

function page({ title, description, url, ld, header, footer, stylesheet, icons, site, body, mainClass = 'wrap prose' }) {
  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>${esc(title)}</title>
  <meta name="description" content="${esc(description)}">
  <meta name="color-scheme" content="light dark">
  <meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)">
  <meta name="theme-color" content="#141619" media="(prefers-color-scheme: dark)">
  ${icons}
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="${esc(site)}">
  <meta property="og:title" content="${esc(title)}">
  <meta property="og:description" content="${esc(description)}">
  <meta property="og:url" content="${url}">
  <link rel="canonical" href="${url}">
  <script type="application/ld+json">${JSON.stringify(ld).replace(/</g, '\\u003c')}</script>
  <link rel="stylesheet" href="${stylesheet}">
</head>
<body>
  ${header}

  <main class="${mainClass}">
${body}
  </main>

  ${footer}
</body>
</html>
`;
}

// Rank in each year, best at the top. Every point carries its rank as text.
function yearChart(history, name) {
  const pts = history.filter((h) => h.rank !== null);
  if (pts.length < 2) return '';
  // Same visual language as the table's annual-rank sparkline (rank-history.js): a thin line, rank 1 at the
  // top, only the latest rank labelled (the axis gives the rest), every year on hover or focus.
  const W = 420, H = 160, left = 36, right = 36, top = 12, bottom = 24;
  const best = Math.min(...pts.map((h) => h.rank)), worst = Math.max(...pts.map((h) => h.rank));
  // At least four ranks of height, so a move between #1 and #2 doesn't read as a collapse.
  const pad = Math.max(1, Math.round((worst - best) * 0.1));
  let lo = Math.max(1, best - pad), hi = Math.max(worst + pad, lo + 4);
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500].find((n) => (hi - lo) / n <= 4) ?? 1000;
  lo = Math.max(1, Math.floor(lo / step) * step); hi = Math.ceil(hi / step) * step;
  const x = (i) => left + (i * (W - left - right)) / (history.length - 1);
  const y = (rank) => top + ((rank - lo) / (hi - lo)) * (H - top - bottom);
  const f = (n) => n.toFixed(1);
  const ticks = lo === 1 ? [1] : [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) if (t >= 1 && (ticks.length === 0 || t - ticks.at(-1) >= step * 0.75)) ticks.push(t);
  let d = '', pen = false;
  history.forEach((h, i) => {
    if (h.rank === null) { pen = false; return; }
    d += `${pen ? 'L' : 'M'}${f(x(i))},${f(y(h.rank))}`;
    pen = true;
  });
  const firstI = history.findIndex((h) => h.rank !== null), lastI = history.findLastIndex((h) => h.rank !== null);
  const points = history.map((h, i) => {
    if (h.rank === null) return '';
    const px = x(i), py = y(h.rank), tipY = py - 12 < top ? py + 20 : py - 10;
    const end = i === firstI || i === lastI ? ' end' : '';
    return `<g class="pt${end}" tabindex="0"><title>${h.year}: #${h.rank}</title>` +
      `<circle class="hit" cx="${f(px)}" cy="${f(py)}" r="10"/><circle class="dot" cx="${f(px)}" cy="${f(py)}" r="3"/>` +
      `<text class="tip" x="${f(px)}" y="${f(tipY)}" text-anchor="middle">${h.year} · #${h.rank}</text></g>`;
  }).join('');
  return `<svg class="inst-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(`${name}: US rank by year. ${history.map((h) => `${h.year} ${h.rank === null ? 'unranked' : `#${h.rank}`}`).join(', ')}`)}">` +
    ticks.map((t) => `<line class="g" x1="${left}" x2="${W - right}" y1="${f(y(t))}" y2="${f(y(t))}"/><text class="a" x="${left - 10}" y="${f(y(t) + 4)}" text-anchor="end">#${t}</text>`).join('') +
    `<text class="a" x="${f(x(0))}" y="${H - 4}" text-anchor="middle">${history[0].year}</text>` +
    `<text class="a" x="${f(x(history.length - 1))}" y="${H - 4}" text-anchor="middle">${history.at(-1).year}</text>` +
    `<path class="line" d="${d}"/>${points}` +
    `<text class="v now" x="${f(x(lastI) + 8)}" y="${f(y(history[lastI].rank) + 4)}">#${history[lastI].rank}</text></svg>`;
}

// Which years each venue has credit for in the published data, for the coverage
// page. It reads the data files, so it cannot claim a year the rankings lack.
// A year the registry marks `source: "none"` (no edition, or merged) says why;
// `counted_in` names the venue whose source holds that year's papers.
export const COVERAGE_FROM = 2005;
export function coverageSummary(registry, rowsFor, last) {
  const inRange = (y) => y >= COVERAGE_FROM && y <= last;
  const names = new Map(Object.values(registry.areas).flatMap((area) => area.venues || []).map((v) => [v.key, v.display || v.key]));
  return {
    first: COVERAGE_FROM,
    last,
    areas: Object.entries(registry.areas).map(([id, area]) => ({
      name: area.name,
      default_on: area.default_on === true,
      venues: (area.venues || []).map((v) => {
        const years = [...new Set(rowsFor(id, v.key).filter((r) => r.a > 0).map((r) => r.y))]
          .filter(inRange).sort((a, b) => a - b);
        const unborn = (y) => v.kind === 'journal' && y < years[0];
        const gaps = Object.entries(v.years || {})
          .filter(([y, entry]) => entry.source === 'none' && inRange(+y) && !years.includes(+y));
        const elsewhere = gaps.filter(([, entry]) => entry.counted_in).map(([y, entry]) => {
          if (!names.has(entry.counted_in)) throw new Error(`${v.key} ${y}: counted_in names no venue: ${entry.counted_in}`);
          return [y, names.get(entry.counted_in)];
        });
        const none = Object.fromEntries(gaps.filter(([, entry]) => !entry.counted_in)
          .map(([y, entry]) => [y, unborn(+y) ? 'The journal had not started.' : entry.note || 'No edition']));
        return { name: v.display || v.key, kind: v.kind, years, none,
          ...(v.status === 'candidate' && { status: 'candidate' }),
          ...(elsewhere.length && { counted_in: Object.fromEntries(elsewhere) }) };
      }),
    })),
  };
}

export function buildBootstrap(fieldDir) {
  const read = (rel) => readFileSync(path.join(fieldDir, rel));
  const json = (rel) => JSON.parse(read(rel).toString('utf8'));
  const manifestBytes = read('data/manifest.json');
  const manifest = JSON.parse(manifestBytes.toString('utf8'));
  const manifestSha = createHash('sha256').update(manifestBytes).digest('hex');
  const to = Number(manifest.latest_complete_year);
  if (!Number.isInteger(to)) throw new Error(`${fieldDir}/data/manifest.json: latest_complete_year is missing`);
  const generated = String(manifest.generated_at || '');
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/.test(generated)) {
    throw new Error(`${fieldDir}/data/manifest.json: generated_at is missing`);
  }
  const from = to - 9;
  const region = DEFAULT_REGION;
  const registry = json('data/areas.json');
  const institutions = json('data/institutions.json');

  const countries = [...new Set(Object.values(institutions).map((m) => m.country).filter(Boolean))].sort();
  const paperYears = {};
  if (manifest.validation?.paper_files > 0) {
    for (const key of Object.keys(manifest.artifacts || {})) {
      const m = /^papers\/([^/]+)\/(\d{4})\.json$/.exec(key);
      if (m) (paperYears[m[1]] ??= []).push(Number(m[2]));
    }
    for (const arr of Object.values(paperYears)) arr.sort((a, b) => a - b);
  }

  const areas = {};
  const ys = {};
  const keptByArea = new Map();
  const usedInstIds = new Set();

  for (const [id, area] of Object.entries(registry.areas)) {
    const rows = json(`data/${id}.json`);
    let minY = Infinity;
    let maxY = -Infinity;
    const isDefault = area.default_on === true;
    const totals = isDefault ? new Map() : null;
    const kept = isDefault ? [] : null;
    for (const r of rows) {
      if (r.y < minY) minY = r.y;
      if (r.y > maxY) maxY = r.y;
      if (isDefault && institutions[r.i]?.country === region) {
        totals.set(r.y, (totals.get(r.y) || 0) + r.a);
        if (r.y >= from && r.y <= to) {
          usedInstIds.add(r.i);
          kept.push(r);
        }
      }
    }
    areas[id] = {
      n: area.name,
      c: area.cluster || 'Other',
      d: isDefault ? 1 : 0,
      e: Number.isFinite(minY) ? [minY, maxY] : null,
      v: (area.venues || []).map((v) => [v.key, v.display || v.key]),
    };
    if (isDefault) {
      ys[id] = [...totals.entries()].filter(([, total]) => total > 0).sort((a, b) => a[0] - b[0]);
      keptByArea.set(id, kept);
    }
  }

  const instList = [...usedInstIds].sort();
  const instIdx = new Map(instList.map((id, idx) => [id, idx]));
  const inst = instList.map((id) => {
    const meta = institutions[id];
    const sid = id.startsWith(OPENALEX_PREFIX) ? id.slice(OPENALEX_PREFIX.length) : id;
    const type = meta.type ?? '';
    return type === 'education' ? [sid, meta.name] : [sid, meta.name, type];
  });

  const data = {};
  for (const [id, kept] of keptByArea) {
    // Stable sort by institution index preserves each institution's original row order
    // so floating-point sums in computeRankings() are bit-for-bit identical.
    kept.sort((a, b) => instIdx.get(a.i) - instIdx.get(b.i));
    const ci = [];
    const cy = [];
    const cp = [];
    const ca = [];
    let prev = 0;
    for (const r of kept) {
      const idx = instIdx.get(r.i);
      ci.push(idx - prev);
      prev = idx;
      cy.push(r.y - from);
      cp.push(r.p);
      ca.push(r.a);
    }
    data[id] = [ci, cy, cp, ca];
  }

  return `${JSON.stringify({
    v: 1,
    manifest_sha256: manifestSha,
    lcy: to,
    gen: generated,
    region,
    from,
    to,
    countries,
    areas,
    paperYears,
    inst,
    ys,
    data,
  })}\n`;
}

export async function build(siteDir = path.join(ROOT, 'site')) {
  const files = new Map();
  const locs = [];
  const recorded = JSON.parse(readFileSync(PAGE_LIST, 'utf8'));
  for (const field of FIELDS) {
    for (const [rel, text] of await buildField(siteDir, field, recorded)) files.set(field.dir + rel, text);
    const pages = [...files.keys()].filter((rel) => rel.startsWith(`${field.dir}institution/`))
      .map((rel) => rel.replace(/index\.html$/, ''));
    locs.push(...['', 'methodology', 'coverage'].map((rel) => field.dir + rel),
      ...pages.filter((rel) => rel.endsWith('/institution/') || rel === 'institution/'),
      ...pages.filter((rel) => !rel.endsWith('/institution/') && rel !== 'institution/'));
  }
  // One sitemap for the combined source tree; split_sites.py divides it by address.
  const origin = pageMeta(files.get('index.html')).url;
  files.set('sitemap.xml', `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${locs.map((l) => `  <url><loc>${origin}${l}</loc></url>`).join('\n')}
</urlset>
`);
  files.set(path.relative(siteDir, PAGE_LIST), `${JSON.stringify(recorded, null, 1)}\n`);
  return files;
}

// The name, title, description and address a field's index.html gives itself.
function pageMeta(html) {
  const text = (pattern) => pattern.exec(html)[1].replace(/&amp;/g, '&');
  return {
    site: text(/<meta property="og:site_name" content="([^"]+)">/),
    title: text(/<title>([^<]+)<\/title>/),
    description: text(/<meta name="description" content="([^"]+)">/),
    url: text(/<link rel="canonical" href="([^"]+)">/),
  };
}

async function buildField(siteDir, field, recorded) {
  const fieldDir = path.join(siteDir, field.dir);
  const read = (rel) => readFileSync(path.join(fieldDir, rel));
  const json = (rel) => JSON.parse(read(rel).toString('utf8'));
  const load = (rel) => import(pathToFileURL(path.resolve(siteDir, rel)).href);
  const R = await load('core/rank.js');
  const H = await load('core/rank-history.js');

  const manifestBytes = read('data/manifest.json');
  const manifest = JSON.parse(manifestBytes.toString('utf8'));
  const paperAreas = new Set(manifest.validation?.paper_files > 0
    ? Object.keys(manifest.artifacts).flatMap(key => {
      const match = /^papers\/([^/]+)\/(\d{4})\.json$/.exec(key);
      return match ? [match[1]] : [];
    }) : []);
  const manifestHash = createHash('sha256').update(manifestBytes).digest('hex');
  const to = Number(manifest.latest_complete_year);
  if (!Number.isInteger(to)) throw new Error('manifest.json: latest_complete_year is missing');
  const generated = String(manifest.generated_at || '');
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/.test(generated)) throw new Error('manifest.json: generated_at is missing');
  let html = read('index.html').toString('utf8');
  const meta = pageMeta(html);
  const ORIGIN = meta.url;

  const registry = json('data/areas.json');
  const allAreas = R.listAreas(registry);
  const areas = R.defaultAreaIds(allAreas);
  const sel = { from: to - 9, to, region: DEFAULT_REGION, areas, disabledVenues: [] };
  const data = new Map(areas.map((id) => [id, json(`data/${id}.json`)]));
  const institutions = json('data/institutions.json');
  const ranked = R.computeRankings(sel, data, institutions);
  const rows = ranked.slice(0, PAGE_SIZE);
  if (rows.length < PAGE_SIZE) throw new Error(`Only ${rows.length} institutions ranked`);
  const extent = R.yearExtent(new Map(allAreas.map((a) => [a.id, json(`data/${a.id}.json`)])));

  const updated = new Date(generated)
    .toLocaleString('en-US', { month: 'long', day: 'numeric', year: 'numeric', hour: 'numeric', minute: 'numeric', timeZoneName: 'short', timeZone: 'America/Los_Angeles' });
  const years = `${sel.from}–${sel.to}`;
  const topList = `Top ${rows.length} US institutions in ${field.subject} research, ${years}`;
  const graph = [
    // Google's site name for search results. The lowercase host goes last, as its fallback.
    { '@type': 'WebSite', '@id': `${ORIGIN}#website`, name: meta.site, alternateName: [meta.site.replace(/Rankings$/, ' Rankings'), new URL(ORIGIN).host], url: ORIGIN },
    {
      '@type': 'Dataset', '@id': `${ORIGIN}#dataset`,
      name: meta.title, description: meta.description, url: ORIGIN,
      keywords: [...field.keywords, 'research output', 'university rankings'],
      creator: { '@type': 'Person', name: 'Edward Ding', url: 'https://eding.dev/' },
      isBasedOn: field.sources,
      isAccessibleForFree: true,
      temporalCoverage: `${extent.min}/${extent.max}`,
      dateModified: generated,
      includedInDataCatalog: { '@id': `${ORIGIN}#website` },
    },
    {
      '@type': 'ItemList', '@id': `${ORIGIN}#ranking`,
      name: topList,
      itemListOrder: 'https://schema.org/ItemListOrderAscending',
      numberOfItems: rows.length,
      itemListElement: rows.map((r) => ({ '@type': 'ListItem', position: r.rank, name: r.name })),
    },
  ];
  const ld = JSON.stringify({ '@context': 'https://schema.org', '@graph': graph }).replace(/</g, '\\u003c');

  html = replaceOnce(html, /<script type="application\/ld\+json">[\s\S]*?<\/script>/,
    `<script type="application/ld+json">${ld}</script>`, 'structured-data script');
  html = replaceOnce(html, /<p class="stamp" id="data-stamp">[^<]*<\/p>/,
    `<p class="stamp" id="data-stamp">Updated ${updated}</p>`, 'data stamp');
  html = replaceOnce(html, /<tbody id="ranking-body"[^>]*>[\s\S]*?<\/tbody>/,
    `<tbody id="ranking-body" data-prerender="${manifestHash}">\n${rows.map(rowHtml).join('\n')}\n</tbody>`, 'ranking body');
  const files = new Map([['index.html', html]]);
  const venueRows = (area, venue) => (existsSync(path.join(fieldDir, 'data', area, `${venue}.json`))
    ? json(`data/${area}/${venue}.json`) : []);
  const sourceRegistry = JSON.parse(readFileSync(path.join(ROOT, field.areasFile), 'utf8'));
  const statusByKey = new Map(Object.values(sourceRegistry.areas).flatMap((area) =>
    (area.venues || []).map((venue) => [venue.key, venue.status])));
  const coverageRegistry = { areas: Object.fromEntries(Object.entries(registry.areas).map(([id, area]) => [id, {
    ...area,
    venues: (area.venues || []).map((venue) => ({ ...venue, status: statusByKey.get(venue.key) ?? venue.status })),
  }])) };
  files.set('coverage-data.json', `${JSON.stringify(coverageSummary(coverageRegistry, venueRows, to))}\n`);
  files.set('bootstrap.json', buildBootstrap(fieldDir));

  // ---- One page per ranked institution ----
  const root = `/${field.dir}`;
  const shell = {
    site: meta.site,
    header: rooted(/<header class="site-header">[\s\S]*?<\/header>/.exec(html)[0], field.dir),
    footer: rooted(/<footer class="site-footer">[\s\S]*?<\/footer>/.exec(html)[0], field.dir).replace(/\s*<noscript>[\s\S]*?<\/noscript>/, ''),
    icons: rooted(html.match(/<link rel="(?:apple-touch-)?icon"[^>]*>/g).join('\n  '), field.dir),
    stylesheet: `${root}${/href="(styles\.css\?v=[\w-]+)"/.exec(html)[1]}`,
  };
  const areaRank = R.areaRanks(ranked);
  const annual = H.computeAnnualRanks({
    startYear: sel.from, endYear: sel.to, rankForResult: (row) => row.rank,
    rankingsForYear: (year) => R.computeRankings({ ...sel, from: year, to: year }, data, institutions),
  });
  const areaName = new Map(allAreas.map((a) => [a.id, a.name]));
  const updatedLine = `Updated ${updated}`;
  // The same Pacific date as the "Updated" line.
  const citeDate = new Date(generated).toLocaleDateString('en-CA', { timeZone: 'America/Los_Angeles' });
  const cite = (url) => `    <p class="stamp">Cite as: <cite dir="ltr">${meta.site}, ${citeDate}, ${url}</cite></p>`;
  const slugs = pageSlugs(recorded[field.id], rows);
  recorded[field.id] = Object.fromEntries(slugs);
  const slug = (r) => r && slugs.get(r.id.replace(OPENALEX_PREFIX, ''));
  const urlOf = (r) => `${ORIGIN}institution/${slug(r)}/`;
  const link = (r) => `<a href="${root}institution/${slug(r)}/">${esc(r.name)}</a>`;
  const crumbs = (items) => ({
    '@type': 'BreadcrumbList',
    itemListElement: items.map(([name, item], i) => ({ '@type': 'ListItem', position: i + 1, name, item })),
  });

  const card = (r, dir) => !slug(r) ? '<span></span>'
    : `<a class="inst-near ${dir}" href="${root}institution/${slug(r)}/"><span class="k">${dir === 'prev' ? '← ' : ''}#${r.rank}${dir === 'next' ? ' →' : ''}</span>${esc(r.name)}</a>`;

  ranked.forEach((r, i) => {
    if (!slug(r)) return;
    const byRank = r.perArea.map((a) => ({ ...a, name: areaName.get(a.area), rank: a.adj > 0 ? areaRank.get(a.area)?.get(r.id) ?? null : null }))
      .sort((p, q) => (p.rank ?? Infinity) - (q.rank ?? Infinity));
    const maxAdj = Math.max(...byRank.map((a) => a.adj));
    const areaRows = byRank.map((a) => {
      const count = fmtInt.format(a.pubs);
      const params = new URLSearchParams({ open: r.id.replace('https://openalex.org/', ''), papers: a.area });
      const papers = a.pubs && paperAreas.has(a.area)
        ? `<a href="${root}#${esc(params.toString())}" aria-label="View ${count} ${esc(a.name)} ${a.pubs === 1 ? 'paper' : 'papers'}">${count}</a>`
        : count;
      return `        <tr${a.rank ? '' : ' class="zero"'}><th scope="row">${esc(a.name)}</th>` +
        `<td class="num${a.rank && a.rank <= 10 ? ' top' : ''}">${a.rank ? `#${a.rank}` : '–'}</td>` +
        `<td class="bar"><span style="width:${((100 * a.adj) / maxAdj).toFixed(1)}%"></span></td>` +
        `<td class="num">${fmt1.format(a.adj)}</td><td class="num">${papers}</td></tr>`;
    }).join('\n');
    const history = H.institutionHistory(annual, r.id);
    const description = `${r.name} ranks #${r.rank} of ${fmtInt.format(ranked.length)} US institutions in ${field.subject} research, ${years}.`;
    const name = `${r.name} ${field.short} research ranking`;
    files.set(`institution/${slug(r)}/index.html`, page({
      title: `${name} · ${meta.site}`,
      description, url: urlOf(r), ...shell, mainClass: 'wrap inst-page',
      ld: { '@context': 'https://schema.org', '@graph': [
        { '@type': 'WebPage', '@id': urlOf(r), url: urlOf(r), name, description, dateModified: generated,
          isPartOf: { '@id': `${ORIGIN}#website` }, about: { '@type': r.type === 'education' ? 'CollegeOrUniversity' : 'Organization', name: r.name, sameAs: r.id } },
        crumbs([['Rankings', ORIGIN], ['Institutions', `${ORIGIN}institution/`], [r.name, urlOf(r)]]),
      ] },
      body: `    <p class="crumb"><a href="${root}institution/">Institutions</a></p>
    <h1>${esc(r.name)}</h1>
    <p class="lede">${esc(description)}</p>

    <dl class="inst-stats">
      <div class="lead"><dt>US rank</dt><dd>#${r.rank}<small> of ${fmtInt.format(ranked.length)}</small></dd></div>
      <div><dt><a href="${root}methodology">Score</a></dt><dd>${fmt2.format(r.score)}</dd></div>
      <div><dt><abbr data-metric="adj-count" tabindex="0" title="Each paper is worth 1, split evenly among its authors and their institutions.">Adjusted count</abbr></dt><dd>${fmt1.format(r.adjTotal)}</dd></div>
      <div><dt><abbr data-metric="papers" tabindex="0" title="Distinct papers with at least one author at this institution.">Papers</abbr></dt><dd>${fmtInt.format(r.pubTotal)}</dd></div>
    </dl>

${rankingsCta(`${root}#open=${esc(r.id.replace('https://openalex.org/', ''))}`)}

    <div class="inst-grid">
      <section>
        <h2>By research area</h2>
        <table class="inst-areas">
          <thead><tr><th scope="col">Area</th><th scope="col" class="num">US rank</th><th scope="col" colspan="2" class="num"><abbr data-metric="adj-count" tabindex="0" title="Each paper is worth 1, split evenly among its authors and their institutions.">Adj. count</abbr></th><th scope="col" class="num"><abbr data-metric="papers" tabindex="0" title="Distinct papers with at least one author at this institution.">Papers</abbr></th></tr></thead>
          <tbody>
${areaRows}
          </tbody>
        </table>
      </section>
      <section>
        <h2>US rank by year</h2>
        ${yearChart(history, r.name)}
        <nav class="inst-nears" aria-label="Ranked next to it">${card(ranked[i - 1], 'prev')}${card(ranked[i + 1], 'next')}</nav>
      </section>
    </div>
    <p class="stamp">${updatedLine} · <a href="${esc(R.reportUrl({ name: r.name, id: r.id, page: urlOf(r) }))}">Report a problem</a></p>
${cite(urlOf(r))}`,
    }));
  });

  const listUrl = `${ORIGIN}institution/`;
  files.set('institution/index.html', page({
    title: `${topList} · ${meta.site}`,
    description: topList, url: listUrl, ...shell,
    ld: { '@context': 'https://schema.org', '@graph': [
      { '@type': 'CollectionPage', '@id': listUrl, url: listUrl, name: topList,
        dateModified: generated, isPartOf: { '@id': `${ORIGIN}#website` } },
      crumbs([['Rankings', ORIGIN], ['Institutions', listUrl]]),
    ] },
    body: `    <h1>Institutions</h1>
    <p class="lede">${topList}</p>
    <p class="stamp">${updatedLine}</p>
${rankingsCta(root)}
    <ol class="inst-index">
${rows.map((r) => `      <li><span class="n">${r.rank}</span>${link(r)}<span class="s">${fmt2.format(r.score)}</span></li>`).join('\n')}
    </ol>
${cite(listUrl)}`,
    mainClass: 'wrap inst-page',
  }));

  return files;
}

// Generated institution folders on disk that the current data no longer produces.
export function staleFolders(siteDir, files) {
  return FIELDS.flatMap(({ dir }) => {
    const folder = path.join(siteDir, dir, 'institution');
    if (!existsSync(folder)) return [];
    return readdirSync(folder, { withFileTypes: true })
      .map((e) => `${dir}institution/${e.name}`)
      .filter((rel) => !rel.endsWith('.html') && !files.has(`${rel}/index.html`));
  });
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const siteDir = path.join(ROOT, 'site');
  const files = await build(siteDir);
  const changed = [...files].filter(([rel, text]) => {
    const target = path.join(siteDir, rel);
    return !existsSync(target) || readFileSync(target, 'utf8') !== text;
  });
  const stale = staleFolders(siteDir, files);
  if (process.argv.includes('--check')) {
    if (changed.length || stale.length) {
      console.error(`${changed.length + stale.length} generated files are out of date. Run: node pipeline/prerender_site.mjs`);
      process.exit(1);
    }
    console.log(`${files.size} generated files match the current data.`);
  } else {
    for (const [rel, text] of changed) {
      mkdirSync(path.dirname(path.join(siteDir, rel)), { recursive: true });
      writeFileSync(path.join(siteDir, rel), text);
    }
    for (const rel of stale) rmSync(path.join(siteDir, rel), { recursive: true });
    console.log(`Wrote ${changed.length} of ${files.size} generated files; removed ${stale.length} stale${stale.length ? `: ${stale.join(', ')}` : ''}.`);
  }
}
