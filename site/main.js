// ResearchRankings — entry point.
// Boots the shared rankings engine with ECE-specific parameters.

import { initRankingsApp } from './core/engine.js';
import { localizedPage, setupLanguageMenu } from './core/localization.js';

const relativeToSite = path => new URL(path, import.meta.url).href;

if (!setupLanguageMenu()) initRankingsApp({
  fieldId: 'ece',
  exportPrefix: 'ecerankings',
  dataPath: relativeToSite('data/'),
  bootstrapPath: relativeToSite('bootstrap.json'),
  unitNamesPath: relativeToSite('unit-names.json'),
  methodologyHref: localizedPage('/methodology.html'),
  hasSectorFilter: false,
  hasPrerenderedTable: true,
  facultyDataPath: relativeToSite('faculty/current.json'),
});
