import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { coverageSummary } from '../../pipeline/prerender_site.mjs';
import { cellState, renderCoverage, shortName } from '../../site/core/coverage.js';

const registry = { areas: { eda: { name: 'EDA', default_on: true, venues: [
  { key: 'conf', kind: 'conference', display: 'Example Conference (EXC)',
    years: { 2006: { source: 'crossref' }, 2007: { source: 'none', note: 'Not held' }, 2008: { source: 'none' } } },
  { key: 'jrnl', kind: 'journal', display: 'Example Journal', status: 'candidate' },
  { key: 'section', kind: 'journal', display: 'Example Section',
    years: { 2005: { source: 'none', note: 'Launched in 2006' }, 2006: { source: 'none', counted_in: 'jrnl' } } },
] } } };
const rows = { conf: [{ y: 2004, a: 1 }, { y: 2005, a: 2 }, { y: 2006, a: 0 }, { y: 2008, a: 1 }, { y: 2011, a: 1 }], jrnl: [], section: [{ y: 2007, a: 1 }] };

test('coverage comes from published credit, not from the venue list', () => {
  const summary = coverageSummary(registry, (area, venue) => rows[venue], 2010);
  const [conf] = summary.areas[0].venues;
  // 2006 is listed in the registry but has no credit; 2004 and 2011 are out of range.
  assert.deepEqual(conf.years, [2005, 2008]);
  assert.deepEqual(conf.none, { 2007: 'Not held' });
  assert.equal(cellState(conf, 2005).cls, 'cov-ok');
  assert.equal(cellState(conf, 2006).cls, 'cov-absent');
  assert.equal(cellState(conf, 2007).label, '2007: Not held');
  const html = renderCoverage(summary);
  assert.match(html, />EXC<\/th>/);
  assert.match(html, />Journals<\/th>.*>Example Journal <span class="muted">Provisional<\/span><\/th>/);
  assert.equal(summary.areas[0].venues[1].status, 'candidate');
  assert.equal(summary.areas[0].venues[0].status, undefined);
  assert.equal(html.match(/class="cov-key /g).length, 3 * (2010 - 2005 + 1));
});

test('a year counted under another journal names that journal', () => {
  const section = coverageSummary(registry, (area, venue) => rows[venue], 2010).areas[0].venues[2];
  assert.equal(cellState(section, 2005).label, '2005: The journal had not started.');
  assert.deepEqual(cellState(section, 2006), { cls: 'cov-none', label: '2006: Papers are counted under Example Journal.' });
  const unknown = structuredClone(registry);
  unknown.areas.eda.venues[2].years[2006].counted_in = 'missing';
  assert.throws(() => coverageSummary(unknown, (area, venue) => rows[venue], 2010), /counted_in names no venue: missing/);
});

test('short names use the trailing acronym', () => {
  assert.equal(shortName('Design Automation Conference (DAC)'), 'DAC');
  assert.equal(shortName('Symposium on VLSI Technology'), 'Symposium on VLSI Technology');
});

test('each published summary lists every registered venue', () => {
  const count = (list) => list.reduce((n, a) => n + a.venues.length, 0);
  for (const field of ['', 'biology/', 'earth-space/']) {
    const json = (rel) => JSON.parse(readFileSync(new URL(`../../site/${field}${rel}`, import.meta.url)));
    assert.equal(count(json('coverage-data.json').areas), count(Object.values(json('data/areas.json').areas)), field);
  }
});
