// Rank by year and the change between the first and last complete years.

import { computeRankings, compareTrendRanks } from './rank.js';
import { computeAnnualRanks, institutionHistory } from './rank-history.js';
import { app, esc, fmtInt, isPartialYear } from './state.js';
import { tr } from './localization.js';

export function ensureTrendComparison(result) {
  if (result.trendRanks || !result.windows) return;
  const to = result.windows.late.to;
  const completeRows = to === result.sel.to ? result.rows
    : computeRankings({ ...result.sel, to }, result.data, app.institutions);
  result.trendRanks = compareTrendRanks(
    result.sel, result.data, app.institutions, completeRows, result.windows
  );
}

export function ensureAnnualRanks(result) {
  if (result.annualRanks) return;
  result.annualRanks = computeAnnualRanks({
    startYear: result.sel.from, endYear: result.sel.to,
    rankingsForYear: year => computeRankings(
      { ...result.sel, from: year, to: year }, result.data, app.institutions
    ),
    rankForResult: row => row.rank,
  });
}

// Yearly ranks take a pass over the data per year, so the table paints first
// and the trend column fills in afterwards.
export function scheduleTrends(result, onReady) {
  if (!result.windows || (result.annualRanks && result.trendRanks) || result.trendsPending) return;
  result.trendsPending = true;
  setTimeout(() => {
    if (app.result !== result) return;
    try {
      ensureTrendComparison(result);
      ensureAnnualRanks(result);
      onReady();
    } catch {
      result.trendsPending = false;
    }
  }, 0);
}

export function trendMovement(r, result) {
  const ranks = result.trendRanks?.get(r.id);
  return ranks?.early != null && ranks.late != null ? ranks.early - ranks.late : null;
}

export function trendWindowLabel(window) {
  return window.from === window.to ? String(window.from) : `${window.from}–${window.to}`;
}

// The sparkline shows annual ranks across the region. The badge uses the two windows.
export function trendCell(r, result) {
  if (!result.annualRanks) return '';
  const history = institutionHistory(result.annualRanks, r.id).filter((h) => !isPartialYear(h.year));
  const points = history.filter((h) => h.rank !== null);
  if (history.length < 2 || points.length < 2) return '';
  const ranks = points.map((h) => h.rank);
  const best = Math.min(...ranks), worst = Math.max(...ranks);
  const W = 64, H = 20, pad = 3;
  const x = (year) => pad + ((year - history[0].year) / (history[history.length - 1].year - history[0].year)) * (W - 2 * pad);
  const y = (rank) => (worst === best ? H / 2 : pad + ((rank - best) / (worst - best)) * (H - 2 * pad));
  // Break the line across years with no credit instead of bridging them.
  let d = '';
  let pen = false;
  for (const h of history) {
    if (h.rank === null) { pen = false; continue; }
    d += `${pen ? 'L' : 'M'}${x(h.year).toFixed(1)},${y(h.rank).toFixed(1)}`;
    pen = true;
  }
  const end = points[points.length - 1];
  const moved = trendMovement(r, result);
  let delta = '';
  if (moved !== null) {
    const { early, late } = result.trendRanks.get(r.id);
    const title = tr('{earlyYears} #{early} → {lateYears} #{late} among the top {count}', {
      earlyYears: trendWindowLabel(result.windows.early), early,
      lateYears: trendWindowLabel(result.windows.late), late, count: result.trendRanks.size,
    });
    const change = moved === 0 ? '–' : `${moved > 0 ? '▲' : '▼'}${fmtInt.format(Math.abs(moved))}`;
    delta = `<span class="trend-delta${moved ? (moved > 0 ? ' up' : ' down') : ''}" title="${esc(title)}" aria-label="${esc(title)}">${change}</span>`;
  }
  const label = tr('Rank by year: {ranks}', { ranks: history.map((h) => `${h.year} ${h.rank === null ? tr('unranked') : `#${h.rank}`}`).join(', ') });
  return `<span class="trend"><svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">` +
    `<title>${esc(label)}</title><path d="${d}"/><circle cx="${x(end.year).toFixed(1)}" cy="${y(end.rank).toFixed(1)}" r="2.5"/></svg>${delta}</span>`;
}
