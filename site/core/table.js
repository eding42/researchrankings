// The ranking table: rows, sorting, status line and pager.

import {
  MIN_ADJ_COUNT, nextTrendSort, searchRows, sortRowsByMetric, sortRowsByTrend, splitLowCredit,
} from './rank.js';
import { facultyDefinition, renderFacultyCount } from './faculty.js';
import { detailRow, showUnits } from './details.js';
import { ensureTrendComparison, scheduleTrends, trendCell, trendMovement, trendWindowLabel } from './trends.js';
import { $, app, COMPARE_MAX, countryName, esc, fmt1, fmt2, fmtInt, PAGE_SIZE } from './state.js';
import { institutionAliases, institutionLabel, th, tr, uiLocale, nextTriangle } from './localization.js';

const TYPE_LABELS = {
  facility: { label: tr('Facility'), title: tr('Research facility / observatory') },
  government: { label: tr('Gov'), title: tr('Government agency / survey') },
  nonprofit: { label: tr('Non-profit'), title: tr('Non-profit research institute') },
};

function instTypeBadge(type) {
  if (!type || type === 'education') return '';
  const meta = TYPE_LABELS[type] || { label: type, title: type };
  return ` <abbr class="inst-type" title="${esc(meta.title)}">${esc(meta.label)}</abbr>`;
}

export function setStatus(text) { $('status').textContent = text; }

export function clearTable() {
  $('ranking-body').innerHTML = '';
  $('pager').hidden = true;
  $('toggle-low-credit').parentElement.hidden = true;
  $('export').disabled = true;
  syncTrendSort();
}

export function findInstitutions(rows, query) {
  return searchRows(rows, query, row => row.name, row => institutionAliases(row.id), uiLocale);
}

export function filteredRows() {
  if (!app.result) return [];
  const matches = findInstitutions(app.result.rows, app.query);
  return sortRows(app.showLowCredit ? matches : splitLowCredit(matches).main);
}

function sortRows(rows) {
  const result = app.result;
  const order = facultySortOrder();
  if (order !== 'none') {
    return sortRowsByMetric(rows, order, (r) => app.faculty.get(r.id)?.headcount);
  }
  if (!isTrendSort() || !result.windows) return rows;
  ensureTrendComparison(result);
  const cohort = rows.filter((r) => result.trendRanks.has(r.id));
  const sorted = sortRowsByTrend(cohort, app.sort, (r) => trendMovement(r, result));
  return sorted.concat(rows.filter((r) => !result.trendRanks.has(r.id)));
}

export function renderTable() {
  if (!app.result) return;
  const { rows: all } = app.result;
  scheduleTrends(app.result, renderTable);
  const rows = filteredRows();
  const visible = rows.slice(0, app.shown);
  const lowCount = splitLowCredit(findInstitutions(all, app.query)).low.length;
  let status;
  if (!all.length) status = tr('No institutions have papers for these filters.');
  else if (app.query) status = tr('{count} of {total} institutions', { count: fmtInt.format(rows.length), total: fmtInt.format(all.length) });
  else status = tr('{count} institutions', { count: fmtInt.format(app.showLowCredit ? all.length : splitLowCredit(all).main.length) });
  if (isTrendSort() && app.result.trendRanks?.size) {
    status += ' · ' + tr('Trend compares top {count} by score', { count: app.result.trendRanks.size });
  }
  if (!app.loading && app.compare.mode !== 'compare') setStatus(status);

  syncFacultyColumn();
  const hasFaculty = Boolean(facultyDefinition(app.faculty));
  let html = '';
  for (const r of visible) {
    const open = app.expanded.has(r.id);
    const did = `detail-${r.id.replace(/\W/g, '')}`;
    html += `<tr class="inst-row${open ? ' open' : ''}">` +
      `<td class="num rank">${r.tied ? `<span title="${th('Tied')}">${r.rank}</span>` : r.rank}</td>` +
      `<td class="name"><div class="inst-name-line"><span class="inst-name-main"><button type="button" class="inst" data-id="${esc(r.id)}" aria-expanded="${open}" aria-controls="${did}">` +
      `<span class="tri" aria-hidden="true">${open ? '▾' : nextTriangle}</span><bdi>${esc(institutionLabel(r.id, r.name))}</bdi></button>` +
      (r.country ? ` <abbr class="cc" title="${esc(countryName(r.country))}">${esc(r.country)}</abbr>` : '') +
      (app.config.hasSectorFilter ? instTypeBadge(r.type) : '') +
      `</span>${open ? comparisonAction(r) : ''}</div></td>` +
      `<td class="num score">${fmt2.format(r.score)}</td>` +
      `<td class="num opt">${fmt1.format(r.adjTotal)}</td>` +
      `<td class="num opt">${fmtInt.format(r.pubTotal)}</td>` +
      (hasFaculty ? `<td class="num opt faculty-cell">${renderFacultyCount(app.faculty.get(r.id)) || '—'}</td>` : '') +
      `<td class="num opt trend-cell">${trendCell(r, app.result)}</td></tr>`;
    if (open) html += detailRow(r, did);
  }
  $('ranking-body').innerHTML = html;
  for (const container of $('ranking-body').querySelectorAll('[data-units]')) {
    showUnits(container, app.result.sel);
  }
  $('export').disabled = app.loading || !all.length;
  syncTrendSort();

  const left = rows.length - visible.length;
  $('pager').hidden = left <= 0;
  if (left > 0) {
    $('show-more').textContent = tr('Show {count} more', { count: fmtInt.format(Math.min(PAGE_SIZE, left)) });
    $('show-all').textContent = tr('Show all {count}', { count: fmtInt.format(rows.length) });
  }
  // Offered at the end of the list, where the left-out rows would be.
  const toggle = $('toggle-low-credit');
  toggle.parentElement.hidden = !lowCount || left > 0;
  toggle.textContent = app.showLowCredit
    ? tr('Hide {count} with adjusted count below {cutoff}', { count: fmtInt.format(lowCount), cutoff: MIN_ADJ_COUNT })
    : tr('Show {count} with adjusted count below {cutoff}', { count: fmtInt.format(lowCount), cutoff: MIN_ADJ_COUNT });
}

export function isTrendSort() {
  return app.sort === 'improved' || app.sort === 'declined';
}

// The Trend header is a real button: click (or Enter/Space) cycles score order,
// most improved first, then least improved first. aria-sort reports the state.
function syncTrendSort() {
  const th = document.querySelector('#ranking-table thead th.trend-cell');
  const button = th?.querySelector('button[data-sort="trend"]');
  if (!th || !button) return;
  const mode = isTrendSort() ? app.sort : 'score';
  const windows = app.result?.windows;
  const heading = windows && windows.early.from === windows.early.to ? tr('Rank change') : tr('Trend');
  th.setAttribute('aria-sort', mode === 'improved' ? 'descending' : mode === 'declined' ? 'ascending' : 'none');
  button.dataset.state = mode;
  button.disabled = !windows || app.result.rows.length < 2;
  button.firstChild.nodeValue = `${heading} `;
  const description = windows
    ? tr('Change in rank among the top institutions by score, {early} vs. {late}.', { early: trendWindowLabel(windows.early), late: trendWindowLabel(windows.late) })
    : tr('Select at least two complete years to compare ranks.');
  button.dataset.originalTitle = description;
  if (button.hasAttribute('title')) button.title = description;
  button.setAttribute('aria-description', description);
  const label = mode === 'improved'
    ? tr('{heading}, sort by largest drop', { heading })
    : mode === 'declined'
      ? tr('{heading}, restore score order', { heading })
      : tr('{heading}, sort by largest gain', { heading });
  button.setAttribute('aria-label', label);
  const indicator = button.querySelector('.sort-indicator');
  if (indicator) indicator.textContent = mode === 'improved' ? '▲' : mode === 'declined' ? '▼' : '↕';
}

export function cycleTrendSort() {
  if (!app.result?.windows) return;
  app.sort = nextTrendSort(isTrendSort() ? app.sort : 'score');
  app.shown = PAGE_SIZE;
  renderTable();
}

function facultySortOrder() {
  if (app.sort === 'faculty-desc') return 'descending';
  if (app.sort === 'faculty-asc') return 'ascending';
  return 'none';
}

export function cycleFacultySort() {
  if (!app.result) return;
  const order = facultySortOrder();
  app.sort = order === 'descending' ? 'faculty-asc' : order === 'ascending' ? 'score' : 'faculty-desc';
  app.shown = PAGE_SIZE;
  renderTable();
}

function comparisonAction(row) {
  const selected = app.compare.ids.includes(row.id);
  const disabled = app.compare.ids.length >= COMPARE_MAX && !selected;
  const name = institutionLabel(row.id, row.name);
  const label = selected ? tr('Remove {name} from comparison', { name }) : tr('Add {name} to comparison', { name });
  const icon = selected ? '<path d="m3 7 3 3 5-6"/>' : '<rect x="2" y="5" width="7" height="7" rx="1"/><path d="M5 5V2h7v7H9"/>';
  return `<button type="button" class="inst-compare${selected ? ' selected' : ''}" data-compare-id="${esc(row.id)}" aria-pressed="${selected}" aria-label="${esc(label)}"${disabled ? ` title="${th('Compare up to {count} institutions', { count: COMPARE_MAX })}" disabled` : ''}><svg width="13" height="13" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true">${icon}</svg><span>${selected ? th('Added') : th('Compare')}</span></button>`;
}

// Added by script, so fields without counts and the prerendered table keep six columns.
function syncFacultyColumn() {
  const row = document.querySelector('#ranking-table thead tr');
  if (!row) return;
  const definition = facultyDefinition(app.faculty);
  const existing = row.querySelector('th.faculty-cell');
  if (!definition) { existing?.remove(); return; }
  const th = existing || document.createElement('th');
  if (!existing) {
    th.scope = 'col';
    th.className = 'num opt faculty-cell';
    th.innerHTML = `<button type="button" class="sort-header" data-sort="faculty" data-metric="faculty"><abbr>${esc(tr('Faculty'))}</abbr> <span class="sort-indicator" aria-hidden="true"></span></button>`;
    row.insertBefore(th, row.querySelector('th.trend-cell'));
  }
  const order = facultySortOrder();
  th.setAttribute('aria-sort', order);
  const button = th.querySelector('button');
  button.title = definition;
  button.setAttribute('aria-label', order === 'descending' ? tr('Sort by fewest faculty')
    : order === 'ascending' ? tr('Faculty, restore score order') : tr('Sort by most faculty'));
  button.querySelector('.sort-indicator').textContent =
    order === 'descending' ? '▼' : order === 'ascending' ? '▲' : '↕';
}
