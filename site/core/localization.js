// Package-time locale data. Source checkouts and sister sites use English.
const data = typeof document === 'undefined' ? null
  : JSON.parse(document.getElementById('ranking-localization')?.textContent || 'null');

const messages = data?.messages || {};
export const uiLocale = data?.locale || 'en';
// Keep years, dates and table values in the same digit style as the static pages.
const formatLocales = { ar: 'ar-u-nu-latn', bn: 'bn-u-nu-latn', fa: 'fa-u-ca-gregory-nu-latn' };
export const formatLocale = formatLocales[uiLocale] ?? uiLocale;
export const rtl = typeof document !== 'undefined' && document.documentElement.dir === 'rtl';
export const nextTriangle = rtl ? '◂' : '▸';
export const localRegion = data?.localRegion;
export const uiAreas = data?.areas || {};
export const uiClusters = data?.clusters || {};
export const uiRegions = data?.regions || {};
export const uiAreaLabels = data?.areaLabels || {};

// Use the public English asset path even when the page lives under a locale prefix.
export function sharedPageAsset(relative) {
  return data?.page ? new URL(relative, new URL(data.page, location.origin)).href : relative;
}

export function localizedPage(path) {
  return uiLocale === 'en' ? path : '/' + uiLocale.toLowerCase() + path;
}

export function tr(message, values = {}) {
  const translated = Object.hasOwn(messages, message) ? messages[message] : message;
  return translated.replace(/\{(\w+)\}/g, (token, name) => {
    const value = values[name] ?? token;
    return rtl && value !== '' ? `\u2068${value}\u2069` : value;
  });
}

export function th(message, values) {
  return tr(message, values).replace(/[&<>"']/g, char =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
}

export function institutionLabel(id, english) {
  return data?.names[id]?.[uiLocale]?.name || english;
}

export function institutionAliases(id) {
  return Object.values(data?.names[id] || {}).flatMap(entry => [entry.name, ...(entry.aliases || [])]);
}

export function preferredLocale(preferences, available) {
  for (const preference of preferences) {
    let requested;
    try { requested = new Intl.Locale(preference); } catch { continue; }
    const exact = available.find(code => code.toLowerCase() === requested.baseName.toLowerCase());
    if (exact) return exact;
    const script = requested.maximize().script;
    const match = available.find(code => {
      const candidate = new Intl.Locale(code);
      return candidate.language === requested.language &&
        (!candidate.script || candidate.script === script);
    });
    if (match) return match;
  }
  return null;
}

export function preference(key, value) {
  try {
    if (value !== undefined) localStorage.setItem(key, value);
    else return localStorage.getItem(key);
  } catch { /* storage is optional */ }
  return null;
}

const preferenceKey = 'ecerankings.language';

export function syncLanguageMenu() {
  for (const link of document.querySelectorAll('[data-language-path]')) {
    const url = new URL(link.dataset.languagePath);
    url.search = location.search;
    url.hash = location.hash;
    link.href = url.href;
  }
}

// One action and a dismiss control above the page heading.
export function showOffer(action, focusAfterDismiss) {
  const offer = document.createElement('div');
  offer.className = 'offer';
  const dismiss = document.createElement('button');
  dismiss.type = 'button';
  dismiss.className = 'link';
  dismiss.textContent = tr('Dismiss');
  dismiss.addEventListener('click', () => {
    offer.dispatchEvent(new Event('dismiss'));
    offer.remove();
    focusAfterDismiss.focus();
  });
  offer.append(action, dismiss);
  document.querySelector('main').prepend(offer);
  return offer;
}

// Returns true when navigation will start, so the rankings need not boot twice.
export function setupLanguageMenu({ suggest = true } = {}) {
  const menu = document.querySelector('.language-menu');
  if (!menu) return false;
  const summary = menu.querySelector('summary');
  // The header wraps on narrow screens, so open toward whichever side has room.
  menu.addEventListener('toggle', () => {
    const list = menu.querySelector('.language-menu-list');
    list.classList.remove('align-start');
    if (!menu.open) return;
    const bounds = list.getBoundingClientRect();
    if (rtl ? bounds.right > document.documentElement.clientWidth : bounds.left < 0) {
      list.classList.add('align-start');
    }
  });
  document.addEventListener('click', event => {
    if (!menu.contains(event.target)) menu.open = false;
  });
  menu.addEventListener('focusout', event => {
    if (event.relatedTarget && !menu.contains(event.relatedTarget)) menu.open = false;
  });
  menu.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || !menu.open) return;
    menu.open = false;
    summary.focus();
  });
  const links = [...menu.querySelectorAll('a[hreflang]')];
  for (const link of links) {
    link.dataset.languagePath = link.href;
    link.addEventListener('click', event => {
      if (event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
        preference(preferenceKey, link.hreflang);
      }
    });
  }
  syncLanguageMenu();
  window.addEventListener('hashchange', syncLanguageMenu);
  if (!suggest || uiLocale !== 'en' || location.hash || location.search) return false;

  const saved = preference(preferenceKey);
  const savedLink = links.find(link => link.hreflang === saved);
  if (savedLink) {
    if (savedLink.hreflang === 'en') return false;
    location.replace(savedLink.href);
    return true;
  }

  const match = preferredLocale(navigator.languages || [navigator.language], links.map(link => link.hreflang));
  if (!match || match === 'en' || preference('ecerankings.language.dismissed') === match) return false;
  const suggested = links.find(link => link.hreflang === match);
  const link = suggested.cloneNode(true);
  link.textContent = suggested.dataset.offer;
  link.addEventListener('click', () => preference(preferenceKey, match));
  showOffer(link, summary).addEventListener('dismiss', () => preference('ecerankings.language.dismissed', match));
  return false;
}

if (typeof document !== 'undefined' && document.querySelector('.language-menu[data-static-languages]')) {
  setupLanguageMenu({ suggest: false });
}
