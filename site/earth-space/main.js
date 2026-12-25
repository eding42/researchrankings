// EarthSpaceRankings — entry point.
// Boots the shared rankings engine with Earth & Space-specific parameters.

import { initRankingsApp } from '../core/engine.js';
import { localizedPage, setupLanguageMenu, sharedPageAsset, uiLocale } from '../core/localization.js';

setupLanguageMenu({ suggest: false });
initRankingsApp({
  dataPath: sharedPageAsset('data/'),
  bootstrapPath: sharedPageAsset('bootstrap.json'),
  fieldId: 'earth-space',
  exportPrefix: 'earthspacerankings',
  methodologyHref: uiLocale === 'en' ? 'methodology.html' : localizedPage('/earth-space/methodology.html'),
  hasSectorFilter: true,
  hasPrerenderedTable: false,
});
