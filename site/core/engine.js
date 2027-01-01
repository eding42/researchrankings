// ResearchRankings front end. Plain ES modules, no build step. This file starts the
// page, handles filter changes and runs the update cycle.

import {
  computeRankings, defaultAreaIds, encodeState, listAreas, rankingsToCsv, regionMatches, splitLowCredit,
  trendWindows, yearExtent,
} from './rank.js';
import { createYearStrip, denseStart } from './year-strip.js';
import { facultyIndex } from './faculty.js';
import {
  offerLocalRegion, renderAreaGroups, renderRegionOptions, renderYearOptions, showYears, syncControls,
} from './controls.js';
import {
  bindComparisonEvents, readComparisonHash, stopComparisonPlayback, toggleComparisonSchool, updateComparison,
} from './compare-view.js';
import { ensureFullInstitutions, fetchJson, loadAreaData, loadBootstrap, loadManifest } from './data.js';
import { showPaperDetails, tableColumns } from './details.js';
import {
  clearTable, cycleFacultySort, cycleTrendSort, filteredRows, isTrendSort, renderTable, setStatus,
} from './table.js';
import { bindHeaderTooltips } from './tooltips.js';
import {
  $, app, CURRENT_YEAR, DEFAULT_CONFIG, esc, fmtInt, hashInstitutions, hashParams, isPartialYear, PAGE_SIZE,
  rawHashInstitutions, readHash, writeHash,
} from './state.js';
import { th, tr, uiAreas, uiClusters, formatLocale, nextTriangle } from './localization.js';

// ---- Start -----------------------------------------------------------------

export function initRankingsApp(config = {}) {
  if (typeof document === 'undefined') return;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => init(config));
  else init(config);
}

export async function init(config = {}) {
  app.config = { ...DEFAULT_CONFIG, ...config };
  app.faculty = new Map();
  app.bootstrap = null;
  app.countries = null;
  app.paperYears = null;
  app.fullInstitutions = false;
  app.fullManifest = false;
  app.refresh = update;
  void loadFacultyContext(app.config);
  bindStaticEvents();
  let registry;
  try {
    const boot = await loadBootstrap();
    if (boot) {
      registry = boot.registry;
      app.bootstrap = boot;
      app.institutions = boot.institutions;
      app.countries = boot.countries;
      app.paperYears = boot.paperYears;
      app.paperArtifacts = {};
      applyMetadata(boot.latestComplete, boot.generatedAt);
    } else {
      const { dataPath } = app.config;
      const [reg, inst, manifest] = await Promise.all([
        fetchJson(`${dataPath}areas.json`),
        fetchJson(`${dataPath}institutions.json`),
        loadManifest(),
      ]);
      if (!reg || typeof reg.areas !== 'object') throw new Error(`${dataPath}areas.json: missing "areas"`);
      registry = reg;
      app.institutions = inst || {};
      app.fullInstitutions = true;
      app.fullManifest = Boolean(manifest);
      applyManifest(manifest);
    }
  } catch {
    showFatal(tr('Could not load site data.'));
    $('area-groups').innerHTML = '';
    return;
  }

  app.areas = listAreas(registry).map((area) => ({
    ...area,
    name: uiAreas[area.id] || area.name,
    cluster: uiClusters[area.cluster] || area.cluster,
  }));
  app.areas.forEach((a) => app.areaById.set(a.id, a));
  app.defaults = {
    from: app.latestComplete - 9,
    to: app.latestComplete,
    region: 'US',
    type: app.config.hasSectorFilter ? 'all' : undefined,
    areas: defaultAreaIds(app.areas),
    disabledVenues: [],
  };
  app.sel = readHash();
  app.query = ($('search')?.value || '').trim().toLowerCase();
  // If prerendered table exists, drop it for any non-default selection.
  if (app.config.hasPrerenderedTable && encodeState(app.sel, app.defaults)) {
    $('ranking-body').innerHTML = '';
    app.expanded.clear();
  }
  await ensureHashInstitutions();
  const earlyOpens = new Set(app.expanded);
  readComparisonHash();
  readOpenHash();
  for (const id of earlyOpens) {
    if (Object.hasOwn(app.institutions, id)) app.expanded.add(id);
  }
  if (app.compare.mode === 'compare' && !app.fullInstitutions) {
    void ensureFullInstitutions().catch(() => {});
  }

  renderRegionOptions();
  offerLocalRegion();
  renderAreaGroups();
  syncControls();
  for (const id of ['region', 'year-from', 'year-to', 'inst-type']) if ($(id)) $(id).disabled = false;
  update();
}

function applyMetadata(latestYear, stamp) {
  const y = Number(latestYear);
  if (Number.isInteger(y) && y > 1900 && y <= CURRENT_YEAR) app.latestComplete = y;
  const validStamp = typeof stamp === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/.test(stamp) ? stamp : null;
  // A packaged page is already dated with its deployment.
  const label = $('data-stamp');
  const displayedDate = label?.dataset.localizedDate || validStamp;
  if (label && displayedDate && !label.hasAttribute('data-deployed')) {
    const date = new Date(displayedDate).toLocaleString(formatLocale, {
      month: 'long', day: 'numeric', year: 'numeric', hour: 'numeric', minute: 'numeric',
      timeZoneName: 'short', timeZone: 'America/Los_Angeles', calendar: 'gregory',
    });
    label.textContent = tr('Updated {date}', { date });
  }
}

function applyManifest(m) {
  app.paperArtifacts = m?.validation?.paper_files > 0 ? m.artifacts || {} : {};
  if (!m || typeof m !== 'object') return;
  const stamp = [m.generated_at, m.generated, m.built_at].find(
    (v) => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/.test(v),
  );
  applyMetadata(m.latest_complete_year, stamp);
}

async function ensureHashInstitutions() {
  if (app.fullInstitutions) return;
  const params = hashParams();
  const ids = [...rawHashInstitutions(params, 'open'), ...rawHashInstitutions(params, 'compare')];
  if (ids.some((id) => !Object.hasOwn(app.institutions, id))) {
    try { await ensureFullInstitutions(); } catch { /* Handled when full area data loads. */ }
  }
}

export async function loadFacultyContext(config = app.config) {
  if (!config.facultyDataPath) return;
  try {
    const payload = await fetchJson(config.facultyDataPath);
    if (app.config !== config) return;
    app.faculty = facultyIndex(payload, config.fieldId);
    if (app.result && typeof document !== 'undefined') renderTable();
  } catch { /* Faculty context is optional; ranking availability is independent. */ }
}

function readOpenHash() {
  const ids = hashInstitutions(hashParams(), 'open');
  app.expanded = new Set(ids);
  app.revealOpen = ids.length > 0;
  app.linkedPaperArea = app.revealOpen ? hashParams().get('papers') : null;
}

// A shared link may open a school beyond the first page; show enough rows.
function revealOpenRows() {
  if (!app.revealOpen || !app.result) return;
  if (splitLowCredit(app.result.rows).low.some((r) => app.expanded.has(r.id))) app.showLowCredit = true;
  const rows = filteredRows();
  const last = Math.max(-1, ...rows.map((r, i) => (app.expanded.has(r.id) ? i : -1)));
  if (last >= 0) app.shown = Math.max(PAGE_SIZE, Math.ceil((last + 1) / PAGE_SIZE) * PAGE_SIZE);
}

// ---- Filter changes --------------------------------------------------------

const venueArea = (item) => item.split(':')[0];
const toggleIn = (set, value) => { if (!set.delete(value)) set.add(value); };

function setYears(from, to) {
  app.sel.from = from;
  app.sel.to = to;
  syncControls();
  update();
}

function setAreas(ids) {
  // An area that was off starts with all its venues on, and an area that is
  // now off must not leave venue exclusions behind in the URL.
  app.sel.disabledVenues = app.sel.disabledVenues.filter((item) =>
    ids.includes(venueArea(item)) && app.sel.areas.includes(venueArea(item)));
  app.sel.areas = app.areas.map((a) => a.id).filter((id) => ids.includes(id));
  syncControls();
  update();
}

function toggleVenue(areaId, venueKey, isChecked) {
  const disabled = new Set(app.sel.disabledVenues);
  if (isChecked) disabled.delete(`${areaId}:${venueKey}`);
  else disabled.add(`${areaId}:${venueKey}`);
  app.sel.disabledVenues = [...disabled];

  const anyOn = app.areaById.get(areaId).venues.some((v) => !disabled.has(`${areaId}:${v.key}`));
  app.sel.areas = app.areas.map((a) => a.id).filter((id) => (id === areaId ? anyOn : app.sel.areas.includes(id)));
  syncControls();
  update();
}

function bindStaticEvents() {
  if (typeof window !== 'undefined') {
    window.__eceAppBound = true;
    if (Array.isArray(window.__ecePendingOpens) && window.__ecePendingOpens.length) {
      for (const id of window.__ecePendingOpens) toggleIn(app.expanded, id);
      window.__ecePendingOpens.length = 0;
    }
  }
  bindComparisonEvents();
  bindHeaderTooltips(app.config.methodologyHref);
  $('ranking-table').addEventListener('click', (e) => {
    if (e.target.closest('button[data-sort="trend"]')) cycleTrendSort();
    if (e.target.closest('button[data-sort="faculty"]')) cycleFacultySort();
  });
  $('filters').addEventListener('submit', (e) => {
    e.preventDefault();
    // Dismiss a phone's search keyboard so the matching institutions are visible.
    $('search').blur();
  });
  $('region').addEventListener('change', (e) => {
    app.sel.region = e.target.value;
    update();
  });
  $('inst-type')?.addEventListener('change', (e) => {
    app.sel.type = e.target.value;
    update();
  });
  $('year-from').addEventListener('change', (e) => {
    const from = Number(e.target.value);
    setYears(from, Math.max(from, app.sel.to));
  });
  $('year-to').addEventListener('change', (e) => {
    const to = Number(e.target.value);
    setYears(Math.min(app.sel.from, to), to);
  });

  $('area-groups').addEventListener('change', (e) => {
    if (e.target.type !== 'checkbox') return;
    if (e.target.dataset.venue) {
      toggleVenue(e.target.dataset.area, e.target.dataset.venue, e.target.checked);
      return;
    }
    const on = new Set(app.sel.areas);
    if (e.target.checked) on.add(e.target.value); else on.delete(e.target.value);
    setAreas([...on]);
  });

  $('area-groups').addEventListener('click', (e) => {
    const toggle = e.target.closest('button[data-area-toggle]');
    if (toggle) {
      const areaId = toggle.dataset.areaToggle;
      toggleIn(app.openVenues, areaId);
      renderAreaGroups();
      syncControls();
      // Rendering replaces the disclosure button; retain keyboard/touch focus.
      $(`area-${areaId}`).closest('.area-header').querySelector('button').focus({ preventScroll: true });
      return;
    }

    const b = e.target.closest('button[data-group]');
    if (!b) return;
    const group = [...$('area-groups').querySelectorAll(`input[data-group="${b.dataset.group}"]`)].map((box) => box.value);
    app.sel.disabledVenues = app.sel.disabledVenues.filter((item) => !group.includes(venueArea(item)));
    const others = app.sel.areas.filter((id) => !group.includes(id));
    setAreas(b.dataset.on === '1' ? [...others, ...group] : others);
  });

  document.querySelector('.area-actions').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-select]');
    if (!b || !app.areas.length) return;
    const mode = b.dataset.select;
    app.sel.disabledVenues = [];
    setAreas(mode === 'all' ? app.areas.map((a) => a.id) : mode === 'none' ? [] : app.defaults.areas);
  });

  $('search').addEventListener('input', (e) => {
    app.query = e.target.value.trim();
    app.shown = PAGE_SIZE;
    renderTable();
  });
  $('show-more').addEventListener('click', () => { app.shown += PAGE_SIZE; renderTable(); });
  $('show-all').addEventListener('click', () => { app.shown = Infinity; renderTable(); });
  $('toggle-low-credit').addEventListener('click', () => {
    app.showLowCredit = !app.showLowCredit;
    renderTable();
  });
  $('export').addEventListener('click', exportCsv);
  $('areas-done').addEventListener('click', () => {
    $('areas-panel').open = false;
    const summary = $('areas-panel').querySelector('summary');
    summary.focus({ preventScroll: true });
    summary.scrollIntoView({ block: 'start' });
  });

  $('ranking-body').addEventListener('click', (e) => {
    const paperButton = e.target.closest('button[data-paper-area]');
    if (paperButton) {
      showPaperDetails(paperButton);
      return;
    }
    const compare = e.target.closest('button[data-compare-id]');
    if (compare) {
      const id = compare.dataset.compareId;
      toggleComparisonSchool(id);
      const again = $('ranking-body').querySelector(`button[data-compare-id="${CSS.escape(id)}"]`);
      if (again) again.focus();
      return;
    }
    const b = e.target.closest('button.inst');
    if (!b) return;
    const id = b.dataset.id;
    toggleIn(app.expanded, id);
    if (!app.result) {
      const open = app.expanded.has(id);
      b.setAttribute('aria-expanded', String(open));
      const tri = b.querySelector('.tri');
      if (tri) tri.textContent = open ? '▾' : nextTriangle;
      b.closest('tr')?.classList.toggle('open', open);
      if (app.sel) writeHash(app.sel);
      return;
    }
    renderTable();
    writeHash(app.sel);
    const again = $('ranking-body').querySelector(`button.inst[data-id="${CSS.escape(id)}"]`);
    if (again) again.focus();
  });

  window.addEventListener('hashchange', async () => {
    if (!app.defaults || location.hash === app.lastHash) return;
    app.sel = readHash();
    await ensureHashInstitutions();
    readComparisonHash();
    readOpenHash();
    syncControls();
    update();
  });

  // Area list is open beside the table on wide screens, collapsed on narrow ones.
  const wide = window.matchMedia('(min-width: 900px)');
  const applyWidth = () => { $('areas-panel').open = wide.matches; };
  applyWidth();
  wide.addEventListener('change', applyWidth);

  // Match styles.css: hidden phone columns must not leave phantom table columns
  // when an expanded detail row spans the table, including after rotation.
  const compact = window.matchMedia('(max-width: 600px)');
  compact.addEventListener('change', () => {
    document.querySelectorAll('tr.detail > td').forEach((cell) => {
      cell.colSpan = tableColumns(compact.matches);
    });
  });
}

// ---- Update cycle ----------------------------------------------------------

function canUseBootstrap(sel) {
  const b = app.bootstrap;
  if (!b) return false;
  if (sel.region !== b.region) return false;
  if (sel.from < b.from || sel.to > b.to) return false;
  if (sel.disabledVenues.length > 0) return false;
  if (sel.areas.length !== b.defaultAreas.length || !sel.areas.every((id) => b.areaSet.has(id))) return false;
  if (app.compare.ids.some((id) => !b.instSet.has(id))) return false;
  return true;
}

function bootstrapExtent(areas) {
  let min = Infinity;
  let max = -Infinity;
  for (const id of areas) {
    const ext = app.bootstrap?.areaExtents.get(id);
    if (!ext) continue;
    if (ext[0] < min) min = ext[0];
    if (ext[1] > max) max = ext[1];
  }
  return Number.isFinite(min) ? { min, max } : null;
}

function finishUpdate(sel, activeData, ext, fromBootstrap) {
  if (ext && (!app.extent || ext.min !== app.extent.min || ext.max !== app.extent.max)) {
    app.extent = ext;
    renderYearOptions();
  }

  const rows = computeRankings(sel, activeData, app.institutions);
  app.result = { sel, rows, data: activeData, windows: trendWindows(sel, app.latestComplete), fromBootstrap };
  app.shown = PAGE_SIZE;
  if (!app.result.windows && isTrendSort()) app.sort = 'score';
  renderYearStrip(sel, activeData);
  revealOpenRows();
  renderTable();
  updateComparison();
  writeHash(sel);
  if (app.revealOpen) {
    app.revealOpen = false;
    const first = document.querySelector?.('tr.detail');
    first?.previousElementSibling?.scrollIntoView({ block: 'center' });
    const area = app.linkedPaperArea;
    app.linkedPaperArea = null;
    if (area) {
      const button = first?.querySelector(`button[data-paper-area="${CSS.escape(area)}"]`);
      if (button) showPaperDetails(button);
      writeHash(sel);
    }
  }
}

async function update() {
  document.querySelector('.paper-dialog[open]')?.close();
  stopComparisonPlayback();
  // Snapshot the selection: controls may change while files load.
  const sel = {
    ...app.sel,
    areas: [...app.sel.areas],
    disabledVenues: [...app.sel.disabledVenues],
  };
  const run = ++app.runId;
  writeHash(sel);
  hideError();

  if (sel.areas.length === 0) {
    clearResult();
    setBusy(false);
    setStatus(tr('Select a research area.'));
    return;
  }

  if (canUseBootstrap(sel)) {
    try {
      const activeData = new Map(sel.areas.map((id) => [id, app.bootstrap.getAreaRows(id)]));
      setBusy(false);
      finishUpdate(sel, activeData, bootstrapExtent(sel.areas), true);
      return;
    } catch (err) {
      console.error(err);
      if (run !== app.runId) return;
      clearResult();
      showFatal(tr('Could not show the rankings.'));
      return;
    }
  }

  setStatus(tr('Loading…'));
  setBusy(true);

  try {
    const instPromise = app.fullInstitutions ? Promise.resolve(app.institutions) : ensureFullInstitutions();
    const [instSettled, ...settled] = await Promise.allSettled([
      instPromise,
      ...sel.areas.map((id) => loadAreaData(id, sel)),
    ]);
    // A newer selection owns the busy state from here on.
    if (run !== app.runId) return;
    setBusy(false);

    if (instSettled.status === 'rejected') {
      clearResult();
      showFatal(tr('Could not load site data.'));
      return;
    }

    const failed = sel.areas.filter((id, i) => settled[i].status === 'rejected');
    if (failed.length) {
      clearResult();
      showAreaError(failed);
      return;
    }

    const activeData = new Map(sel.areas.map((id, i) => [id, settled[i].value]));
    finishUpdate(sel, activeData, yearExtent(activeData), false);
  } catch (err) {
    console.error(err);
    if (run !== app.runId) return;
    clearResult();
    showFatal(tr('Could not show the rankings.'));
  }
}

function clearResult() {
  app.result = null;
  clearTable();
  $('year-strip').hidden = true;
  updateComparison();
}

// Bars are the adjusted count per year for the selected areas and region.
function renderYearStrip(sel, data) {
  const root = $('year-strip');
  app.yearStrip ??= createYearStrip(root, { label: tr('Publication years'), onPreview: showYears, onChange: setYears });
  const totals = new Map();
  if (app.result?.fromBootstrap && app.bootstrap) {
    for (const area of sel.areas) {
      for (const [y, val] of app.bootstrap.yearTotals.get(area) || []) {
        totals.set(y, (totals.get(y) || 0) + val);
      }
    }
  } else {
    const inRegion = new Map();
    for (const rows of data.values()) {
      for (const r of rows) {
        let ok = inRegion.get(r.i);
        if (ok === undefined) {
          ok = regionMatches(sel.region, app.institutions[r.i]?.country || '');
          inRegion.set(r.i, ok);
        }
        if (ok) totals.set(r.y, (totals.get(r.y) || 0) + r.a);
      }
    }
  }
  const first = denseStart(totals, sel.from);
  const last = Math.max(sel.to, app.extent ? app.extent.max : sel.to);
  const years = [];
  for (let y = first; y <= last; y++) {
    const total = totals.get(y) || 0;
    years.push({
      year: y, values: [total], partial: isPartialYear(y),
      text: tr('{year} · adjusted count {count}', { year: y, count: fmtInt.format(total) }) + (isPartialYear(y) ? ' · ' + tr('partial year') : ''),
    });
  }
  root.hidden = false;
  app.yearStrip.setData(years);
  app.yearStrip.setRange(sel.from, sel.to);
  // New years end a drag, whose preview may still be in the menus.
  if (!root.classList.contains('dragging')) showYears(app.sel.from, app.sel.to);
}

function setBusy(on) {
  app.loading = on;
  $('ranking-table').setAttribute('aria-busy', on ? 'true' : 'false');
  $('ranking-table').classList.toggle('stale', on);
  $('export').disabled = on || !app.result;
  $('comparison-view').setAttribute('aria-busy', on ? 'true' : 'false');
}

function hideError() { $('error').hidden = true; $('error').innerHTML = ''; }

function showAreaError(failed) {
  const names = failed.map((id) => esc(app.areaById.get(id)?.name || id));
  setStatus('');
  $('error').innerHTML =
    `<p><strong>${failed.length === 1 ? th('Could not load data for one selected area:') : th('Could not load data for {count} selected areas:', { count: failed.length })}</strong></p>` +
    `<ul>${names.map((n) => `<li>${n}</li>`).join('')}</ul>` +
    `<p><button type="button" id="retry">${th('Try again')}</button></p>`;
  $('error').hidden = false;
  $('retry').addEventListener('click', () => update());
}

function showFatal(message) {
  setStatus('');
  $('error').innerHTML = `<p><strong>${esc(message)}</strong></p><p><button type="button" onclick="location.reload()">${th('Reload')}</button></p>`;
  $('error').hidden = false;
}

// ---- Export ----------------------------------------------------------------

function exportCsv() {
  if (!app.result || !app.result.rows.length) return;
  const csv = rankingsToCsv(app.result.rows, app.result.sel.areas);
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  const { region, type, from, to } = app.result.sel;
  const typePart = type && type !== 'all' ? `-${type}` : '';
  a.download = `${app.config.exportPrefix}-${region}${typePart}-${from}-${to}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
