import { sharedPageAsset, tr, th, uiAreaLabels } from './localization.js';

// Which years of each venue are in the rankings, from coverage-data.json.
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

export const shortName = (name) => /\(([^()]+)\)\s*$/.exec(name)?.[1] || name;

export function cellState(venue, year) {
  if (venue.years.includes(year)) return { cls: 'cov-ok', label: tr('{year}: in the rankings', { year }) };
  const counted = venue.counted_in?.[year];
  if (counted) return { cls: 'cov-none', label: tr('{year}: {reason}', { year, reason: tr('Papers are counted under {venue}.', { venue: counted }) }) };
  if (venue.none[year]) return { cls: 'cov-none', label: tr('{year}: {reason}', { year, reason: tr(venue.none[year]) }) };
  return { cls: 'cov-absent', label: tr('{year}: not in the rankings', { year }) };
}

export function renderCoverage({ first, last, areas }) {
  const years = Array.from({ length: last - first + 1 }, (_, i) => first + i);
  const head = `<tr><td></td>${years.map((y) =>
    `<th class="cov-year" scope="col"><span class="${y % 5 === 0 ? '' : 'visually-hidden'}">${y}</span></th>`).join('')}</tr>`;
  const row = (venue) => {
    const label = venue.kind === 'conference' ? shortName(venue.name) : venue.name;
    const title = label === venue.name ? '' : ` title="${esc(venue.name)}"`;
    const provisional = venue.status === 'candidate'
      ? ` <span class="muted">${th('Provisional')}</span>` : '';
    return `<tr><th scope="row"${title}>${esc(label)}${provisional}</th>` + years.map((y) => {
      const state = cellState(venue, y);
      return `<td><i class="cov-key ${state.cls}" title="${esc(state.label)}"></i><span class="visually-hidden">${esc(state.label)}</span></td>`;
    }).join('') + '</tr>';
  };
  const journalHeading = `<tr class="cov-group"><th colspan="${years.length + 1}" scope="colgroup">${th('Journals')}</th></tr>`;
  return areas.map((area) => {
    const conferences = area.venues.filter((v) => v.kind === 'conference');
    const journals = area.venues.filter((v) => v.kind !== 'conference');
    return `<section><h2>${esc(uiAreaLabels[area.name] || area.name)}${area.default_on ? '' : ` <span class="muted">${th('off by default')}</span>`}</h2>` +
      `<table class="cov" style="--cov-years:${years.length}"><thead>${head}</thead>` +
      (conferences.length ? `<tbody>${conferences.map(row).join('')}</tbody>` : '') +
      (journals.length ? `<tbody>${journalHeading}${journals.map(row).join('')}</tbody>` : '') +
      '</table></section>';
  }).join('');
}

async function init() {
  const out = document.getElementById('venues');
  if (!out) return;
  try {
    const res = await fetch(sharedPageAsset('coverage-data.json'));
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    out.innerHTML = renderCoverage(await res.json());
    document.getElementById('legend-absent').hidden = !out.querySelector('.cov-absent');
    const provisional = document.getElementById('legend-provisional');
    if (provisional) provisional.hidden = !out.querySelector('.cov th .muted');
  } catch {
    out.innerHTML = `<p class="error">${th('Could not load the venue list.')}</p>`;
  }
}

if (typeof document !== 'undefined') void init();
