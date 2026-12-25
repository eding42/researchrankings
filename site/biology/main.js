// BiologyRankings — entry point.
// Boots the shared rankings engine with Biology-specific parameters.

import { initRankingsApp } from '../core/engine.js';
import { setupLanguageMenu, sharedPageAsset } from '../core/localization.js';

setupLanguageMenu({ suggest: false });
initRankingsApp({
  dataPath: sharedPageAsset('data/'),
  bootstrapPath: sharedPageAsset('bootstrap.json'),
  unitNamesPath: sharedPageAsset('unit-names.json'),
  fieldId: 'biology',
  exportPrefix: 'biorankings',
  methodologyHref: document.querySelector('link[rel="help"]').href,
  hasSectorFilter: false,
  hasPrerenderedTable: false,
});
