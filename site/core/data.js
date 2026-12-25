// Loading of the published JSON files.

import { app } from './state.js';

const OPENALEX_PREFIX = 'https://openalex.org/';

export async function fetchJson(url) {
  let res;
  try {
    res = await fetch(url);
  } catch {
    throw new Error(`${url}: network error`);
  }
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  try {
    return await res.json();
  } catch {
    throw new Error(`${url}: not valid JSON`);
  }
}

export function hydrateBootstrap(raw) {
  if (!raw || raw.v !== 1 || typeof raw.areas !== 'object' || !Array.isArray(raw.inst) || typeof raw.data !== 'object') {
    return null;
  }
  const registry = {
    areas: Object.fromEntries(Object.entries(raw.areas).map(([id, a]) => [id, {
      name: a.n,
      cluster: a.c || 'Other',
      default_on: a.d === 1,
      venues: (a.v || []).map(([key, display]) => ({ key, display })),
    }])),
  };
  const institutions = {};
  const instIds = new Array(raw.inst.length);
  for (let i = 0; i < raw.inst.length; i++) {
    const [sid, name, type] = raw.inst[i];
    const id = sid.startsWith('http') ? sid : `${OPENALEX_PREFIX}${sid}`;
    instIds[i] = id;
    institutions[id] = { name, country: raw.region, type: type === undefined ? 'education' : type };
  }
  const areaExtents = new Map(Object.entries(raw.areas).map(([id, a]) => [id, a.e || null]));
  const yearTotals = new Map(Object.entries(raw.ys || {}));
  const defaultAreas = Object.keys(raw.data);
  const decoded = new Map();
  const from = raw.from;

  return {
    raw,
    registry,
    institutions,
    instSet: new Set(instIds),
    countries: Array.isArray(raw.countries) ? raw.countries : null,
    paperYears: raw.paperYears || {},
    latestComplete: raw.lcy,
    generatedAt: raw.gen,
    region: raw.region,
    from,
    to: raw.to,
    defaultAreas,
    areaSet: new Set(defaultAreas),
    areaExtents,
    yearTotals,
    getAreaRows(areaId) {
      let rows = decoded.get(areaId);
      if (!rows) {
        const cols = raw.data[areaId];
        if (!cols) return null;
        const [ci, cy, cp, ca] = cols;
        rows = new Array(ci.length);
        let idx = 0;
        for (let k = 0; k < ci.length; k++) {
          idx += ci[k];
          rows[k] = { i: instIds[idx], y: from + cy[k], p: cp[k], a: ca[k] };
        }
        decoded.set(areaId, rows);
      }
      return rows;
    },
  };
}

export async function loadBootstrap() {
  if (!app.config.bootstrapPath) return null;
  try {
    return hydrateBootstrap(await fetchJson(app.config.bootstrapPath));
  } catch {
    return null;
  }
}

let fullInstPromise = null;
let fullInstUrl = null;
export async function ensureFullInstitutions() {
  const url = `${app.config.dataPath}institutions.json`;
  if (app.fullInstitutions && fullInstUrl === url) return app.institutions;
  if (!fullInstPromise || fullInstUrl !== url) {
    fullInstUrl = url;
    fullInstPromise = fetchJson(url).then((inst) => {
      app.institutions = inst || {};
      app.fullInstitutions = true;
      return app.institutions;
    });
    fullInstPromise.catch(() => {
      if (fullInstUrl === url) fullInstPromise = null;
    });
  }
  return fullInstPromise;
}

let fullManifestPromise = null;
let fullManifestUrl = null;
export async function ensureManifest() {
  const url = `${app.config.dataPath}manifest.json`;
  if (app.fullManifest && fullManifestUrl === url) return app.paperArtifacts;
  if (!fullManifestPromise || fullManifestUrl !== url) {
    fullManifestUrl = url;
    fullManifestPromise = loadManifest().then((m) => {
      if (m) {
        app.paperArtifacts = m.validation?.paper_files > 0 ? m.artifacts || {} : {};
        app.fullManifest = true;
      } else if (fullManifestUrl === url) {
        fullManifestPromise = null;
      }
      return app.paperArtifacts;
    });
  }
  return fullManifestPromise;
}

// Each file is fetched once; a failed load is retried on the next run.
function loadRows(path) {
  let rows = app.files.get(path);
  if (!rows) {
    const url = app.config.dataPath + path;
    rows = fetchJson(url).then((data) => {
      if (!Array.isArray(data)) throw new Error(`${url}: expected an array`);
      return data;
    });
    app.files.set(path, rows);
    rows.catch(() => app.files.delete(path));
  }
  return rows;
}

function loadArea(id) {
  return loadRows(`${encodeURIComponent(id)}.json`);
}

function loadVenue(areaId, venueKey) {
  return loadRows(`${encodeURIComponent(areaId)}/${encodeURIComponent(venueKey)}.json`);
}

// The combined area file, or one file per venue when some are switched off.
export async function loadAreaData(areaId, sel) {
  const venues = app.areaById.get(areaId)?.venues || [];
  const active = venues.filter((v) => !sel.disabledVenues.includes(`${areaId}:${v.key}`));
  if (active.length === venues.length) return loadArea(areaId);
  return (await Promise.all(active.map((v) => loadVenue(areaId, v.key)))).flat();
}

// Optional build manifest. Absent is normal; only well-formed fields are used.
export async function loadManifest() {
  try {
    const res = await fetch(`${app.config.dataPath}manifest.json`, { cache: 'no-cache' });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}
