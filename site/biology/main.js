// BiologyRankings — entry point.
// Boots the shared rankings engine with Biology-specific parameters.

import { initRankingsApp } from '../core/engine.js';
import { localizedPage, setupLanguageMenu, sharedPageAsset, uiLocale } from '../core/localization.js';

setupLanguageMenu({ suggest: false });
initRankingsApp({
  dataPath: sharedPageAsset('data/'),
  bootstrapPath: sharedPageAsset('bootstrap.json'),
  unitNamesPath: sharedPageAsset('unit-names.json'),
  fieldId: 'biology',
  exportPrefix: 'biorankings',
  methodologyHref: uiLocale === 'en' ? '../methodology.html' : localizedPage('/methodology.html'),
  hasSectorFilter: false,
  hasPrerenderedTable: false,
});
