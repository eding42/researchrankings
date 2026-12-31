// The generated pages must match what the browser computes for the default
// selection. Run: node --test tests/frontend/prerender.test.mjs

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { build, FIELDS, PAGE_LIST, pageSlugs, slugOf, staleFolders } from '../../pipeline/prerender_site.mjs';

const siteDir = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'site');
const files = await build(siteDir);
const recorded = JSON.parse(readFileSync(PAGE_LIST, 'utf8'));
const fix = 'Run: node pipeline/prerender_site.mjs';

test('generated files match the checked-in data', () => {
  for (const [rel, text] of files) assert.equal(readFileSync(path.join(siteDir, rel), 'utf8'), text, `${rel} is out of date. ${fix}`);
  assert.deepEqual(staleFolders(siteDir, files), [], fix);
});

test('every field gets the same kinds of page', () => {
  const kinds = FIELDS.map(({ dir }) => [...files.keys()]
    .filter((rel) => rel.startsWith(dir) && !FIELDS.some((other) => other.dir.length > dir.length && rel.startsWith(other.dir)))
    .map((rel) => rel.slice(dir.length).replace(/^institution\/[^/]+\/index/, 'institution/*/index'))
    .filter((rel) => rel !== 'sitemap.xml' && !rel.startsWith('..')).sort());
  for (const list of kinds) assert.deepEqual([...new Set(list)], [...new Set(kinds[0])]);
});

for (const { id, dir, subject } of FIELDS) {
  const html = files.get(`${dir}index.html`);
  const origin = /<link rel="canonical" href="([^"]+)">/.exec(html)[1];

  test(`${id}: index.html lists 100 ranked institutions and valid structured data`, () => {
    assert.equal((html.match(/<tr class="inst-row">/g) || []).length, 100);
    const ld = JSON.parse(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/.exec(html)[1]);
    const list = ld['@graph'].find((n) => n['@type'] === 'ItemList');
    assert.equal(list.itemListElement.length, 100);
    assert.equal(list.itemListElement[0].position, 1);
    assert.ok(html.includes(`>${list.itemListElement[0].name.replace(/&/g, '&amp;')}</button>`));
    assert.ok(ld['@graph'].every((node) => node['@id'].startsWith(origin)));
  });

  test(`${id}: every school that has had a page still has one, at the same address`, () => {
    const missing = Object.values(recorded[id]).filter((slug) => !files.has(`${dir}institution/${slug}/index.html`));
    assert.deepEqual(missing, []);
  });

  test(`${id}: each institution has a page with the rank shown in the table, linked from the index and the sitemap`, () => {
    const pages = [...files.keys()].filter((rel) => rel.startsWith(`${dir}institution/`) && rel !== `${dir}institution/index.html`);
    assert.equal(pages.length, Object.keys(recorded[id]).length);
    const index = files.get(`${dir}institution/index.html`);
    assert.equal((index.match(/<li><span class="n">/g) || []).length, 100);
    const first = /<tr class="inst-row"><td class="num rank">(?:<span[^>]*>)?(\d+).*?<\/span>([^<]+)<\/button>.*?<td class="num score">([\d.,]+)</.exec(html);
    const slug = slugOf(first[2].replace(/&amp;/g, '&'));
    const page = files.get(`${dir}institution/${slug}/index.html`);
    assert.ok(page.includes(`<h1>${first[2]}</h1>`));
    assert.ok(page.includes(`<dd>#${first[1]}<small> of `) && page.includes(`<dd>${first[3]}</dd>`));
    assert.match(page, new RegExp(`<p class="lede">.+ ranks #${first[1]} of [\\d,]+ US institutions in ${subject} research, \\d{4}–\\d{4}\\.</p>`));
    assert.ok(page.includes(`, ${origin}institution/${slug}/</cite>`));
    for (const rel of pages) {
      const route = rel.replace(/index\.html$/, '');
      const rank = Number(/<dt>US rank<\/dt><dd>#(\d+)/.exec(files.get(rel))[1]);
      if (rank < 100) assert.ok(index.includes(`href="/${route}"`), `${route} missing from the index`);
      assert.ok(files.get('sitemap.xml').includes(`<loc>https://ecerankings.eding.dev/${route}</loc>`), `${route} missing from the sitemap`);
      JSON.parse(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/.exec(files.get(rel))[1]);
    }
  });

  test(`${id}: institution pages link prominently back to the interactive rankings`, () => {
    const cta = (page) => /<div class="rank-cta">[\s\S]*?<a class="cta-button" href="([^"]+)">Open the interactive rankings/.exec(page)[1];
    const list = files.get(`${dir}institution/index.html`);
    assert.equal(cta(list), `/${dir}`);
    const first = /<li><span class="n">1<\/span><a href="\/([^"]+)">/.exec(list);
    assert.ok(first, 'first-ranked institution is missing');
    assert.ok(cta(files.get(`${first[1]}index.html`)).startsWith(`/${dir}#open=`));
  });
}

test('a page keeps its address when the school leaves the top 100 or is renamed', () => {
  const row = (id, name) => ({ id: `https://openalex.org/${id}`, name });
  const slugs = pageSlugs({ I1: 'old-name', I2: 'left-the-list' }, [row('I1', 'New Name'), row('I3', 'Just Arrived')]);
  assert.deepEqual([...slugs], [['I1', 'old-name'], ['I2', 'left-the-list'], ['I3', 'just-arrived']]);
  assert.throws(() => pageSlugs({ I1: 'same' }, [row('I2', 'Same')]), /not unique/);
});

test('slugs are plain ASCII', () => {
  assert.equal(slugOf('Texas A&M University'), 'texas-a-and-m-university');
  assert.equal(slugOf('École Polytechnique, Montréal'), 'ecole-polytechnique-montreal');
});

test('translated pages write numbers the way the browser does', () => {
  const locales = readdirSync(path.join(siteDir, 'locales')).filter((name) => name !== 'institutions.json')
    .map((name) => JSON.parse(readFileSync(path.join(siteDir, 'locales', name), 'utf8')).language);
  const numbers = ['77.21', '2,351.9', '12,351.9', '990', '5,266'];
  const python = `import json,sys; sys.path.insert(0,'pipeline'); from localize_site import display_number
print(json.dumps({c: [display_number(n, c) for n in json.loads(sys.argv[2])] for c in json.loads(sys.argv[1])}))`;
  const written = JSON.parse(execFileSync(process.env.ECE_PYTHON || 'python3',
    ['-c', python, JSON.stringify(locales), JSON.stringify(numbers)], { cwd: path.join(siteDir, '..'), encoding: 'utf8' }));
  for (const code of locales) {
    assert.deepEqual(written[code], numbers.map((text) => {
      const digits = text.split('.')[1]?.length || 0;
      return new Intl.NumberFormat(`${code}-u-nu-latn`, { minimumFractionDigits: digits, maximumFractionDigits: digits })
        .format(Number(text.replace(/,/g, '')));
    }), code);
  }
});
