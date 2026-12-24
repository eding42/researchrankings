// Loading of the published JSON files.

import { app } from './state.js';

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
