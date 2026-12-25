// Side-by-side comparison of up to four schools.

import { renderComparison, compareSchools, searchOptions, ALL_AREAS } from './comparison.js';
import { ensureFullInstitutions } from './data.js';
import { createYearStrip } from './year-strip.js';
import { findInstitutions, renderTable, setStatus } from './table.js';
import { $, app, COMPARE_MAX, esc, fmt1, hashInstitutions, hashParams, isPartialYear, writeHash } from './state.js';
import { institutionLabel, th, tr } from './localization.js';

export function readComparisonHash() {
  const params = hashParams();
  app.compare.ids = hashInstitutions(params, 'compare').slice(0, COMPARE_MAX);
  app.compare.mode = params.get('view') === 'compare' ? 'compare' : 'rankings';
  if (app.compare.mode !== 'compare') stopComparisonPlayback();
  const year = Number(params.get('compare-year'));
  app.compare.year = params.has('compare-year') && Number.isInteger(year) && year >= app.sel.from && year <= app.sel.to ? year : null;
  app.compare.area = app.sel.areas.includes(params.get('compare-area')) ? params.get('compare-area') : null;
}

function setComparisonMode(mode) {
  if (!app.sel) return;
  if (mode !== 'compare') stopComparisonPlayback();
  else if (!app.fullInstitutions) void ensureFullInstitutions().catch(() => {});
  app.compare.mode = mode;
  updateComparison();
  if (mode === 'rankings') renderTable();
  writeHash(app.sel);
}

// Redraw after the chosen schools changed. A year and area need two schools.
function schoolsChanged() {
  if (app.compare.ids.length < 2) {
    stopComparisonPlayback();
    app.compare.year = null;
    app.compare.area = null;
  }
  if (app.result?.fromBootstrap && app.compare.ids.some((id) => !app.bootstrap?.instSet.has(id))) {
    writeHash(app.sel);
    app.refresh?.();
    return;
  }
  renderTable();
  updateComparison();
  writeHash(app.sel);
}

export function toggleComparisonSchool(id) {
  stopComparisonPlayback();
  const ids = app.compare.ids;
  const index = ids.indexOf(id);
  if (index >= 0) ids.splice(index, 1);
  else if (ids.length < COMPARE_MAX && Object.hasOwn(app.institutions, id)) ids.push(id);
  schoolsChanged();
}

function selectComparisonSchool(slot, id) {
  const ids = app.compare.ids;
  if (!id) ids.splice(slot, 1);
  else {
    const existing = ids.indexOf(id);
    if (existing >= 0 && slot < ids.length) { ids[existing] = ids[slot]; ids[slot] = id; }
    else if (existing < 0 && slot < ids.length) ids[slot] = id;
    else if (existing < 0 && ids.length < COMPARE_MAX) ids.push(id);
  }
  schoolsChanged();
  $(`compare-school-toggle-${Math.min(slot, ids.length - 1)}`)?.focus();
}

function clearComparison() {
  app.compare.ids = [];
  schoolsChanged();
}

// Back to the whole period and all areas; the chosen schools stay.
function resetComparison() {
  stopComparisonPlayback();
  app.compare.year = null;
  app.compare.area = null;
  updateComparison();
  writeHash(app.sel);
  document.querySelector?.('[data-whole-period]')?.focus({ preventScroll: true });
}

function renderComparisonSearchResults(slot, query) {
  const container = $(`compare-results-${slot}`);
  if (!container || !app.result) return;
  const ranked = app.result.rows.map(r => ({ id: r.id, name: r.name }));
  let candidates = findInstitutions(ranked, query || '').slice(0, query?.trim() ? 15 : 10);
  if (query?.trim() && candidates.length < 10) {
    if (!app.fullInstitutions && app.bootstrap) {
      ensureFullInstitutions().then(() => {
        const input = $(`compare-search-${slot}`);
        if (input && input.value === query) renderComparisonSearchResults(slot, query);
      }).catch(() => {});
    }
    // Institutions outside the current selection can still be compared.
    const seen = new Set(ranked.map(r => r.id));
    const rest = Object.entries(app.institutions).filter(([id]) => !seen.has(id)).map(([id, meta]) => ({ id, name: meta.name || id }));
    candidates = candidates.concat(findInstitutions(rest, query).slice(0, 15 - candidates.length));
  }
  if (!candidates.length) {
    container.innerHTML = `<div class="compare-search-empty">${th('No institutions match “{query}”', { query })}</div>`;
    return;
  }
  container.innerHTML = searchOptions(candidates, slot, app.compare.ids[slot], app.institutions);
}

// Arrow keys move between the search box and its matches, Enter takes the
// first match and Escape closes the picker.
function schoolSearchKey(e, isInput) {
  const side = Number(e.target.dataset.schoolSide);
  const first = $(`compare-results-${side}`).querySelector('.compare-search-item');
  if (e.key === 'ArrowDown') {
    (isInput ? first : e.target.nextElementSibling)?.focus();
  } else if (e.key === 'ArrowUp' && !isInput) {
    (e.target.previousElementSibling || $(`compare-search-${side}`)).focus();
  } else if (e.key === 'Enter' && isInput) {
    if (first) selectComparisonSchool(side, first.dataset.selectSchool);
  } else if (e.key === 'Escape') {
    const details = e.target.closest('details');
    if (details) details.open = false;
    const toggle = $(`compare-school-toggle-${side}`);
    if (toggle) toggle.focus(); else document.activeElement?.blur();
  } else return;
  e.preventDefault();
}

export function bindComparisonEvents() {
  $('view-rankings').addEventListener('click', () => setComparisonMode('rankings'));
  $('view-compare').addEventListener('click', () => setComparisonMode('compare'));
  $('comparison-tray').addEventListener('click', e => {
    const remove = e.target.closest('[data-remove-school]');
    if (remove) toggleComparisonSchool(remove.dataset.removeSchool);
    if (e.target.closest('[data-open-comparison]')) setComparisonMode('compare');
    if (e.target.closest('[data-clear-comparison]')) clearComparison();
  });
  const panel = $('comparison-view');
  const showMatches = e => {
    if (e.target.matches('.compare-search-input')) {
      renderComparisonSearchResults(Number(e.target.dataset.schoolSide), e.target.value);
    }
  };
  panel.addEventListener('input', showMatches);
  panel.addEventListener('focusin', showMatches);
  panel.addEventListener('click', e => {
    if (e.target.closest('[data-reset-comparison]')) { resetComparison(); return; }
    const item = e.target.closest('[data-select-school]');
    if (item) { selectComparisonSchool(Number(item.dataset.schoolSide), item.dataset.selectSchool); return; }
    if (e.target.closest('[data-play-years]')) {
      if (app.compare.playing) stopComparisonPlayback();
      else startComparisonPlayback();
      return;
    }
    if (e.target.closest('[data-show-areas]')) {
      app.compare.showAll = !app.compare.showAll;
      updateComparison(true);
      panel.querySelector('[data-show-areas]')?.focus({ preventScroll: true });
      return;
    }
    const remove = e.target.closest('[data-remove-school]');
    if (remove) { toggleComparisonSchool(remove.dataset.removeSchool); return; }
    const area = e.target.closest('[data-compare-area]');
    const year = e.target.closest('[data-compare-year]');
    if (area) app.compare.area = area.dataset.compareArea === ALL_AREAS ? null : area.dataset.compareArea;
    else if (year) { stopComparisonPlayback(); app.compare.year = Number(year.dataset.compareYear); }
    else if (e.target.closest('[data-whole-period]')) { stopComparisonPlayback(); app.compare.year = null; }
    else return;
    updateComparison(true);
    writeHash(app.sel);
    const selector = area ? `[data-compare-area="${CSS.escape(area.dataset.compareArea)}"]`
      : year ? `[data-compare-year="${year.dataset.compareYear}"]` : '[data-whole-period]';
    panel.querySelector(selector)?.focus({ preventScroll: true });
  });
  panel.addEventListener('keydown', e => {
    const isInput = e.target.matches('.compare-search-input');
    if (isInput || e.target.matches('.compare-search-item')) {
      schoolSearchKey(e, isInput);
      return;
    }
    const point = e.target.closest('[data-compare-year]');
    if (point && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault();
      point.dispatchEvent(new Event('click', { bubbles: true }));
    }
  });
  panel.addEventListener('toggle', e => {
    if (!e.target.matches('.compare-school-edit') || !e.target.open) return;
    const input = e.target.querySelector('.compare-search-input');
    input.value = '';
    renderComparisonSearchResults(Number(input.dataset.schoolSide), '');
    setTimeout(() => input.focus(), 30);
  }, true);
  document.addEventListener('visibilitychange', () => { if (document.hidden) stopComparisonPlayback(); });
  let lastWidth = 0;
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(entries => {
    const width = Math.round(entries[0].contentRect.width);
    if (width > 0 && width !== lastWidth) {
      lastWidth = width;
      // A one-school panel has no plot to resize. Replacing it would drop
      // focus and close its search suggestions during the first layout.
      if (app.compare.mode === 'compare' && panel.querySelector('.compare-history')) updateComparison(true);
    }
  }).observe(panel);
}

export function stopComparisonPlayback() {
  clearTimeout(app.compare.playTimer);
  app.compare.playTimer = null;
  app.compare.playing = false;
  const button = document.querySelector?.('[data-play-years]');
  if (button) { button.textContent = tr('▶ Play'); button.setAttribute('aria-pressed', 'false'); }
}

function startComparisonPlayback() {
  if (!app.result || app.result.sel.from === app.result.sel.to || app.compare.ids.length < 2) return;
  stopComparisonPlayback();
  app.compare.playing = true;
  const advance = () => {
    if (!app.compare.playing || app.compare.mode !== 'compare' || !app.result || app.compare.ids.length < 2) { stopComparisonPlayback(); return; }
    const { from, to } = app.result.sel;
    app.compare.year = app.compare.year === null || app.compare.year >= to ? from : app.compare.year + 1;
    updateComparison(true);
    writeHash(app.sel);
    app.compare.playTimer = setTimeout(advance, 1000);
  };
  advance();
}

// The comparison panel's strip picks one year inside the selected range.
// Bars are each school's adjusted count over all selected areas.
function syncCompareStrip(panel) {
  const el = panel.querySelector('#compare-year');
  if (!el) { app.compareStrip = null; return; }
  const { sel, data } = app.result;
  if (!app.compareStrip || app.compareStrip.el !== el) {
    const setYear = (year) => {
      stopComparisonPlayback();
      app.compare.year = year;
      updateComparison(true);
    };
    const strip = createYearStrip(el, {
      mode: 'single',
      label: tr('Year'),
      onPreview: setYear,
      onChange: (year) => { setYear(year); writeHash(app.sel); },
    });
    const areas = compareSchools(data, sel.areas, app.compare.ids, sel.from, sel.to);
    const years = [];
    for (let y = sel.from; y <= sel.to; y++) {
      const values = app.compare.ids.map((_, k) => areas.reduce((sum, a) => sum + a.years[y - sel.from].values[k], 0));
      years.push({ year: y, values, partial: isPartialYear(y), text: tr('{year} · all areas {counts}', { year: y, counts: values.map((v) => fmt1.format(v)).join(' · ') }) });
    }
    strip.setData(years);
    app.compareStrip = { el, strip };
  }
  app.compareStrip.strip.setRange(app.compare.year);
}

export function updateComparison(preserveControls = false) {
  if (app.compare.ids.length < 2) stopComparisonPlayback();
  const active = app.compare.mode === 'compare';
  $('ranking-view').hidden = active;
  $('comparison-view').hidden = !active;
  $('view-rankings').setAttribute('aria-pressed', String(!active));
  $('view-compare').setAttribute('aria-pressed', String(active));
  $('comparison-count').textContent = app.compare.ids.length ? `(${app.compare.ids.length})` : '';
  $('search').closest('.field').hidden = active;
  $('export').closest('.field').hidden = active;
  const names = app.compare.ids.map(id => institutionLabel(id, app.institutions[id]?.name || id));
  $('comparison-tray').hidden = active;
  $('comparison-tray').innerHTML = names.map((name, i) => `<span class="compare-chip">${esc(name)}<button type="button" data-remove-school="${esc(app.compare.ids[i])}" aria-label="${th('Remove {name} from comparison', { name })}">×</button></span>`).join('')
    + (names.length ? (names.length >= 2 ? `<button type="button" class="link" data-open-comparison>${th('Compare →')}</button> ` : '') + `<button type="button" class="link" data-clear-comparison>${th('Clear')}</button>` : '');
  const panel = $('comparison-view');
  if (!app.result) {
    panel.innerHTML = '';
    return;
  }
  const { sel } = app.result;
  if (app.compare.year !== null && (app.compare.year < sel.from || app.compare.year > sel.to)) app.compare.year = null;
  if (app.compare.area && !sel.areas.includes(app.compare.area)) app.compare.area = null;
  const segments = row => [...row.querySelectorAll('.compare-seg')].map(seg => seg.style.flexGrow);
  const previous = new Map([...panel.querySelectorAll('[data-compare-area]')].map(row => [row.dataset.compareArea, segments(row)]));
  const html = renderComparison({ result: app.result, ids: app.compare.ids, institutions: app.institutions,
    areaById: app.areaById, year: app.compare.year, area: app.compare.area, showAll: app.compare.showAll,
    playing: app.compare.playing, width: Math.max(300, panel.clientWidth || 640) });
  if (preserveControls && panel.querySelector('.compare-areas')) {
    // Keep the year strip alive while dragging so it retains pointer capture.
    const template = document.createElement('template');
    template.innerHTML = html;
    for (const selector of ['.compare-areas', '.compare-history']) {
      panel.querySelector(selector).replaceWith(template.content.querySelector(selector));
    }
    panel.querySelector('.compare-time output').textContent = app.compare.year ?? (sel.from === sel.to ? String(sel.from) : `${sel.from}–${sel.to}`);
    panel.querySelector('[data-reset-comparison]').hidden = template.content.querySelector('[data-reset-comparison]').hidden;
    const total = panel.querySelector('[data-whole-period]');
    total.setAttribute('aria-pressed', String(app.compare.year === null));
    total.classList.toggle('active', app.compare.year === null);
    const play = panel.querySelector('[data-play-years]');
    play.textContent = app.compare.playing ? tr('Pause') : tr('▶ Play');
    play.setAttribute('aria-pressed', String(app.compare.playing));
  } else panel.innerHTML = html;
  syncCompareStrip(panel);
  if (active && !app.loading) setStatus('');
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  for (const row of panel.querySelectorAll('[data-compare-area]')) {
    const before = previous.get(row.dataset.compareArea);
    if (!before) continue;
    row.querySelectorAll('.compare-seg').forEach((seg, k) => {
      const after = seg.style.flexGrow;
      if (seg.animate && before[k] !== undefined && before[k] !== after) {
        seg.animate([{ flexGrow: before[k] }, { flexGrow: after }], { duration: 420, easing: 'cubic-bezier(.22,.8,.2,1)' });
      }
    });
  }
}
