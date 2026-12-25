// Shared page state, formatters and the URL hash.

import { encodeState, decodeState } from './rank.js';
import { syncLanguageMenu, formatLocale } from './localization.js';

export const PAGE_SIZE = 100;
export const COMPARE_MAX = 4;
export const CURRENT_YEAR = new Date().getFullYear();

export const DEFAULT_CONFIG = {
  fieldId: 'ece',
  exportPrefix: 'ecerankings',
  methodologyHref: 'methodology.html',
  hasSectorFilter: true,
  hasPrerenderedTable: false,
  dataPath: 'data/',
  bootstrapPath: null,
  facultyDataPath: null,
};

export const app = {
  config: { ...DEFAULT_CONFIG },
  areas: [],          // [{id, name, cluster, defaultOn, venues}] in registry order
  areaById: new Map(),
  institutions: {},
  countries: null,    // distinct country codes for region menu before full institutions load
  paperYears: null,   // {area: [years]} from bootstrap before manifest loads
  bootstrap: null,    // hydrated default-view bundle
  fullInstitutions: false,
  fullManifest: false,
  refresh: null,      // callback to trigger an update cycle
  faculty: new Map(), // latest accepted current counts, independent of publication filters
  files: new Map(),   // data file path -> promise of its rows
  defaults: null,     // {from, to, region, areas, disabledVenues}
  sel: null,          // live selection {from, to, region, areas, disabledVenues}
  latestComplete: CURRENT_YEAR - 1,
  extent: null,       // {min, max} over loaded area files
  runId: 0,
  loading: false,     // result, if any, belongs to an earlier selection
  result: null,       // {sel, rows} for the last completed run
  shown: PAGE_SIZE,
  query: '',
  showLowCredit: false,
  sort: 'score',        // score, improved, declined, faculty-desc, faculty-asc
  expanded: new Set(),
  openVenues: new Set(), // set of area ids with open venue dropdown
  lastHash: null,
  paperArtifacts: {},
  linkedPaperArea: null,
  revealOpen: false,  // scroll to linked expanded rows once their data loads
  compare: { ids: [], mode: 'rankings', year: null, area: null, showAll: false, playing: false, playTimer: null },
  yearStrip: null,    // main page strip, created on first use
  compareStrip: null, // {el, strip} for the strip inside the comparison panel
};

export const $ = (id) => document.getElementById?.(id) ?? null;
export const fmt1 = new Intl.NumberFormat(formatLocale, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
export const fmt2 = new Intl.NumberFormat(formatLocale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const fmtInt = new Intl.NumberFormat(formatLocale, { maximumFractionDigits: 0 });
let countryNames = null;
try { countryNames = new Intl.DisplayNames([formatLocale], { type: 'region' }); } catch { /* old browser */ }
export const countryName = (cc) => {
  if (!cc) return '';
  try { return (countryNames && countryNames.of(cc)) || cc; } catch { return cc; }
};

export function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}

export const isPartialYear = (y) => y > app.latestComplete;

const shortId = (id) => id.replace('https://openalex.org/', '');
const fullId = (id) => (id.startsWith('https://openalex.org/') ? id : `https://openalex.org/${id}`);

export function readHash() {
  return decodeState(location.hash, app.defaults, app.areas.map((a) => a.id));
}

export const hashParams = () => new URLSearchParams(location.hash.replace(/^#/, ''));

// Raw institution IDs listed in one hash parameter, before validation against app.institutions.
export function rawHashInstitutions(params, key) {
  const ids = (params.get(key) || '').split(',').filter(Boolean).map(fullId);
  return [...new Set(ids)];
}

// Known institutions listed in one hash parameter.
export function hashInstitutions(params, key) {
  return rawHashInstitutions(params, key).filter((id) => Object.hasOwn(app.institutions, id));
}

export function writeHash(sel) {
  const params = new URLSearchParams(encodeState(sel, app.defaults).replace(/^#/, ''));
  if (app.expanded.size) params.set('open', [...app.expanded].map(shortId).join(','));
  if (app.linkedPaperArea) params.set('papers', app.linkedPaperArea);
  if (app.compare.ids.length) params.set('compare', app.compare.ids.map(shortId).join(','));
  if (app.compare.mode === 'compare') params.set('view', 'compare');
  if (app.compare.ids.length >= 2 && app.compare.area) params.set('compare-area', app.compare.area);
  if (app.compare.ids.length >= 2 && app.compare.year !== null) params.set('compare-year', String(app.compare.year));
  const hash = params.size ? `#${params.toString().replace(/%2C/g, ',')}` : '';
  app.lastHash = hash;
  if (hash !== location.hash || location.href.endsWith('#')) {
    history.replaceState(null, '', location.pathname + location.search + hash);
  }
  syncLanguageMenu();
}
