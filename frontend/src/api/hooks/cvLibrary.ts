// The resume library, snapshots, files, TeX documents (specs 016, 017, 020).

import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, toQuery } from '../client'
import type {
  CvDocumentOrigin,
  CvDocumentOut,
  CvDocumentPatch,
  CvFileOut,
  CvLibraryPage,
  CvLibraryQuery,
  CvSnapshotDivergence,
  CvSnapshotOut,
  CvSnapshotTaken,
  CvVariantDivergence,
  CvVariantDetail,
  ExternalCvOut,
} from '../types'
import { cvKeys } from './keys'

export function useCvLibrary(query: CvLibraryQuery) {
  return useQuery({
    queryKey: cvKeys.library(query),
    queryFn: () => api<CvLibraryPage>(`/cv/library${toQuery({ ...query })}`),
    placeholderData: keepPreviousData,
  })
}

export function useExternalCvs({ platform=undefined, enabled=true }: {platform?: string; enabled?: boolean}) {
  return useQuery({
    queryKey: [cvKeys.externalCvs, platform],
    queryFn: () => api<ExternalCvOut[]>(`/cv/external${toQuery({ platform })}`),
    enabled: enabled,
  })
}

export function useCreateExternalCv() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (data: Partial<ExternalCvOut>) =>
      api<ExternalCvOut>('/cv/external', { method: 'POST', json: data }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.externalCv(data.id), data)
      qc.invalidateQueries({ queryKey: cvKeys.externalCvs })
    },
  })
}

export type ExternalCvPatch = { name?: string; link?: string; variant_id?: number | null; snapshot_id?: number | null }

export function usePatchExternalCv(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (patch: ExternalCvPatch) => api<ExternalCvOut>(`/cv/external/${id}`, { method: 'PATCH', json: patch }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.externalCv(id), data)
      qc.invalidateQueries({ queryKey: cvKeys.externalCvs })
    },
  })
}

export function useDeleteExternalCv() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) =>
      api<void>(`/cv/external/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: cvKeys.externalCvs })
    },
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

export type CvFilePatch = { name?: string; lang?: string | null; note?: string }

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

/** A heir of a variant: the parent is the variant, no own overrides (spec 016 §7). */
export function useCreateCvVariantChild() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number; name?: string; vacancy_id?: number | null }) =>
      api<CvVariantDetail>(`/cv/variants/${id}/children`, { method: 'POST', json: body }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.variant(data.id), data)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => !(q.queryKey[1] === 'variant' && q.queryKey[2] === data.id) })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

/** «Сделать снимок» of a variant or a TeX document without an application (spec 016 §3.2). */
export function useTakeCvSnapshot() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      kind,
      id,
      name,
      allow_single_language = false,
    }: {
      kind: 'variant' | 'document'
      id: number
      name: string
      /** The second language did not build; make a one-language snapshot (spec 033 §6.3). */
      allow_single_language?: boolean
    }) =>
      api<CvSnapshotTaken>(`/cv/${kind === 'variant' ? 'variants' : 'documents'}/${id}/snapshot`, {
        method: 'POST',
        json: { name, allow_single_language },
      }),
    onSuccess: (data) => {
      qc.setQueryData(cvKeys.snapshot(data.snapshot.id), data.snapshot)
      qc.invalidateQueries({ queryKey: ['cv'], predicate: (q) => q.queryKey[1] !== 'snapshot' })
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
