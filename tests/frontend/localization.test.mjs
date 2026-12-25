import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { access, mkdir, mkdtemp, rm } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { preferredLocale } from '../../site/core/localization.js';
import { searchRows } from '../../site/core/rank.js';

test('browser language matching keeps Chinese scripts distinct and respects preference order', () => {
  const supported = ['en', 'zh-Hans', 'es'];
  assert.equal(preferredLocale(['zh-CN', 'en-US'], supported), 'zh-Hans');
  assert.equal(preferredLocale(['zh-TW', 'en-US'], supported), 'en');
  assert.equal(preferredLocale(['en-US', 'zh-CN'], supported), 'en');
  assert.equal(preferredLocale(['es-MX'], supported), 'es');
  assert.equal(preferredLocale(['invalid!', 'zh-Hant'], supported), null);
  assert.equal(preferredLocale(['hi-IN', 'en-IN'], ['en', 'hi']), 'hi');
  assert.equal(preferredLocale(['fa-IR'], ['en', 'fa']), 'fa');
  const pilots = ['en', 'ja', 'de', 'pt-BR'];
  assert.equal(preferredLocale(['ja-JP'], pilots), 'ja');
  assert.equal(preferredLocale(['de-AT'], pilots), 'de');
  assert.equal(preferredLocale(['pt-PT'], pilots), 'pt-BR');
  assert.equal(preferredLocale(['pt-BR'], pilots), 'pt-BR');
});

test('localized search aliases preserve the separate Beijing and Hsinchu institutions', () => {
  const rows = [
    { name: 'Tsinghua University', aliases: ['清华大学', 'THU'] },
    { name: 'National Tsing Hua University', aliases: ['國立清華大學', '国立清华大学', 'NTHU'] },
  ];
  const find = query => searchRows(rows, query, row => row.name, row => row.aliases);
  assert.deepEqual(find('清华大学'), [rows[0]]);
  assert.deepEqual(find('ＴＨＵ'), [rows[0]]);
  assert.deepEqual(find('國立清華大學'), [rows[1]]);
  assert.deepEqual(find('国立清华大学'), [rows[1]]);
  assert.deepEqual(find('National Tsing Hua'), [rows[1]]);
});

test('Turkish aliases keep dotted and dotless i distinct alongside canonical names', () => {
  const rows = [{ name: 'Istanbul Technical University', aliases: ['İstanbul Teknik Üniversitesi', 'İTÜ'] }];
  const find = query => searchRows(rows, query, row => row.name, row => row.aliases, 'tr');
  for (const query of ['İSTANBUL TEKNİK', 'istanbul teknik', 'itü', 'ISTANBUL TECHNICAL']) {
    assert.deepEqual(find(query), rows, query);
  }
  assert.deepEqual(find('ıstanbul teknik'), []);
  assert.deepEqual(find('ıtü'), []);
  assert.equal(preferredLocale(['tr-TR'], ['en', 'tr', 'ru']), 'tr');
  assert.equal(preferredLocale(['ru-RU'], ['en', 'tr', 'ru']), 'ru');
});

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')); }
catch (error) {
  if (process.env.PLAYWRIGHT_MODULE || error.code !== 'MODULE_NOT_FOUND') throw error;
}

async function switchLanguage(page, code) {
  await page.locator('.language-menu summary').click();
  await page.locator(`.language-menu [hreflang="${code}"]`).click();
}

async function packagedPage(t, locale, browserLocale) {
  const directory = await mkdtemp(path.join(tmpdir(), 'ece-localization-'));
  let browser;
  t.after(async () => {
    await browser?.close();
    await rm(directory, { recursive: true, force: true });
  });
  const packaged = path.join(directory, 'public');
  const root = fileURLToPath(new URL('../../', import.meta.url));
  execFileSync(process.env.ECE_PYTHON || 'python3', [
    'pipeline/package_site.py', '--all-fields', '--preview-locale', locale, '--out', packaged,
  ], { cwd: root });

  browser = await chromium.launch();
  const context = await browser.newContext({ locale: browserLocale, viewport: { width: 1280, height: 900 } });
  const hosts = { 'ece.test': 'ece', 'ecerankings.eding.dev': 'ece',
    'biologyrankings.eding.dev': 'biology', 'earthspacerankings.eding.dev': 'earth-space' };
  await context.route(url => url.hostname in hosts, async route => {
    const { hostname, pathname } = new URL(route.request().url());
    const site = path.join(packaged, hosts[hostname]);
    const relative = pathname.endsWith('/') ? pathname + 'index.html'
      : path.extname(pathname) ? pathname : pathname + '.html';
    const file = path.join(site, relative);
    try { await access(file); }
    catch {
      const localized = path.join(site, locale.toLowerCase(), '404.html');
      const fallback = pathname.startsWith('/' + locale.toLowerCase() + '/') ? localized : path.join(site, '404.html');
      await route.fulfill({ path: fallback, status: 404 });
      return;
    }
    await route.fulfill({ path: file });
  });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.stack || error.message));
  page.on('requestfailed', request => errors.push(request.url() + ' ' + request.failure()?.errorText));
  return { page, errors };
}

test('packaged Simplified Chinese edition through the ranking UI', {
  timeout: 90_000,
  skip: !chromium && 'Optional Playwright dependency is not installed.',
}, async t => {
  const { page, errors } = await packagedPage(t, 'zh-Hans', 'zh-CN');
  const ready = () => page.waitForFunction(() => document.querySelector('.inst-row') &&
    document.querySelector('#ranking-table').getAttribute('aria-busy') === 'false');
  const results = () => page.locator('.inst-row').evaluateAll(rows => rows.map(row => [
    row.querySelector('button.inst').dataset.id,
    row.querySelector('.rank').textContent,
    row.querySelector('.score').textContent,
  ]));
  const capture = async name => {
    if (!process.env.ECE_SCREENSHOTS) return;
    await mkdir(process.env.ECE_SCREENSHOTS, { recursive: true });
    await page.screenshot({ path: path.join(process.env.ECE_SCREENSHOTS, name + '.png') });
  };

  await page.goto('http://ece.test/');
  await ready();
  assert.equal(await page.locator('.offer a').textContent(), '切换至简体中文');
  await page.locator('.offer a').click();
  await ready();
  assert.equal(await page.locator('html').getAttribute('lang'), 'zh-Hans');
  assert.equal(await page.locator('.site-title a').getAttribute('href'), '/zh-hans/');
  assert.equal(await page.locator('.theme-toggle').getAttribute('aria-label'), '切换到深色模式');
  assert.equal(await page.locator('#region').inputValue(), 'US');
  assert.equal(await page.locator('.offer button').first().textContent(), '查看中国机构排名');
  await capture('zh-hans-first-visit');
  await page.locator('.offer button').first().click();
  await ready();
  assert.equal(await page.locator('.offer').count(), 0);
  assert.equal(await page.locator('#region').inputValue(), 'CN');
  assert.match(page.url(), /region=CN/);
  await page.goto('http://ece.test/zh-hans/');
  await ready();
  assert.equal(await page.locator('.offer').count(), 0);

  await page.goto('http://ece.test/zh-hans/#from=2020&to=2025&region=world&areas=circuits');
  await ready();
  const chinese = await results();
  assert.ok(chinese.length > 20);
  await capture('zh-hans-desktop');
  await switchLanguage(page, 'en');
  await ready();
  assert.equal(await page.locator('html').getAttribute('lang'), 'en');
  assert.deepEqual(await results(), chinese);
  assert.equal(new URL(page.url()).hash, '#from=2020&region=world&areas=circuits');

  await page.locator('#search').fill('国立清华大学');
  assert.deepEqual((await results()).map(row => row[0]), ['https://openalex.org/I25846049']);
  await switchLanguage(page, 'zh-Hans');
  await ready();
  await page.locator('#search').fill('清华大学');
  assert.deepEqual((await results()).map(row => row[0]), ['https://openalex.org/I99065089']);
  assert.match(await page.locator('.inst').first().textContent(), /清华大学/);
  await page.locator('.inst').first().click();
  assert.match(await page.locator('.breakdown caption').textContent(), /各研究方向/);
  assert.equal(await page.locator('.institution-original-name').textContent(), 'Tsinghua University');

  await page.locator('#view-compare').click();
  await page.locator('.compare-search-input').first().fill('北大');
  await page.locator('.compare-search-item[data-select-school="https://openalex.org/I20231570"]').click();
  await page.locator('.compare-search-input').last().fill('THU');
  await page.locator('#compare-results-1 .compare-search-item[data-select-school="https://openalex.org/I99065089"]').click();
  await page.locator('.compare-history').waitFor({ state: 'visible' });
  assert.match(await page.locator('.compare-history h3').textContent(), /历年/);
  await capture('zh-hans-comparison');

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('about:blank');
  await page.goto('http://ece.test/zh-hans/#region=CN');
  await ready();
  assert.equal(await page.locator('.offer').count(), 0);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await capture('zh-hans-mobile');
  for (const host of ['biologyrankings.eding.dev', 'earthspacerankings.eding.dev']) {
    await page.goto(`https://${host}/`);
    await ready();
    assert.equal(await page.locator('html').getAttribute('lang'), 'en');
    assert.equal(await page.locator('.language-menu [hreflang="zh-Hans"]').count(), 1);
    const english = await results();
    await switchLanguage(page, 'zh-Hans');
    await ready();
    assert.equal(await page.locator('html').getAttribute('lang'), 'zh-Hans');
    assert.equal(page.url(), `https://${host}/zh-hans/`);
    assert.deepEqual(await results(), english);
    assert.equal(await page.locator('#region').inputValue(), 'US');
    const others = await page.locator('.site-switch-menu a').evaluateAll(links => links.map(link => link.href));
    assert.ok(others.length === 2 && others.every(href => /^https:\/\/\w+\.eding\.dev\/zh-hans\/$/.test(href) && !href.includes(host)));
  }

  await page.goto('http://ece.test/zh-hans/methodology');
  assert.equal(await page.locator('h1').textContent(), '排名方法');
  const formula = await page.locator('.formula').textContent();
  await capture('zh-hans-methodology-mobile');
  await page.setViewportSize({ width: 1280, height: 900 });
  await capture('zh-hans-methodology-desktop');
  await switchLanguage(page, 'en');
  assert.equal(new URL(page.url()).pathname, '/methodology');
  assert.equal(await page.locator('.formula').textContent(), formula);
  await switchLanguage(page, 'zh-Hans');
  await page.locator('main a[href="/zh-hans/coverage"]').click();
  await page.locator('#venues .cov-key').first().waitFor({ state: 'attached' });
  assert.match(await page.locator('#venues h2').first().textContent(), /电路/);
  assert.match(await page.locator('.cov-legend').textContent(), /已纳入排名/);
  assert.ok(await page.locator('#venues .cov-key[title*="年"]').count() > 0);
  await capture('zh-hans-coverage-desktop');

  await page.goto('http://ece.test/zh-hans/institution/');
  assert.equal(await page.locator('.inst-index li').count(), 100);
  const topSchool = await page.locator('.inst-index a').first().textContent();
  await page.locator('.inst-index a').first().click();
  assert.match(new URL(page.url()).pathname, /^\/zh-hans\/institution\//);
  assert.equal(await page.locator('h1').textContent(), topSchool);
  assert.ok(await page.getByRole('heading', { name: '历年美国排名' }).isVisible());
  assert.match(await page.locator('.rank-cta a').getAttribute('href'), /^\/zh-hans\/#open=/);
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await capture('zh-hans-profile-mobile');

  await page.goto('https://earthspacerankings.eding.dev/zh-hans/methodology');
  assert.equal(await page.locator('h1').textContent(), '排名方法');
  await page.locator('.site-header a[href="/zh-hans/coverage"]').click();
  await page.locator('#venues .cov').first().waitFor();
  assert.match(await page.locator('#venues h2').first().textContent(), /天文学/);
  const missing = await page.goto('http://ece.test/zh-hans/nonexistent/page');
  assert.equal(missing.status(), 404);
  assert.equal(await page.locator('h1').textContent(), '未找到页面');
  assert.equal(await page.locator('main a').getAttribute('href'), '/zh-hans/');
  assert.deepEqual(errors, []);
});


const reviewedLocale = process.env.ECE_REVIEW_LOCALE;
test('Hindi offer, browser preferences, and India institution search', {
  timeout: 90_000,
  skip: !chromium && 'Optional Playwright dependency is not installed.',
}, async t => {
  const { page, errors } = await packagedPage(t, 'hi', 'hi-IN');
  const origin = 'http://ece.test';
  const ready = () => page.waitForFunction(() => document.querySelector('.inst-row') &&
    document.querySelector('#ranking-table').getAttribute('aria-busy') === 'false');
  const capture = async name => {
    if (!process.env.ECE_SCREENSHOTS) return;
    await mkdir(process.env.ECE_SCREENSHOTS, { recursive: true });
    await page.screenshot({ path: path.join(process.env.ECE_SCREENSHOTS, name + '.png') });
  };

  await page.goto(origin + '/');
  await ready();
  const offer = page.locator('.offer');
  assert.equal(await offer.locator('a').textContent(), 'हिंदी में देखें');
  assert.equal(await offer.locator('button').count(), 1);
  assert.equal(await offer.locator('p').count(), 0);
  await capture('hi-offer-desktop');

  const menu = page.locator('.language-menu');
  for (const width of [1280, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await menu.locator('summary').click();
    await page.waitForFunction(() => {
      const box = document.querySelector('.language-menu-list').getBoundingClientRect();
      return box.width > 0 && box.left >= 0 && box.right <= innerWidth;
    });
    await page.keyboard.press('Escape');
    assert.equal(await menu.getAttribute('open'), null);
  }
  await menu.locator('summary').click();
  // The open menu covers the middle of the heading on narrow screens.
  await page.locator('h1').click({ position: { x: 4, y: 4 } });
  assert.equal(await menu.getAttribute('open'), null);

  await page.setViewportSize({ width: 390, height: 844 });
  await capture('hi-offer-mobile');
  await offer.locator('button').click();
  await page.reload();
  await ready();
  assert.equal(await offer.count(), 0);
  assert.equal(await page.evaluate(() => localStorage.getItem('ecerankings.language.dismissed')), 'hi');

  await switchLanguage(page, 'hi');
  await ready();
  assert.equal(new URL(page.url()).pathname, '/hi/');
  assert.equal(await page.locator('#region').inputValue(), 'US');
  assert.equal(await offer.locator('button').first().textContent(), 'भारत के संस्थानों की रैंकिंग देखें');
  assert.equal(await page.evaluate(() => localStorage.getItem('ecerankings.language')), 'hi');
  assert.deepEqual(await page.context().cookies(), []);
  await capture('hi-home-mobile');
  await page.setViewportSize({ width: 1280, height: 900 });
  await capture('hi-home-desktop');

  await page.goto(origin + '/');
  await page.waitForURL(origin + '/hi/');
  await ready();
  await offer.locator('button').last().click();
  await page.reload();
  await ready();
  assert.equal(await offer.count(), 0);
  assert.equal(await page.locator('#region').inputValue(), 'US');
  const rankingFilter = '#from=2020&region=IN&areas=circuits';
  await page.goto(origin + '/' + rankingFilter);
  await ready();
  assert.equal(await page.locator('html').getAttribute('lang'), 'en');
  await switchLanguage(page, 'hi');
  await ready();
  assert.equal(new URL(page.url()).hash, rankingFilter);
  assert.equal(await page.locator('.offer').count(), 0);
  await capture('hi-india-desktop');

  const iid = 'https://openalex.org/I162827531';
  for (const query of ['आईआईटी मुंबई', 'Indian Institute of Technology Bombay']) {
    await page.locator('#search').fill(query);
    assert.deepEqual(await page.locator('.inst-row .inst').evaluateAll(rows => rows.map(row => row.dataset.id)), [iid]);
    assert.match(await page.locator('.inst').first().textContent(), /भारतीय प्रौद्योगिकी संस्थान मुंबई/);
  }
  await page.locator('.inst').first().click();
  assert.equal(await page.locator('.institution-original-name').textContent(), 'Indian Institute of Technology Bombay');
  await page.locator('#view-compare').click();
  await page.locator('.compare-search-input').first().fill('आईआईटी मुंबई');
  await page.locator(`.compare-search-item[data-select-school="${iid}"]`).click();
  assert.match(await page.locator('.compare-school').first().textContent(), /भारतीय प्रौद्योगिकी संस्थान मुंबई/);

  await page.goto(origin + '/hi/methodology');
  assert.match(await page.locator('main').textContent(), /हर लेखक का हिस्सा उसके शोधपत्र में बताए गए संस्थानों को मिलता है/);
  await capture('hi-methodology-desktop');
  await page.setViewportSize({ width: 390, height: 844 });
  await capture('hi-methodology-mobile');
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
});

test('candidate locale renders and retains ranking filters', {
  timeout: 60_000,
  skip: !reviewedLocale || (!chromium && 'Playwright is required for this browser check.'),
}, async t => {
  const { page, errors } = await packagedPage(t, reviewedLocale, reviewedLocale);
  const waitForRows = async () => page.waitForFunction(() => document.querySelector('.inst-row') &&
    document.querySelector('#ranking-table').getAttribute('aria-busy') === 'false');
  await page.goto(`http://ece.test/${reviewedLocale.toLowerCase()}/#from=2020&region=world&areas=circuits`);
  await waitForRows();
  assert.equal(await page.locator('html').getAttribute('lang'), reviewedLocale);
  if (reviewedLocale === 'fa') {
    assert.equal(await page.locator('html').getAttribute('dir'), 'rtl');
    assert.match(await page.locator('.inst-row .score').first().textContent(), /^\d/);
    assert.equal(await page.locator('.ys-plot').first().evaluate(el => getComputedStyle(el).direction), 'ltr');
  }
  assert.equal(await page.locator('#region').inputValue(), 'world');
  assert.equal(await page.locator('#year-from').inputValue(), '2020');
  const heading = await page.locator('h1').textContent();
  const rows = await page.locator('.inst-row .inst').evaluateAll(items => items.map(item => item.dataset.id));

  await page.locator('.inst-row .inst').first().click();
  const breakdown = page.locator('table.breakdown');
  await breakdown.waitFor();
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const labels = await breakdown.locator('thead th').evaluateAll(headers => headers.flatMap(header => {
      const bounds = header.getBoundingClientRect();
      const text = document.createRange();
      text.selectNodeContents(header);
      return [...text.getClientRects()].some(rect => rect.left < bounds.left - 1 || rect.right > bounds.right + 1)
        ? [header.textContent.trim()] : [];
    }));
    assert.deepEqual(labels, [], `${reviewedLocale} breakdown headers at ${width}px`);
  }
  await page.setViewportSize({ width: 1280, height: 900 });

  if (process.env.ECE_SCREENSHOTS) {
    await mkdir(process.env.ECE_SCREENSHOTS, { recursive: true });
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.screenshot({ path: path.join(process.env.ECE_SCREENSHOTS, `${reviewedLocale}-${width}.png`) });
    }
  }
  await switchLanguage(page, 'en');
  await waitForRows();
  assert.notEqual(await page.locator('h1').textContent(), heading);
  assert.equal(await page.locator('#year-from').inputValue(), '2020');
  assert.deepEqual(await page.locator('.inst-row .inst').evaluateAll(items => items.map(item => item.dataset.id)), rows);
  if (reviewedLocale === 'ar') {
    await page.goto('http://ece.test/#region=world');
    await waitForRows();
    await page.locator('#search').fill('KSU');
    await page.locator('.inst-row .inst', { hasText: 'Kansas State University' }).waitFor();
    assert.equal(await page.locator('.inst-row .inst', { hasText: 'King Saud University' }).count(), 1);
  }
  const prefix = `http://ece.test/${reviewedLocale.toLowerCase()}`;
  const pageTemplates = [
    ['/methodology', '.formula'],
    ['/coverage', '#venues .cov'],
    ['/institution/', '.inst-index a'],
    ['/institution/georgia-institute-of-technology/', '.inst-areas'],
    ['/', '#ranking-table', 'https://biologyrankings.eding.dev'],
    ['/', '#ranking-table', 'https://earthspacerankings.eding.dev'],
    ['/methodology', '.formula', 'https://earthspacerankings.eding.dev'],
    ['/institution/stanford-university/', '.inst-areas', 'https://earthspacerankings.eding.dev'],
    ['/methodology', '.formula', 'https://biologyrankings.eding.dev'],
    ['/coverage', '#venues .cov', 'https://biologyrankings.eding.dev'],
    ['/institution/stanford-university/', '.inst-areas', 'https://biologyrankings.eding.dev'],
    ['/coverage', '#venues .cov', 'https://earthspacerankings.eding.dev'],
  ];
  for (const [route, content, origin = 'http://ece.test'] of pageTemplates) {
    const response = await page.goto(origin + '/' + reviewedLocale.toLowerCase() + route);
    assert.equal(response.status(), 200);
    assert.equal(await page.locator('html').getAttribute('lang'), reviewedLocale);
    if (content === '#ranking-table') await waitForRows();
    else await page.locator(content).first().waitFor({ state: 'attached' });
  }
  const notFound = await page.goto(prefix + '/missing-page');
  assert.equal(notFound.status(), 404);
  assert.equal(await page.locator('html').getAttribute('lang'), reviewedLocale);

  await page.goto(prefix + '/methodology');
  await switchLanguage(page, 'en');
  assert.equal(new URL(page.url()).pathname, '/methodology');
  assert.deepEqual(errors, []);
});

test('Persian search accepts Arabic keyboard letters', () => {
  const rows = [{ name: 'Amirkabir University of Technology', aliases: ['دانشگاه صنعتی امیرکبیر'] }, { name: 'Shiraz University', aliases: ['دانشگاه شیراز'] }];
  const find = query => searchRows(rows, query, row => row.name, row => row.aliases, 'fa').map(row => row.name);
  assert.deepEqual(find('اميركبير'), ['Amirkabir University of Technology']);
  assert.deepEqual(find('امیرکبیر'), ['Amirkabir University of Technology']);
  assert.deepEqual(find('شيراز'), ['Shiraz University']);
  assert.deepEqual(find('shiraz'), ['Shiraz University']);
});
