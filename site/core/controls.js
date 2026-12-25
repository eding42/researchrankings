// The filter form: region, years, research areas and their venues.

import { REGIONS, shortVenueName } from './rank.js';
import { localRegion, preference, showOffer, th, tr, uiLocale, uiRegions, nextTriangle } from './localization.js';
import { $, app, countryName, CURRENT_YEAR, esc, isPartialYear } from './state.js';

export function renderRegionOptions() {
  const counts = new Map();
  for (const meta of Object.values(app.institutions)) {
    if (meta.country) counts.set(meta.country, (counts.get(meta.country) || 0) + 1);
  }
  const countries = [...counts.keys()]
    .map((cc) => ({ cc, name: countryName(cc) }))
    .sort((a, b) => a.name.localeCompare(b.name, uiLocale));
  const sel = $('region');
  sel.innerHTML =
    `<option value="US">${th('United States')}</option>` +
    `<option value="world">${th('World')}</option>` +
    `<optgroup label="${th('Regions')}">${REGIONS.filter((r) => r.id !== 'world')
      .map((r) => `<option value="${r.id}">${esc(uiRegions[r.id] || r.label)}</option>`).join('')}</optgroup>` +
    `<optgroup label="${th('Countries')}">${countries
      .map((c) => `<option value="${c.cc}">${esc(c.name)}</option>`).join('')}</optgroup>`;
}

// A translated edition can offer its own country once; the region menu covers everything else.
export function offerLocalRegion() {
  const select = $('region');
  const choiceKey = `ecerankings.geography.${uiLocale}`;
  if (!localRegion || location.hash || preference(choiceKey) ||
      ![...select.options].some(option => option.value === localRegion)) return;
  const accept = document.createElement('button');
  accept.type = 'button';
  accept.className = 'link';
  accept.textContent = tr('View rankings for {region}', { region: countryName(localRegion) });
  const offer = showOffer(accept, select);
  accept.addEventListener('click', () => {
    select.value = localRegion;
    select.dispatchEvent(new Event('change'));
    select.focus();
  });
  const close = () => {
    preference(choiceKey, 'dismissed');
    offer.remove();
  };
  offer.addEventListener('dismiss', close);
  select.addEventListener('change', close, { once: true });
}

export function renderYearOptions() {
  const ext = app.extent || { min: app.defaults.from, max: Math.max(app.defaults.to, CURRENT_YEAR) };
  const lo = Math.min(ext.min, app.sel.from);
  const hi = Math.max(ext.max, app.sel.to);
  const key = `${lo}-${hi}-${app.latestComplete}`;
  if (renderYearOptions.key === key) return;
  renderYearOptions.key = key;
  let html = '';
  for (let y = hi; y >= lo; y--) {
    html += `<option value="${y}">${y}${isPartialYear(y) ? ' ' + th('(partial)') : ''}</option>`;
  }
  $('year-from').innerHTML = html;
  $('year-to').innerHTML = html;
  showYears(app.sel.from, app.sel.to);
}

export function showYears(from, to) {
  $('year-from').value = String(from);
  $('year-to').value = String(to);
}

export function renderAreaGroups() {
  const clusters = new Map();
  for (const a of app.areas) {
    if (!clusters.has(a.cluster)) clusters.set(a.cluster, []);
    clusters.get(a.cluster).push(a);
  }
  let html = '';
  let gi = 0;
  for (const [cluster, areas] of clusters) {
    gi++;
    html += `<fieldset class="area-group"><legend>${esc(cluster)}` +
      ` <span class="group-actions"><button type="button" class="link" data-group="${gi}" data-on="1" aria-label="${th('Select all {cluster} areas', { cluster })}">${th('all')}</button>` +
      ` · <button type="button" class="link" data-group="${gi}" data-on="0" aria-label="${th('Clear all {cluster} areas', { cluster })}">${th('none')}</button></span></legend>`;
    for (const a of areas) {
      const venues = a.venues || [];
      const isOpen = app.openVenues.has(a.id);
      const vListId = `venues-${esc(a.id)}`;

      html += `<div class="area-row${a.defaultOn ? '' : ' off-default'}"><div class="area-header">` +
        `<input type="checkbox" id="area-${esc(a.id)}" value="${esc(a.id)}" data-group="${gi}">` +
        `<label for="area-${esc(a.id)}">${esc(a.name)}</label>` +
        (venues.length ? `<button type="button" class="area-venues-toggle" data-area-toggle="${esc(a.id)}" ` +
          `aria-expanded="${isOpen}" aria-controls="${vListId}" ` +
          `aria-label="${th('{area} venues', { area: a.name })}">${isOpen ? '▾' : nextTriangle}</button>` : '') +
        `</div>`;
      // syncControls() sets which boxes are checked.
      if (venues.length && isOpen) {
        html += `<ul class="area-venues-list" id="${vListId}">${venues.map((v) => {
          const full = v.display || v.key || '';
          const id = `venue-${esc(a.id)}-${esc(v.key)}`;
          return `<li class="venue-row"><input type="checkbox" id="${id}" data-area="${esc(a.id)}" data-venue="${esc(v.key)}">` +
            `<label for="${id}" title="${esc(full)}">${esc(shortVenueName(full))}</label></li>`;
        }).join('')}</ul>`;
      }
      html += `</div>`;
    }
    html += `</fieldset>`;
  }
  $('area-groups').innerHTML = html;
}

// Set every control from app.sel.
export function syncControls() {
  const s = app.sel;
  const region = $('region');
  region.value = s.region;
  if (region.value !== s.region) {
    // A region from a shared link that no institution has still needs an option.
    region.insertAdjacentHTML('beforeend', `<option value="${esc(s.region)}">${esc(countryName(s.region))}</option>`);
    region.value = s.region;
  }
  if ($('inst-type')) $('inst-type').value = s.type || 'all';
  renderYearOptions();
  showYears(s.from, s.to);

  for (const a of app.areas) {
    const areaOn = s.areas.includes(a.id);
    const venuesOn = a.venues.filter((v) => !s.disabledVenues.includes(`${a.id}:${v.key}`));
    for (const v of a.venues) {
      const box = $(`venue-${a.id}-${v.key}`);
      if (box) box.checked = areaOn && venuesOn.includes(v);
    }
    const box = $(`area-${a.id}`);
    box.checked = areaOn;
    box.indeterminate = areaOn && venuesOn.length > 0 && venuesOn.length < a.venues.length;
  }
  $('area-count').textContent = tr('{selected} of {total}', { selected: s.areas.length, total: app.areas.length });
}
