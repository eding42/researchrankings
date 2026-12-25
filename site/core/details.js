// The expanded row of one institution.

import { areaRanks, reportUrl } from './rank.js';
import { institutionHistory, renderRankHistory } from './rank-history.js';
import { facultyDefinition, renderFacultyCount } from './faculty.js';
import { ensureManifest, fetchJson } from './data.js';
import { ensureAnnualRanks } from './trends.js';
import { app, esc, fmt1, fmtInt } from './state.js';
import { institutionLabel, th, tr } from './localization.js';

const adjusted = (label) => `<abbr data-metric="adj-count" tabindex="0" title="${th('Each paper is worth 1, split evenly among its authors and their institutions.')}">${label}</abbr>`;
const PAPERS = `<abbr data-metric="papers" tabindex="0" title="${th('Distinct papers with at least one author at this institution.')}">${th('Papers')}</abbr>`;

// Phones hide the optional columns. The faculty column exists only once counts load.
export function tableColumns(compact) {
  if (compact) return 3;
  return facultyDefinition(app.faculty) ? 7 : 6;
}

function facultyTotal(id) {
  const count = renderFacultyCount(app.faculty.get(id));
  if (!count) return '';
  return `<div><dt><abbr data-metric="faculty" tabindex="0" title="${esc(facultyDefinition(app.faculty))}">${th('Faculty')}</abbr></dt><dd>${count}</dd></div>`;
}

// Fetch the release decisions only when a row is first expanded.
let unitIndex;
export async function showUnits(container, { from, to }) {
  const id = container.dataset.units;
  try {
    unitIndex ??= Promise.all([fetchJson(`${app.config.dataPath}institution-umbrellas.json`), fetchJson(app.config.unitNamesPath)])
      .then(([{ decisions, to_year: reviewed }, names]) => {
        const index = new Map();
        for (const decision of decisions) {
          for (const target of decision.targets) {
            if (!index.has(target.id)) index.set(target.id, []);
            // Ownership that held to the end of the review continues.
            index.get(target.id).push({ ...decision, ends: decision.to_year === reviewed ? Infinity : decision.to_year, name: names[decision.unit_id] || decision.unit_id });
          }
        }
        return index;
      });
    const index = await unitIndex;
    const records = (index.get(id) || []).filter(d => d.from_year <= to && d.ends >= from)
      .sort((a, b) => a.name.localeCompare(b.name));
    if (!records.length) return;
    const units = new Map(records.map(d => [d.unit_id, d]));
    const items = Array.from(units.values(), d => {
      const name = esc(d.name);
      return /^https?:\/\//.test(d.evidence_url)
        ? `<li><a href="${esc(d.evidence_url)}" target="_blank" rel="noopener">${name}</a></li>`
        : `<li>${name}</li>`;
    });
    container.innerHTML = `<details><summary>${th('Included units ({count})', { count: units.size })}</summary>
      <ul>${items.join('')}</ul></details>`;
  } catch {
    unitIndex = undefined;
    container.textContent = tr('Could not load affiliation details.');
  }
}

export function detailRow(r, did) {
  const columns = tableColumns(typeof matchMedia === 'function' && matchMedia('(max-width: 600px)').matches);
  const result = app.result;
  ensureAnnualRanks(result);
  const displayName = institutionLabel(r.id, r.name);
  const canonicalName = displayName !== r.name ? `<p class="institution-original-name" lang="en">${esc(r.name)}</p>` : '';
  const trend = renderRankHistory(
    institutionHistory(result.annualRanks, r.id), displayName, tr('selected areas, venues and region')
  );
  result.areaRanks ??= areaRanks(result.rows);
  const items = r.perArea
    .map((x, idx) => ({ ...x, idx, rank: result.areaRanks.get(x.area)?.get(r.id), name: app.areaById.get(x.area)?.name || x.area }))
    .sort((a, b) => b.adj - a.adj || a.idx - b.idx);
  const { from, to } = result.sel;
  const body = items.map((x) => {
    const count = fmtInt.format(x.pubs);
    let hasEvidence = false;
    if (x.pubs) {
      const years = app.paperYears?.[x.area];
      if (years) {
        hasEvidence = years.some((year) => year >= from && year <= to);
      } else {
        for (let year = from; year <= to && !hasEvidence; year++) {
          hasEvidence = Object.hasOwn(app.paperArtifacts, `papers/${x.area}/${year}.json`);
        }
      }
    }
    const papers = hasEvidence
      ? `<button type="button" class="paper-count" data-paper-area="${esc(x.area)}" data-paper-institution="${esc(r.id)}" aria-haspopup="dialog" aria-label="${x.pubs === 1 ? th('View 1 {area} paper', { area: x.name }) : th('View {count} {area} papers', { count, area: x.name })}">${count}</button>`
      : count;
    return `<tr class="${x.adj === 0 ? 'zero' : ''}">` +
      `<td>${esc(x.name)}</td>` +
      `<td class="num">${x.rank ? `#${fmtInt.format(x.rank)}` : '—'}</td>` +
      `<td class="num">${fmt1.format(x.adj)}</td>` +
      `<td class="num">${papers}</td></tr>`;
  }).join('');
  return `<tr class="detail" id="${did}"><td colspan="${columns}">` +
    canonicalName + trend +
    `<dl class="institution-totals" aria-label="${th('Institution totals')}">` +
    `<div><dt>${adjusted(th('Adjusted count'))}</dt><dd>${fmt1.format(r.adjTotal)}</dd></div>` +
    `<div><dt>${PAPERS}</dt><dd>${fmtInt.format(r.pubTotal)}</dd></div>${facultyTotal(r.id)}</dl>` +
    `<table class="breakdown"><caption>${th('Credit by research area')}</caption>` +
    `<thead><tr><th scope="col">${th('Area')}</th><th scope="col" class="num">${th('Rank')}</th><th scope="col" class="num">${adjusted(th('Adj. count'))}</th><th scope="col" class="num">${PAPERS}</th></tr></thead>` +
    `<tbody>${body}</tbody></table>` +
    (app.config.unitNamesPath ? `<div data-units="${esc(r.id)}"></div>` : '') +
    `<p class="report"><a href="${esc(reportUrl({ name: r.name, id: r.id, page: typeof location === 'object' ? location.href : '' }))}" target="_blank" rel="noopener">${th('Report a problem')}</a></p></td></tr>`;
}

export async function showPaperDetails(trigger) {
  const { areaById, result } = app;
  const id = trigger.dataset.paperInstitution;
  const area = trigger.dataset.paperArea;
  const meta = areaById.get(area);
  const row = result?.rows.find(r => r.id === id);
  if (!meta || !row) return;
  const { openPaperDetails } = await import('./paper-details.js');
  const { from, to } = result.sel;
  const counts = new Map();
  for (const record of result.data.get(area)) {
    if (record.i === id && record.y >= from && record.y <= to) {
      counts.set(record.y, (counts.get(record.y) || 0) + record.p);
    }
  }
  openPaperDetails({
    trigger, id, area, name: row.name, displayName: institutionLabel(id, row.name), areaName: meta.name, counts, from, to,
    papers: row.perArea.find(item => item.area === area).pubs,
    venueNames: new Map(meta.venues.map(venue => [venue.key, venue.display])),
    esc,
    async loadYear(year) {
      const path = `papers/${encodeURIComponent(area)}/${year}.json`;
      if (!Object.hasOwn(app.paperArtifacts, path) && !app.fullManifest) {
        await ensureManifest();
      }
      const artifact = app.paperArtifacts[path];
      if (!artifact?.sha256) throw new Error('Paper evidence unavailable for this year');
      const payload = await fetchJson(`${app.config.dataPath}${path}?v=${encodeURIComponent(artifact.sha256)}`);
      return (payload.i[id] || []).flatMap(([index, credit, positions]) => {
        const [identity, title, venue, names, source] = payload.p[index];
        if (result.sel.disabledVenues.includes(`${area}:${venue}`)) return [];
        return [{ identity, title, venue, credit, source, authors: positions.map(pos => names[pos]).filter(Boolean) }];
      });
    },
  });
}
