import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { notifications } from '@mantine/notifications'

import { api, toQuery } from './client'
import type {
  ApplicationCatalog,
  Area,
  BoardItem,
  Company,
  CompanyDetail,
  CompanyDuplicate,
  CompareOut,
  CvDocumentOrigin,
  CvDocumentOut,
  CvDocumentPatch,
  CvFileOut,
  CvLibraryPage,
  CvLibraryQuery,
  CvMatches,
  CvOverrides,
  CvProfileDocument,
  CvProfileOut,
  CvProfileVersionRow,
  CvRestorePreview,
  CvVersionDiff,
  CvSnapshotDivergence,
  CvSnapshotOut,
  CvVariantDivergence,
  CvTemplate,
  CvVacancySkill,
  CvVariantDetail,
  CvVariantOut,
  DayStats,
  DedupStatus,
  EnqueueResult,
  ExclusionPage,
  Facets,
  FeedFilters,
  FeedPage,
  FieldOut,
  PlaceIn,
  PlacesOut,
  RunOut,
  SettingsDocument,
  SettingsOut,
  SimilarItem,
  SkillEntry,
  SkillsOut,
  SourceOut,
  SpecializationEntry,
  SpecializationsOut,
  TodayStats,
  UnknownSkill,
  UnmatchedLocation,
  UnmatchedTitle,
  VacancyCreate,
  VacancyDetail,
  VacancyItem,
  SavedFilter,
} from './types'

export const keys = {
  feed: (filters: FeedFilters) => ['feed', filters] as const,
  vacancy: (id: number) => ['vacancy', id] as const,
  similar: (id: number, threshold?: number) => ['similar', id, threshold] as const,
  sources: ['sources'] as const,
  runs: (sourceId?: string, limit?: number) => ['runs', sourceId, limit] as const,
  settings: ['settings'] as const,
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

export function useFeed(filters: FeedFilters, enabled = true) {
  return useInfiniteQuery({
    enabled,
    queryKey: keys.feed(filters),
    queryFn: ({ pageParam }) =>
      api<FeedPage>(`/vacancies${toQuery({ ...filters, cursor: pageParam, limit: 30 })}`),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
}

/** `sourceId`: pending groups count only those with vacancies of this source (spec 004 §4). */
export function useDedupStatus(sourceId?: string) {
  return useQuery({
    queryKey: ['dedup-status', sourceId ?? null],
    queryFn: () => api<DedupStatus>(`/dedup/status${toQuery({ source_id: sourceId })}`),
    refetchInterval: 30_000,
  })
}

export function useVacancy(id: number) {
  return useQuery({ queryKey: keys.vacancy(id), queryFn: () => api<VacancyDetail>(`/vacancies/${id}`) })
}

export function useSimilar(id: number, threshold?: number) {
  return useQuery({
    queryKey: keys.similar(id, threshold),
    queryFn: () => api<SimilarItem[]>(`/vacancies/${id}/similar${toQuery({ threshold })}`),
  })
}

/** Vacancies of both sides' positions and the merge of their metadata (spec 006 §4). */
export function useCompare(ids: number[]) {
  return useQuery({
    queryKey: keys.compare(ids),
    queryFn: () => api<CompareOut>(`/compare${toQuery({ ids })}`),
    enabled: ids.length >= 2,
  })
}

export function useSources() {
  return useQuery({
    queryKey: keys.sources,
    queryFn: () => api<SourceOut[]>('/sources'),
    // Poll while something is running so statuses and counters update by themselves.
    refetchInterval: (query) => (query.state.data?.some((s) => s.running) ? 3000 : 30000),
  })
}

export function useRuns(sourceId?: string, poll = false, limit = 100) {
  return useQuery({
    queryKey: keys.runs(sourceId, limit),
    queryFn: () => api<RunOut[]>(`/runs${toQuery({ source_id: sourceId, limit })}`),
    refetchInterval: poll ? 3000 : false,
  })
}

export function useSettings() {
  // Always fresh on open: the file may have been edited by hand or in another tab.
  return useQuery({ queryKey: keys.settings, queryFn: () => api<SettingsOut>('/settings'), staleTime: 0, refetchOnMount: 'always' })
}

export function useFields() {
  return useQuery({ queryKey: keys.fields, queryFn: () => api<FieldOut[]>('/metadata/fields'), staleTime: Infinity })
}

export function useFacets(sourceId?: string) {
  return useQuery({
    queryKey: keys.facets(sourceId),
    queryFn: () => api<Facets>(`/metadata/facets${toQuery({ source_id: sourceId })}`),
    staleTime: 60_000,
  })
}

export function useExclusions(params: { q?: string; source_id?: string; offset: number; limit: number }) {
  return useQuery({
    queryKey: keys.exclusions(params),
    queryFn: () => api<ExclusionPage>(`/exclusions${toQuery(params)}`),
  })
}

export function useAreas(enabled: boolean) {
  return useQuery({ queryKey: keys.areas, queryFn: () => api<Area[]>('/hh/areas'), enabled, staleTime: Infinity })
}

/** Invalidate everything that shows vacancies after a change. */
export function useInvalidateVacancies() {
  const qc = useQueryClient()
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ['feed'] }),
      qc.invalidateQueries({ queryKey: ['vacancy'] }),
      qc.invalidateQueries({ queryKey: ['similar'] }),
      qc.invalidateQueries({ queryKey: keys.sources }),
      qc.invalidateQueries({ queryKey: ['facets'] }),
      qc.invalidateQueries({ queryKey: ['exclusions'] }),
      qc.invalidateQueries({ queryKey: ['dedup-status'] }),
      qc.invalidateQueries({ queryKey: ['compare'] }),
      qc.invalidateQueries({ queryKey: ['stats'] }),
      // Matches use the position's skills (spec 011 §6.6): a metadata edit or a link changes them.
      qc.invalidateQueries({ queryKey: ['cv', 'matches'] }),
      qc.invalidateQueries({ queryKey: ['cv', 'vacancy-skills'] }),
    ])
}

/** Today's progress and the deadline policy (spec 014 §4); polled so the day rolls over. */
export function useToday() {
  return useQuery({ queryKey: keys.today, queryFn: () => api<TodayStats>('/stats/today'), refetchInterval: 60_000 })
}

export function useDailyStats(start?: string, end?: string) {
  return useQuery({ queryKey: keys.daily(start, end), queryFn: () => api<DayStats[]>(`/stats/daily${toQuery({ start, end })}`) })
}

export function useCatalog() {
  return useQuery({ queryKey: keys.catalog, queryFn: () => api<ApplicationCatalog>('/applications/catalog'), staleTime: Infinity })
}

export function useBoard(params: { source_id?: string; priority?: number[]; q?: string }) {
  return useQuery({ queryKey: keys.board(params), queryFn: () => api<BoardItem[]>(`/applications${toQuery(params)}`) })
}

export function useBoardCandidates(params: { source_id?: string; priority?: number[]; q?: string }) {
  return useQuery({
    queryKey: keys.candidates(params),
    queryFn: () => api<VacancyItem[]>(`/applications/candidates${toQuery(params)}`),
  })
}

/** Any change of a vacancy's application / priority / notes: refresh everything that shows it. */
export function useApplicationMutation() {
  const invalidate = useInvalidateVacancies()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ path, method, json, body }: { path: string; method: string; json?: unknown; body?: FormData }) =>
      api<unknown>(path, { method, json, body }),
    onSuccess: () =>
      Promise.all([invalidate(), qc.invalidateQueries({ queryKey: ['board'] }), qc.invalidateQueries({ queryKey: ['cv'] })]),
  })
}

export function useCreateVacancy() {
  const invalidate = useInvalidateVacancies()
  return useMutation({
    mutationFn: (body: VacancyCreate) => api<VacancyDetail>('/vacancies', { method: 'POST', json: body }),
    onSuccess: invalidate,
  })
}

export function useSetHidden() {
  const invalidate = useInvalidateVacancies()
  return useMutation({
    // Notes go in the same request when hiding with edited notes (spec §8.1).
    mutationFn: ({ id, hidden, notes }: { id: number; hidden: boolean; notes?: string }) =>
      api<VacancyDetail>(`/vacancies/${id}`, { method: 'PATCH', json: notes === undefined ? { hidden } : { hidden, notes } }),
    onSuccess: invalidate,
  })
}

/** Delete one vacancy (spec §5.4); `exclude: false` — «Не исключать». */
export function useDeleteVacancy() {
  const invalidate = useInvalidateVacancies()
  return useMutation({
    mutationFn: ({ id, exclude }: { id: number; exclude: boolean; manual: boolean }) =>
      api<void>(`/vacancies/${id}?exclude=${exclude}`, { method: 'DELETE' }),
    onSuccess: (_, { exclude, manual }) => {
      notifications.show({ message: exclude && !manual ? 'Вакансия удалена и добавлена в список исключённых' : 'Вакансия удалена' })
      invalidate()
    },
  })
}

/** The new order of `sources` in settings.yaml, dragged on the sources page (spec §8.1, §8.4). */
export function useReorderSources() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (ids: string[]) => api<void>('/sources/order', { method: 'PUT', json: { ids } }),
    onMutate: (ids) => {
      // Show the new order at once; `manual` stays first, sources not in the list keep their places.
      const rank = (s: SourceOut) => (s.platform === 'manual' ? -1 : ids.includes(s.id) ? ids.indexOf(s.id) : ids.length)
      qc.setQueryData<SourceOut[]>(keys.sources, (old) => old && [...old].sort((a, b) => rank(a) - rank(b)))
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: keys.sources })
      qc.invalidateQueries({ queryKey: keys.settings })
    },
  })
}

export function useRunSources() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (sourceIds?: string[]) =>
      sourceIds?.length === 1
        ? api<EnqueueResult>(`/sources/${sourceIds[0]}/runs`, { method: 'POST' })
        : api<EnqueueResult>('/runs', { method: 'POST', json: { source_ids: sourceIds ?? null } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.sources })
      qc.invalidateQueries({ queryKey: ['runs'] })
    },
  })
}

export function useSaveSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: ({ document: SettingsDocument; recalculate_deadline?: boolean } | { text: string }) & { version: string }) =>
      'text' in payload
        ? api<SettingsOut>('/settings/raw', { method: 'PUT', json: payload })
        : api<SettingsOut>('/settings', { method: 'PUT', json: payload }),
    onSuccess: (data) => {
      qc.setQueryData(keys.settings, data)
      qc.invalidateQueries({ queryKey: keys.sources })
      qc.invalidateQueries({ queryKey: ['stats'] })
    },
  })
}

export function useMarkSeen() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (feedKey: string) => api<void>(`/feeds/${encodeURIComponent(feedKey)}/seen`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.sources }),
  })
}

/** The skills registry (spec 007); polled while vacancies are being re-extracted. */
export function useSkills() {
  return useQuery({
    queryKey: keys.skills,
    queryFn: () => api<SkillsOut>('/skills'),
    refetchInterval: (q) => ((q.state.data?.stale ?? 0) > 0 ? 3000 : false),
  })
}

export function useUnknownSkills() {
  return useQuery({ queryKey: keys.unknownSkills, queryFn: () => api<UnknownSkill[]>('/skills/unknown') })
}

export type SkillEdit =
  | { op: 'add'; skill: SkillEntry }
  | { op: 'update'; name: string; skill: SkillEntry }
  | { op: 'delete'; name: string }

/** The whole category list; `renames` {old: new | null} follows in the skills (spec 007 §4). */
/** Every edit is saved to skills.yaml at once; vacancies are re-extracted in the background. */
export function useEditSkill() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (edit: SkillEdit) => {
      const version = qc.getQueryData<SkillsOut>(keys.skills)?.version
      switch (edit.op) {
        case 'add':
          return api<SkillsOut>('/skills', { method: 'POST', json: { skill: edit.skill, version } })
        case 'update':
          return api<SkillsOut>(`/skills/${encodeURIComponent(edit.name)}`, { method: 'PUT', json: { skill: edit.skill, version } })
        case 'delete':
          return api<SkillsOut>(`/skills/${encodeURIComponent(edit.name)}${toQuery({ version })}`, { method: 'DELETE' })
      }
    },
    onSuccess: (data) => {
      qc.setQueryData(keys.skills, data)
      qc.invalidateQueries({ queryKey: keys.unknownSkills })
    },
  })
}

/** The company registry (spec 021). */
export function useCompanies(enabled = true) {
  return useQuery({ queryKey: keys.companies, queryFn: () => api<Company[]>('/companies'), enabled })
}

export function useCompanyDuplicates() {
  return useQuery({ queryKey: keys.companyDuplicates, queryFn: () => api<CompanyDuplicate[]>('/companies/duplicates') })
}

export function useCompany(id: number | null) {
  return useQuery({
    enabled: id !== null,
    queryKey: keys.company(id ?? 0),
    queryFn: () => api<CompanyDetail>(`/companies/${id}`),
  })
}

export type CompanyEdit =
  | { op: 'patch'; id: number; name?: string; notes?: string }
  | { op: 'merge'; id: number; from_id: number }
  | { op: 'split'; name_id: number }
  | { op: 'distinct'; a_id: number; b_id: number }

/** Every registry edit changes how vacancies show their company: feeds, cards, the board, facets. */
export function useEditCompany() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (edit: CompanyEdit): Promise<CompanyDetail | null> => {
      switch (edit.op) {
        case 'patch':
          return api<CompanyDetail>(`/companies/${edit.id}`, { method: 'PATCH', json: { name: edit.name, notes: edit.notes } })
        case 'merge':
          return api<CompanyDetail>(`/companies/${edit.id}/merge`, { method: 'POST', json: { from_id: edit.from_id } })
        case 'split':
          return api<CompanyDetail>(`/companies/names/${edit.name_id}/split`, { method: 'POST' })
        case 'distinct':
          return api<null>('/companies/distinct', { method: 'POST', json: { a_id: edit.a_id, b_id: edit.b_id } })
      }
    },
    onSuccess: () =>
      Promise.all(
        ['companies', 'vacancy', 'feed', 'board', 'facets'].map((k) => qc.invalidateQueries({ queryKey: [k] })),
      ),
  })
}

/** The specializations registry (spec 013); polled while vacancies are being re-extracted. */
export function useSpecializations() {
  return useQuery({
    queryKey: keys.specializations,
    queryFn: () => api<SpecializationsOut>('/specializations'),
    refetchInterval: (q) => ((q.state.data?.stale ?? 0) > 0 ? 3000 : false),
  })
}

export function useUnmatchedTitles() {
  return useQuery({ queryKey: keys.unmatchedTitles, queryFn: () => api<UnmatchedTitle[]>('/specializations/unmatched') })
}

export type SpecializationEdit =
  | { op: 'add'; specialization: SpecializationEntry }
  | { op: 'update'; name: string; specialization: SpecializationEntry }
  | { op: 'delete'; name: string }

/** Every edit is saved to specializations.yaml at once; vacancies are re-extracted in the background. */
export function useEditSpecialization() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (edit: SpecializationEdit) => {
      const version = qc.getQueryData<SpecializationsOut>(keys.specializations)?.version
      const path = (name: string) => `/specializations/${encodeURIComponent(name)}`
      switch (edit.op) {
        case 'add':
          return api<SpecializationsOut>('/specializations', { method: 'POST', json: { specialization: edit.specialization, version } })
        case 'update':
          return api<SpecializationsOut>(path(edit.name), { method: 'PUT', json: { specialization: edit.specialization, version } })
        case 'delete':
          return api<SpecializationsOut>(`${path(edit.name)}${toQuery({ version })}`, { method: 'DELETE' })
      }
    },
    onSuccess: (data) => {
      qc.setQueryData(keys.specializations, data)
      qc.invalidateQueries({ queryKey: keys.unmatchedTitles })
      qc.invalidateQueries({ queryKey: keys.fields }) // the field's suggestions
    },
  })
}

/** The places registry (spec 022); polled while vacancies are being re-extracted. */
export function usePlaces() {
  return useQuery({
    queryKey: keys.places,
    queryFn: () => api<PlacesOut>('/places'),
    refetchInterval: (q) => ((q.state.data?.stale ?? 0) > 0 ? 3000 : false),
    staleTime: 60_000,
  })
}

export function useUnmatchedLocations() {
  return useQuery({ queryKey: keys.unmatchedLocations, queryFn: () => api<UnmatchedLocation[]>('/places/unmatched') })
}

export type PlaceEdit =
  | { op: 'add'; place: PlaceIn }
  | { op: 'update'; name: string; place: PlaceIn }
  | { op: 'delete'; name: string }
  | { op: 'synonym'; name: string; synonym: string }
  | { op: 'ignore'; text: string }
  | { op: 'set-ignore'; ignore: string[] }

/** Every edit is saved to places.yaml at once; vacancies are re-extracted in the background. */
export function useEditPlaces() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (edit: PlaceEdit) => {
      const version = qc.getQueryData<PlacesOut>(keys.places)?.version
      const path = (name: string) => `/places/${encodeURIComponent(name)}`
      switch (edit.op) {
        case 'add':
          return api<PlacesOut>('/places', { method: 'POST', json: { place: edit.place, version } })
        case 'update':
          return api<PlacesOut>(path(edit.name), { method: 'PUT', json: { place: edit.place, version } })
        case 'delete':
          return api<PlacesOut>(`${path(edit.name)}${toQuery({ version })}`, { method: 'DELETE' })
        case 'synonym':
          return api<PlacesOut>(`${path(edit.name)}/synonyms`, { method: 'POST', json: { synonym: edit.synonym, version } })
        case 'ignore':
          return api<PlacesOut>('/places/ignore', { method: 'POST', json: { text: edit.text, version } })
        case 'set-ignore':
          return api<PlacesOut>('/places/ignore', { method: 'PUT', json: { ignore: edit.ignore, version } })
      }
    },
    onSuccess: (data) => {
      qc.setQueryData(keys.places, data)
      qc.invalidateQueries({ queryKey: keys.unmatchedLocations })
      qc.invalidateQueries({ queryKey: keys.fields }) // the field's suggestions
    },
  })
}


// --- resumes (spec 009) --------------------------------------------------------------------------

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
  snapshots: ['cv', 'snapshots'] as const,
  snapshot: (id: number) => ['cv', 'snapshot', id] as const,
  files: ['cv', 'files'] as const,
  file: (id: number) => ['cv', 'file', id] as const,
  documents: ['cv', 'documents'] as const,
  document: (id: number) => ['cv', 'document', id] as const,
  snapshotDivergence: (id: number) => ['cv', 'snapshot-divergence', id] as const,
  variantDivergence: (id: number) => ['cv', 'variant-divergence', id] as const,
}

export function useCvProfile() {
  return useQuery({ queryKey: cvKeys.profile, queryFn: () => api<CvProfileOut>('/cv/profile') })
}

/** Variants resolve against the profile: they are refetched after a save. */
export function useSaveCvProfile() {
  const qc = useQueryClient()
  return useMutation({
    meta: { silent: true },
    mutationFn: (body: { document: CvProfileDocument; version: number | null }) =>
      api<CvProfileOut>('/cv/profile', { method: 'PUT', json: body }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.profile, data)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => q.queryKey[1] !== 'profile' })
    },
  })
}

// --- the profile's history (spec 024) ---

export function useCvProfileVersions() {
  return useQuery({ queryKey: cvKeys.profileVersions, queryFn: () => api<CvProfileVersionRow[]>('/cv/profile/versions') })
}

export function useCvVersionDiff(id: number) {
  return useQuery({ queryKey: cvKeys.versionDiff(id), queryFn: () => api<CvVersionDiff>(`/cv/profile/versions/${id}/diff`) })
}

export function useCvRestorePreview(id: number) {
  return useQuery({ queryKey: cvKeys.restorePreview(id), queryFn: () => api<CvRestorePreview>(`/cv/profile/versions/${id}/restore-preview`), gcTime: 0 })
}

export function useRestoreCvVersion() {
  const qc = useQueryClient()
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: number; version: number | null }) =>
      api<CvProfileOut>(`/cv/profile/versions/${id}/restore`, { method: 'POST', json: { version } }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.profile, data)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => q.queryKey[1] !== 'profile' })
    },
  })
}

export function useCvVariants() {
  return useQuery({ queryKey: cvKeys.variants, queryFn: () => api<CvVariantOut[]>('/cv/variants') })
}

export function useCvVariant(id: number) {
  return useQuery({ queryKey: cvKeys.variant(id), queryFn: () => api<CvVariantDetail>(`/cv/variants/${id}`) })
}

export function useCvVacancySkills(id: number, enabled: boolean) {
  return useQuery({
    queryKey: cvKeys.vacancySkills(id),
    queryFn: () => api<CvVacancySkill[]>(`/cv/variants/${id}/vacancy-skills`),
    enabled,
  })
}

/** Under `cv`: refetched after a variant or the profile is saved (spec 011 §6.6). */
export function useCvMatches(vacancyId: number | undefined, enabled = true) {
  return useQuery({
    queryKey: cvKeys.matches(vacancyId ?? 0),
    queryFn: () => api<CvMatches>(`/vacancies/${vacancyId}/cv-matches`),
    enabled: enabled && vacancyId !== undefined,
  })
}

export function useCreateCvVariant() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { name: string; parent_id?: number | null; vacancy_id?: number | null; overrides?: CvOverrides }) =>
      api<CvVariantDetail>('/cv/variants', { method: 'POST', json: body }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.variant(data.id), data)
      qc.invalidateQueries({ queryKey: cvKeys.variants })
      if (data.vacancy) qc.invalidateQueries({ queryKey: keys.vacancy(data.vacancy.id) })
    },
  })
}

export type CvVariantPatch = {
  name?: string
  parent_id?: number | null
  vacancy_id?: number | null
  overrides?: CvOverrides
  detach?: boolean
}

/** Children resolve through the variant: every variant is refetched after a change. */
export function usePatchCvVariant(id: number) {
  const qc = useQueryClient()
  const mutationKey = ['cv', 'patch-variant', id]
  return useMutation({
    mutationKey,
    // One at a time, in order: each PATCH carries the whole overrides, so a late answer to an
    // earlier one must not undo a later edit.
    scope: { id: `cv-variant-${id}` },
    mutationFn: (patch: CvVariantPatch) => api<CvVariantDetail>(`/cv/variants/${id}`, { method: 'PATCH', json: patch }),
    onSuccess: (data) => {
      // Another edit is queued: its answer comes next; this one would roll its fields back.
      if (qc.isMutating({ mutationKey }) <= 1) qc.setQueryData(cvKeys.variant(id), data)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => !(q.queryKey[1] === 'variant' && q.queryKey[2] === id) && q.queryKey[1] !== 'profile' })
    },
    onError: () => qc.invalidateQueries({ queryKey: cvKeys.variant(id) }),
  })
}

/** Changes the variant's own overrides on top of the latest ones, even unsaved: the cache takes
 * the change at once, so a second edit before the first is saved keeps both. */
export function useSetCvOverrides(id: number) {
  const qc = useQueryClient()
  const patch = usePatchCvVariant(id)
  return (change: (own: CvOverrides) => CvOverrides) => {
    const current = qc.getQueryData<CvVariantDetail>(cvKeys.variant(id))
    if (!current) return
    const own = change(current.own)
    qc.setQueryData(cvKeys.variant(id), { ...current, own })
    patch.mutate({ overrides: own })
  }
}

export function useDeleteCvVariant() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api<void>(`/cv/variants/${id}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['cv'] }),
  })
}

// --- resume templates (spec 010 §3) --------------------------------------------------------------

export const cvTemplateKeys = {
  all: ['cv', 'templates'] as const,
}

export function useCvTemplates() {
  return useQuery({ queryKey: cvTemplateKeys.all, queryFn: () => api<CvTemplate[]>('/cv/templates') })
}

export function useCreateCvTemplate() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { name: string; copy_from: string }) =>
      api<CvTemplate>('/cv/templates', { method: 'POST', json: body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: cvTemplateKeys.all }),
  })
}

/** Variants built with the template change too: everything of resumes is refetched. */
export function useSaveCvTemplate() {
  const qc = useQueryClient()
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, ...body }: { id: string; name?: string; body?: string }) =>
      api<CvTemplate>(`/cv/templates/${id}`, { method: 'PUT', json: body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => q.queryKey[1] !== 'profile' }),
  })
}

export function useDeleteCvTemplate() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api<void>(`/cv/templates/${id}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['cv'] }),
  })
}

export function useImportCv() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (data: unknown) => api<void>('/cv/import', { method: 'POST', json: data }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['cv'] }),
  })
}

// --- The resume library (spec 016) ---

export function useCvLibrary(query: CvLibraryQuery) {
  return useQuery({
    queryKey: cvKeys.library(query),
    queryFn: () => api<CvLibraryPage>(`/cv/library${toQuery({ ...query })}`),
    placeholderData: keepPreviousData,
  })
}

export function useCvSnapshots(enabled = true) {
  return useQuery({ queryKey: cvKeys.snapshots, queryFn: () => api<CvSnapshotOut[]>('/cv/snapshots'), enabled })
}

export function useCvSnapshot(id: number) {
  return useQuery({ queryKey: cvKeys.snapshot(id), queryFn: () => api<CvSnapshotOut>(`/cv/snapshots/${id}`) })
}

export function useRenameCvSnapshot(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (name: string) => api<CvSnapshotOut>(`/cv/snapshots/${id}`, { method: 'PATCH', json: { name } }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.snapshot(id), data)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => q.queryKey[1] !== 'snapshot' })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

export function useDeleteCvSnapshot() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api<void>(`/cv/snapshots/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['cv'] })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

export function useCvFiles(enabled = true) {
  return useQuery({ queryKey: cvKeys.files, queryFn: () => api<CvFileOut[]>('/cv/files'), enabled })
}

export function useCvFile(id: number) {
  return useQuery({ queryKey: cvKeys.file(id), queryFn: () => api<CvFileOut>(`/cv/files/${id}`) })
}

export function useUploadCvFile() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: FormData) => api<CvFileOut>('/cv/files', { method: 'POST', body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['cv'] }),
  })
}

export type CvFilePatch = { name?: string; lang?: string | null; level?: string | null; note?: string }

export function usePatchCvFile(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (patch: CvFilePatch) => api<CvFileOut>(`/cv/files/${id}`, { method: 'PATCH', json: patch }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.file(id), data)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => q.queryKey[1] !== 'file' })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

export function useDeleteCvFile() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api<void>(`/cv/files/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['cv'] })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

export function useCopyCvVariant() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number; name?: string; parent_id?: number | null; vacancy_id?: number | null }) =>
      api<CvVariantDetail>(`/cv/variants/${id}/copy`, { method: 'POST', json: body }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.variant(data.id), data)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => !(q.queryKey[1] === 'variant' && q.queryKey[2] === data.id) })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

export function useImportCvArchive() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (file: File) => {
      const body = new FormData()
      body.append('archive', file)
      return api<void>('/cv/import-archive', { method: 'POST', body })
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['cv'] }),
  })
}

// --- Profile versions, snapshot copies and children (spec 017) ---

export function useSnapshotDivergence(id: number, enabled = true) {
  return useQuery({
    queryKey: cvKeys.snapshotDivergence(id),
    queryFn: () => api<CvSnapshotDivergence>(`/cv/snapshots/${id}/divergence`),
    enabled,
  })
}

/** Under `cv`: refetched after the profile or the variant is saved. */
export function useVariantDivergence(id: number, enabled = true) {
  return useQuery({
    queryKey: cvKeys.variantDivergence(id),
    queryFn: () => api<CvVariantDivergence>(`/cv/variants/${id}/divergence`),
    enabled,
  })
}

export function useCopyCvSnapshot() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, child, ...body }: { id: number; child: boolean; name?: string; vacancy_id?: number | null; base: 'snapshot' | 'current' }) =>
      api<CvVariantDetail>(`/cv/snapshots/${id}/${child ? 'children' : 'copy'}`, { method: 'POST', json: body }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.variant(data.id), data)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => !(q.queryKey[1] === 'variant' && q.queryKey[2] === data.id) })
    },
  })
}

export function useRebaseCvVariant() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api<CvVariantDetail>(`/cv/variants/${id}/rebase`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['cv'] }),
  })
}

// --- TeX documents (spec 020) ---

/** For the application dialog and «Ранжировать по»: without texts. */
export function useCvDocuments(enabled = true) {
  return useQuery({ queryKey: cvKeys.documents, queryFn: () => api<CvDocumentOut[]>('/cv/documents'), enabled })
}

export function useCvDocument(id: number) {
  return useQuery({ queryKey: cvKeys.document(id), queryFn: () => api<CvDocumentOut>(`/cv/documents/${id}`) })
}

function useDocumentSaved() {
  const qc = useQueryClient()
  return (data: CvDocumentOut) => {
    qc.setQueryData(cvKeys.document(data.id), data)
    qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => !(q.queryKey[1] === 'document' && q.queryKey[2] === data.id) && q.queryKey[1] !== 'profile' })
    qc.invalidateQueries({ queryKey: ['vacancy'] })
  }
}

export function useCreateCvDocument() {
  const saved = useDocumentSaved()
  return useMutation({
    mutationFn: (body: { origin: CvDocumentOrigin; source_id?: number; name?: string; vacancy_id?: number | null }) =>
      api<CvDocumentOut>('/cv/documents', { method: 'POST', json: body }),
    onSuccess: saved,
  })
}

export function useUploadCvDocument() {
  const saved = useDocumentSaved()
  return useMutation({
    mutationFn: (file: File) => {
      const body = new FormData()
      body.append('file', file)
      return api<CvDocumentOut>('/cv/documents/upload', { method: 'POST', body })
    },
    onSuccess: saved,
  })
}

/** The text; a stale `version` (edited in another tab) — 409. */
export function useSaveCvDocument(id: number) {
  const saved = useDocumentSaved()
  return useMutation({
    meta: { silent: true },
    mutationFn: (body: { body: string; version: number }) =>
      api<CvDocumentOut>(`/cv/documents/${id}`, { method: 'PUT', json: body }),
    onSuccess: saved,
  })
}

export function usePatchCvDocument(id: number) {
  const saved = useDocumentSaved()
  return useMutation({
    mutationFn: (patch: CvDocumentPatch) => api<CvDocumentOut>(`/cv/documents/${id}`, { method: 'PATCH', json: patch }),
    onSuccess: saved,
  })
}

export function useDeleteCvDocument() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api<void>(`/cv/documents/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['cv'] })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

// --- saved filter sets (spec 001 §8.2, B58) ------------------------------------------------------

export function useSavedFilters() {
  return useQuery({ queryKey: ['saved-filters'], queryFn: () => api<SavedFilter[]>('/saved-filters') })
}

export function useSavedFilterMutation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, method, json }: { id?: number; method: 'POST' | 'PATCH' | 'DELETE'; json?: { name?: string; query?: string } }) =>
      api<SavedFilter | undefined>(id === undefined ? '/saved-filters' : `/saved-filters/${id}`, { method, json }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['saved-filters'] }),
  })
}
