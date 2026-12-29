// Skills, companies, specializations, places.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, toQuery } from '../client'
import type {
  Company,
  CompanyDetail,
  CompanyDuplicate,
  PlaceIn,
  PlacesOut,
  SkillEntry,
  SkillsOut,
  SpecializationEntry,
  SpecializationsOut,
  UnknownSkill,
  UnmatchedLocation,
  UnmatchedTitle,
} from '../types'
import { keys } from './keys'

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
export function useSpecializations(enabled = true) {
  return useQuery({
    enabled,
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
