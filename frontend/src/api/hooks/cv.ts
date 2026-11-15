// The resume profile, its history, variants and templates (specs 009, 010, 024).

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../client'
import type {
  CvDirectionChange,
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

/** «Сделать основным» / deleting a direction (spec 031 §3.4, §3.6): a dry run tells which variants
 * get rewritten and whose resume would still change; the real one saves the profile and variants. */
export function useDirectionChange() {
  const qc = useQueryClient()
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ action, id, version, dryRun }: { action: 'base' | 'delete'; id: string; version: number; dryRun: boolean }) => {
      const query = `dry_run=${dryRun}&version=${version}`
      const path = action === 'base' ? `/cv/profile/directions/${encodeURIComponent(id)}/base` : `/cv/profile/directions/${encodeURIComponent(id)}`
      return api<CvDirectionChange>(`${path}?${query}`, { method: action === 'base' ? 'POST' : 'DELETE' })
    },
    onSuccess: (data) => {
      if (!data.profile) return
      qc.setQueryData(cvKeys.profile, data.profile)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => q.queryKey[1] !== 'profile' })
    },
  })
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
