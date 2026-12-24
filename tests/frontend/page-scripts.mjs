// Loads the page's modules into one vm context, so tests can call internal
// functions and replace the ones that draw to the page.
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import * as localization from '../../site/core/localization.js';

const MODULES = ['state', 'data', 'tooltips', 'controls', 'trends', 'details', 'table', 'compare-view', 'engine'];

const pageSource = MODULES.map((name) =>
  readFileSync(new URL(`../../site/core/${name}.js`, import.meta.url), 'utf8')).join('\n');

export function pageContext(globals = {}) {
  const context = vm.createContext({
    console, setTimeout, clearTimeout,
    document: { readyState: 'loading', addEventListener() {} },
    ...localization, syncLanguageMenu() {},
    ...globals,
  });
  vm.runInContext(pageSource
    .replace(/^import [\s\S]*? from '[^']+';$/gm, '')
    .replace(/^export (async function|function|const|let|var)\s+/gm, '$1 '), context);
  return context;
}
