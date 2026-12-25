// EarthSpaceRankings — entry point.
// Boots the shared rankings engine with Earth & Space-specific parameters.

import { initRankingsApp } from '../core/engine.js';
import { setupLanguageMenu, sharedPageAsset } from '../core/localization.js';

setupLanguageMenu({ suggest: false });
initRankingsApp({
  dataPath: sharedPageAsset('data/'),
  bootstrapPath: sharedPageAsset('bootstrap.json'),
  fieldId: 'earth-space',
  exportPrefix: 'earthspacerankings',
  methodologyHref: document.querySelector('link[rel="help"]').href,
  hasSectorFilter: true,
  hasPrerenderedTable: false,
});
