// The resume profile, its history, variants and templates (specs 009, 010, 024).

import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../client'
import type {
  CvAdaptationApplied,
  CvAdaptationDetail,
  CvAdaptation,
  CvCompare,
  CvProfileUsage,
  CvMatches,
  CvOverrides,
  CvProfileDocument,
  CvProfileOut,
  CvProfileVersionRow,
  CvRestorePreview,
  CvVersionDiff,
  CvTemplate,
  CvVacancySkill,
  CvVariantDetail,
  CvVariantOut,
} from '../types'
import { cvKeys, cvTemplateKeys, keys } from './keys'

export function useCvProfile() {
  return useQuery({ queryKey: cvKeys.profile, queryFn: () => api<CvProfileOut>('/cv/profile') })
}

/** Where achievements, wordings and positions are shown (spec 031 §8.1); under `cv`, not `profile`:
 * refetched after the profile or a variant is saved. */
export function useCvProfileUsage() {
  return useQuery({ queryKey: ['cv', 'usage'], queryFn: () => api<CvProfileUsage>('/cv/profile/usage') })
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


/** The variant's tailoring history, newest first (spec 037 §7). */
export function useCvAdaptations(variantId: number) {
  return useQuery({
    queryKey: cvKeys.adaptations(variantId),
    queryFn: () => api<CvAdaptation[]>(`/cv/variants/${variantId}/adaptations`),
  })
}

/** One adaptation with the prompts and the discarded suggestions (spec 037 §7). */
export function useCvAdaptation(id: number | null) {
  return useQuery({
    queryKey: cvKeys.adaptation(id ?? 0),
    queryFn: () => api<CvAdaptationDetail>(`/cv/adaptations/${id}`),
    enabled: id !== null,
  })
}

/** The variant and the result of the accepted suggestions, without saving it (spec 037 §5.1). */
export function useCvAdaptationCompare(id: number | null, accepted: string[]) {
  const params = new URLSearchParams({ accepted: accepted.join(',') })
  return useQuery({
    queryKey: cvKeys.adaptationCompare(id ?? 0, accepted),
    queryFn: () => api<CvCompare>(`/cv/adaptations/${id}/compare?${params}`),
    enabled: id !== null,
    placeholderData: keepPreviousData,
  })
}

export function useGenerateCvAdaptation(variantId: number) {
  const qc = useQueryClient()
  return useMutation({
    meta: { silent: true },
    mutationFn: (commandId: string | null) =>
      api<CvAdaptationDetail>(`/cv/variants/${variantId}/adaptations`, {
        method: 'POST',
        json: { command_id: commandId },
      }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.adaptation(data.id), data)
      qc.invalidateQueries({ queryKey: cvKeys.adaptations(variantId) })
    },
  })
}

/** Writes the accepted suggestions and closes the adaptation (spec 037 §5.2). */
export function useApplyCvAdaptation(variantId: number) {
  const qc = useQueryClient()
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, accepted, baseHash }: { id: number; accepted: string[]; baseHash: string }) =>
      api<CvAdaptationApplied>(`/cv/adaptations/${id}/apply`, {
        method: 'POST',
        json: { accepted, base_hash: baseHash },
      }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.variant(variantId), data.variant)
      qc.setQueryData(cvKeys.adaptation(data.adaptation.id), data.adaptation)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => q.queryKey[1] !== 'adaptation' && q.queryKey[1] !== 'adaptations' })
    },
  })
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

/** Two resumes, or one and its base (spec 032 §3.1): `right = 'base'` — the left one's base. */
export function useCvCompare(left: number | null, right: number | 'base') {
  const params = new URLSearchParams({ left: String(left), right: String(right) })
  return useQuery({
    queryKey: cvKeys.compare(left ?? 0, right),
    queryFn: () => api<CvCompare>(`/cv/compare?${params}`),
    enabled: left !== null && left > 0,
  })
}
