// Query keys of the API hooks.

import type { CvLibraryQuery, DuplicatesQuery, FeedFilters } from '../types'

export const keys = {
  feed: (filters: FeedFilters) => ['feed', filters] as const,
  vacancy: (id: number) => ['vacancy', id] as const,
  // Under the vacancy's key: whatever refreshes the card refreshes its history.
  revisions: (id: number) => ['vacancy', id, 'revisions'] as const,
  similar: (id: number, threshold?: number) => ['similar', id, threshold] as const,
  duplicates: (id: number, query: DuplicatesQuery) => ['duplicates', id, query] as const,
  sources: ['sources'] as const,
  activeTasks: ['tasks', 'active'] as const,
  runs: (sourceId?: string, limit?: number) => ['runs', sourceId, limit] as const,
  runVacancies: (runId: number) => ['runs', runId, 'vacancies'] as const,
  runFailure: (runId: number) => ['runs', runId, 'failure'] as const,
  defaultTemplate: ['notifications', 'default-template'] as const,
  settings: ['settings'] as const,
  yamlFiles: ['yaml-files'] as const,
  fields: ['fields'] as const,
  facets: (sourceId?: string) => ['facets', sourceId] as const,
  exclusions: (params: object) => ['exclusions', params] as const,
  areas: ['areas'] as const,
  catalog: ['catalog'] as const,
  board: (params: object) => ['board', params] as const,
  candidates: (params: object) => ['board', 'candidates', params] as const,
  compare: (ids: number[]) => ['compare', ...ids] as const,
  skills: ['skills'] as const,
  unknownSkills: ['skills', 'unknown'] as const,
  specializations: ['specializations'] as const,
  companies: ['companies'] as const,
  companyDuplicates: ['companies', 'duplicates'] as const,
  company: (id: number) => ['companies', id] as const,
  unmatchedTitles: ['specializations', 'unmatched'] as const,
  places: ['places'] as const,
  unmatchedLocations: ['places', 'unmatched'] as const,
  today: ['stats', 'today'] as const,
  daily: (start?: string, end?: string) => ['stats', 'daily', start, end] as const,
}



export const cvKeys = {
  profile: ['cv', 'profile'] as const,
  profileVersions: ['cv', 'profile-versions'] as const,
  versionDiff: (id: number) => ['cv', 'profile-version-diff', id] as const,
  restorePreview: (id: number) => ['cv', 'profile-restore-preview', id] as const,
  variants: ['cv', 'variants'] as const,
  variant: (id: number) => ['cv', 'variant', id] as const,
  vacancySkills: (id: number) => ['cv', 'vacancy-skills', id] as const,
  matches: (vacancyId: number) => ['cv', 'matches', vacancyId] as const,
  library: (query: CvLibraryQuery) => ['cv', 'library', query] as const,
  externalCvs: ["cv", "external-cvs"] as const,
  snapshots: ['cv', 'snapshots'] as const,
  snapshot: (id: number) => ['cv', 'snapshot', id] as const,
  files: ['cv', 'files'] as const,
  file: (id: number) => ['cv', 'file', id] as const,
  documents: ['cv', 'documents'] as const,
  document: (id: number) => ['cv', 'document', id] as const,
  compare: (left: number, right: number | 'base') => ['cv', 'compare', left, right] as const,
  snapshotDivergence: (id: number) => ['cv', 'snapshot-divergence', id] as const,
  variantDivergence: (id: number) => ['cv', 'variant-divergence', id] as const,
  adaptations: (variantId: number) => ['cv', 'adaptations', variantId] as const,
  adaptation: (id: number) => ['cv', 'adaptation', id] as const,
  adaptationCompare: (id: number, accepted: string[]) =>
    ['cv', 'adaptation-compare', id, accepted.join(',')] as const,
}



export const cvTemplateKeys = {
  all: ['cv', 'templates'] as const,
}
