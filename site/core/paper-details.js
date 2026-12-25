import { th, tr, formatLocale } from './localization.js';
import { reportUrl } from './rank.js';

const PAGE_SIZE = 50;
const countFormat = new Intl.NumberFormat(formatLocale);
const creditFormat = new Intl.NumberFormat(formatLocale, { maximumFractionDigits: 6 });

function sourceUrl(identity, source) {
  if (identity.startsWith('doi:')) {
    return 'https://doi.org/' + identity.slice(4).split('/').map(encodeURIComponent).join('/');
  }
  if (source?.startsWith('https://')) return source;
  if (/^openalex:W\d+$/.test(identity)) return 'https://openalex.org/' + identity.slice(9);
  if (/^s2:\d+$/.test(identity)) return 'https://www.semanticscholar.org/paper/CorpusID:' + identity.slice(3);
  return null;
}

function paperItem(entry, { name, id, area, year, venueNames, esc }) {
  const { identity, title, venue, authors, credit } = entry;
  const url = sourceUrl(identity, entry.source);
  const label = title || (identity.startsWith('doi:') ? identity.slice(4) : tr('Title unavailable'));
  const report = reportUrl({ name, id, page: location.href, paper: { identity, title, venue, year, area } });
  const item = document.createElement('li');
  item.innerHTML =
    `<div class="paper-title" dir="auto">${url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>` : esc(label)}</div>` +
    `<div class="paper-meta"><bdi>${esc(venueNames.get(venue) || venue)}</bdi> · ${th('{credit} credit', { credit: creditFormat.format(credit) })}</div>` +
    (authors.length ? `<div class="paper-authors">${th('Credited authors: {authors}', { authors: authors.join(', ') })}</div>` : '') +
    `<a class="paper-report" href="${esc(report)}" target="_blank" rel="noopener"><span aria-hidden="true">${th('Report a problem')}</span><span class="visually-hidden">${th('Report a problem with {title}', { title: label })}</span></a>`;
  return item;
}

export function openPaperDetails(options) {
  const { trigger, areaName, displayName, counts, from, to, papers, loadYear, esc } = options;
  const years = [...counts.keys()].sort((a, b) => b - a);
  if (!years.length) return;
  const rangeSummary = from === to ? '' :
    ` · ${papers === 1 ? th('1 paper, {from}–{to}', { from, to }) : th('{count} papers, {from}–{to}', { count: countFormat.format(papers), from, to })}`;
  const dialog = document.createElement('dialog');
  dialog.className = 'paper-dialog';
  dialog.setAttribute('aria-labelledby', 'paper-dialog-title');
  dialog.innerHTML = `
    <header>
      <h2 id="paper-dialog-title">${th('{area} papers', { area: areaName })}</h2>
      <button type="button" class="paper-close" autofocus>${th('Close')}</button>
      <p><bdi>${esc(displayName)}</bdi>${rangeSummary}</p>
    </header>
    <div class="paper-controls">
      <label>${th('Year')} <select>${years.map(year => `<option>${year}</option>`).join('')}</select></label>
      <p role="status"></p>
    </div>
    <ol></ol>
    <button type="button" class="paper-more" hidden>${th('Show more papers')}</button>
    <button type="button" class="paper-retry" hidden>${th('Try again')}</button>`;

  const select = dialog.querySelector('select');
  const status = dialog.querySelector('[role="status"]');
  const list = dialog.querySelector('ol');
  const more = dialog.querySelector('.paper-more');
  const retry = dialog.querySelector('.paper-retry');
  let request = 0;
  let entries = [];
  let shown = 0;
  const append = () => {
    const year = Number(select.value);
    for (const entry of entries.slice(shown, shown + PAGE_SIZE)) list.append(paperItem(entry, { ...options, year }));
    shown = list.children.length;
    if (shown >= entries.length && document.activeElement === more) select.focus();
    more.hidden = shown >= entries.length;
    const total = countFormat.format(entries.length);
    status.textContent = more.hidden
      ? (entries.length === 1 ? tr('1 paper') : tr('{count} papers', { count: total }))
      : tr('{shown} of {total} papers', { shown: countFormat.format(shown), total });
  };
  const load = async () => {
    const year = Number(select.value);
    const current = ++request;
    list.replaceChildren();
    entries = [];
    shown = 0;
    more.hidden = retry.hidden = true;
    status.textContent = tr('Loading papers…');
    try {
      const result = await loadYear(year);
      if (!dialog.open || current !== request) return;
      if (result.length !== counts.get(year)) throw new Error('Paper count differs from ranking');
      entries = result;
      append();
    } catch {
      if (!dialog.open || current !== request) return;
      status.textContent = tr('Could not load papers.');
      retry.hidden = false;
    }
  };
  select.addEventListener('change', load);
  more.addEventListener('click', append);
  retry.addEventListener('click', () => { select.focus(); void load(); });
  dialog.querySelector('.paper-close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    dialog.remove();
    const replacement = trigger.isConnected ? trigger : document.querySelector(
      `button[data-paper-area="${CSS.escape(options.area)}"][data-paper-institution="${CSS.escape(options.id)}"]`,
    );
    replacement?.focus();
  }, { once: true });
  document.body.append(dialog);
  dialog.showModal();
  void load();
}
