// Verify compact bootstrap bundles match full published datasets across all fields,
// and confirm early clicks on prerendered rows are preserved during slow loads.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { hydrateBootstrap } from '../../site/core/data.js';
import { computeRankings, defaultAreaIds, listAreas, yearExtent } from '../../site/core/rank.js';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const siteDir = path.join(root, 'site');

const FIELDS = [
  { id: 'ece', dir: siteDir, hasSectorFilter: false },
  { id: 'biology', dir: path.join(siteDir, 'biology'), hasSectorFilter: false },
  { id: 'earth-space', dir: path.join(siteDir, 'earth-space'), hasSectorFilter: true },
];

for (const field of FIELDS) {
  test(`${field.id}: bootstrap bundle produces identical default rankings, extents, and year-strip totals`, () => {
    const rawBootstrap = JSON.parse(readFileSync(path.join(field.dir, 'bootstrap.json'), 'utf8'));
    const boot = hydrateBootstrap(rawBootstrap);
    assert.ok(boot, 'bootstrap must hydrate');

    const fullRegistry = JSON.parse(readFileSync(path.join(field.dir, 'data', 'areas.json'), 'utf8'));
    const fullInstitutions = JSON.parse(readFileSync(path.join(field.dir, 'data', 'institutions.json'), 'utf8'));
    const fullAreas = listAreas(fullRegistry);
    const bootAreas = listAreas(boot.registry);
    assert.deepEqual(
      bootAreas.map((a) => ({ ...a, venues: a.venues.map((v) => [v.key, v.display]) })),
      fullAreas.map((a) => ({ ...a, venues: a.venues.map((v) => [v.key, v.display || v.key]) })),
    );

    const areas = defaultAreaIds(fullAreas);
    const fullData = new Map(areas.map((id) => [
      id, JSON.parse(readFileSync(path.join(field.dir, 'data', `${id}.json`), 'utf8')),
    ]));
    const bootData = new Map(areas.map((id) => [id, boot.getAreaRows(id)]));

    const sel = {
      from: boot.from,
      to: boot.to,
      region: 'US',
      type: field.hasSectorFilter ? 'all' : undefined,
      areas,
      disabledVenues: [],
    };
    assert.deepEqual(
      computeRankings(sel, bootData, boot.institutions),
      computeRankings(sel, fullData, fullInstitutions),
    );

    // Narrowed window within bootstrap range must also match identically.
    const narrow = { ...sel, from: boot.from + 4, to: boot.to };
    assert.deepEqual(
      computeRankings(narrow, bootData, boot.institutions),
      computeRankings(narrow, fullData, fullInstitutions),
    );

    // Area extents must match full yearExtent across default areas.
    const expectedExt = yearExtent(fullData);
    let min = Infinity;
    let max = -Infinity;
    for (const id of areas) {
      const ext = boot.areaExtents.get(id);
      if (ext[0] < min) min = ext[0];
      if (ext[1] > max) max = ext[1];
    }
    assert.deepEqual({ min, max }, expectedExt);

    // US yearly totals for the year strip must match full data for every year.
    const expectedTotals = new Map();
    for (const rows of fullData.values()) {
      for (const r of rows) {
        if (fullInstitutions[r.i]?.country === 'US') {
          expectedTotals.set(r.y, (expectedTotals.get(r.y) || 0) + r.a);
        }
      }
    }
    const bootTotals = new Map();
    for (const id of areas) {
      for (const [y, val] of boot.yearTotals.get(id) || []) {
        bootTotals.set(y, (bootTotals.get(y) || 0) + val);
      }
    }
    assert.deepEqual([...bootTotals.keys()].sort((a, b) => a - b), [...expectedTotals.keys()].sort((a, b) => a - b));
    for (const [y, val] of expectedTotals) {
      assert.ok(Math.abs((bootTotals.get(y) || 0) - val) < 1e-9, `${field.id} year ${y} total mismatch`);
    }
  });
}

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')); }
catch (error) {
  if (process.env.PLAYWRIGHT_MODULE || error.code !== 'MODULE_NOT_FOUND') throw error;
}

test('early click on a prerendered institution before JS boots opens its details once ready', {
  timeout: 60_000,
  skip: !chromium && 'Optional Playwright dependency is not installed.',
}, async (t) => {
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  t.after(() => context.close());

  let releaseBootstrap;
  const bootstrapHeld = new Promise((resolve) => { releaseBootstrap = resolve; });
  let releaseMain;
  const mainHeld = new Promise((resolve) => { releaseMain = resolve; });

  const serveSite = async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    const filename = path.resolve(siteDir, `.${pathname.endsWith('/') ? pathname + 'index.html' : pathname}`);
    assert.ok(filename.startsWith(siteDir));
    if (pathname === '/main.js') await mainHeld;
    if (pathname === '/bootstrap.json') await bootstrapHeld;
    try { await route.fulfill({ path: filename }); }
    catch { await route.fulfill({ status: 404, body: 'Not found' }); }
  };
  await context.route('http://ece.test/**', serveSite);

  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.goto('http://ece.test/', { waitUntil: 'commit' });
  const firstBtn = page.locator('#ranking-body button.inst').first();
  const secondBtn = page.locator('#ranking-body button.inst').nth(1);
  await firstBtn.waitFor({ state: 'visible' });
  const firstId = await firstBtn.getAttribute('data-id');
  const secondId = await secondBtn.getAttribute('data-id');

  // Click #1 BEFORE main.js even loads.
  await firstBtn.click();
  assert.equal(await firstBtn.getAttribute('aria-expanded'), 'true');

  // Let main.js load and bind events, while bootstrap.json is still in flight.
  releaseMain();
  await page.waitForFunction(() => window.__eceAppBound === true);

  // Click #2 AFTER main.js bound events, BEFORE bootstrap.json resolves.
  await secondBtn.click();
  assert.equal(await secondBtn.getAttribute('aria-expanded'), 'true');

  // Now allow bootstrap.json to finish; both rows must stay expanded with detail panels.
  releaseBootstrap();
  await page.waitForFunction(() =>
    document.querySelector('#ranking-table').getAttribute('aria-busy') === 'false' &&
    document.querySelectorAll('tr.detail').length === 2,
  );
  assert.equal(await page.locator(`button.inst[data-id="${firstId}"]`).getAttribute('aria-expanded'), 'true');
  assert.equal(await page.locator(`button.inst[data-id="${secondId}"]`).getAttribute('aria-expanded'), 'true');
  assert.deepEqual(errors, []);
});
