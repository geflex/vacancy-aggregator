// The resume library, TeX documents, divergence, profile versions (016, 017, 020, 024).

import type { CvPurpose, CvVariantRef, CvVersionRef } from './cv'

export type CvLibraryKind = 'variant' | 'document' | 'snapshot' | 'file'

export interface CvLibraryApplication {
  vacancy_id: number
  title: string
  company: string | null
  stage: string
  outcome: string | null
  applied_at: string
}


export interface LibraryAttachedExternalCv {
  id: number
  platform: string
  name: string
}

export interface CvLibraryItem extends CvPurpose {
  key: string // "v:1", "d:1", "s:1", "f:1"
  kind: CvLibraryKind
  id: number
  name: string
  lang: string | null
  parent_key: string | null
  base: string | null
  vacancy: { id: number; title: string; company: string | null } | null
  applications: CvLibraryApplication[] // the most recent ones
  applications_count: number
  advanced_count: number
  offer_count: number
  last_applied_at: string | null
  created_at: string
  updated_at: string
  errors: number
  warnings: number
  file: { name: string; size: number; content_type: string } | null
  snapshots_count: number
  matched: boolean // false: only an ancestor of a matching one (tree)
  origin: string | null
  build_failed: boolean // a TeX document that does not build (spec 020 §7)
  build_pages: number | null
  edits: number // a variant's own edits and their summary (spec 009 §4.5)
  edits_summary: string[]
  external_cvs: LibraryAttachedExternalCv[]
}

export interface CvLibraryQuery {
  q?: string
  kinds?: CvLibraryKind[]
  langs?: string[]
  base_id?: number | null
  applied?: boolean | null
  stages?: string[]
  outcomes?: string[]
  date_field?: 'applied' | 'updated'
  date_from?: string | null
  date_to?: string | null
  errors?: boolean
  build_errors?: boolean // spec 020 §7
  sort?: 'updated' | 'applied' | 'name' | 'applications'
  order?: 'asc' | 'desc'
  view?: 'tree' | 'list'
  page?: number
}

export interface CvLibraryPage {
  items: CvLibraryItem[]
  matched: number
  total: number
  page: number
  pages: number
}

export interface CvSnapshotAlt {
  lang: string
  pdf_name: string
  pdf_size: number
  source_name: string | null
}

export interface CvSnapshotOut extends CvPurpose {
  id: number
  name: string
  variant: CvVariantRef | null
  lang: string | null
  pdf_name: string
  pdf_size: number
  source_name: string | null
  has_markdown: boolean
  has_text: boolean
  errors: number
  warnings: number
  created_at: string
  updated_at: string
  applications: CvLibraryApplication[]
  alternates: CvSnapshotAlt[] // the second language, if any (spec 033 §6.2)
  document: CvVariantRef | null // a TeX document's snapshot (spec 020 §6)
  has_base: boolean // spec 017 §4: can be copied / inherited from
  profile_version: CvVersionRef | null
  children: CvVariantRef[]
  manual: boolean // taken by hand, never removed automatically (spec 016 §3.2)
  has_resolved: boolean // keeps a resolved CV — a cover letter can be generated from it (spec 034 §2)
  external_cvs: LibraryAttachedExternalCv[]
}

/** «Сделать снимок» (spec 016 §3.2): `existing` — one with the same content was already there. */
export interface CvSnapshotTaken {
  snapshot: CvSnapshotOut
  existing: boolean
}

export interface CvDocumentOut extends CvPurpose {
  id: number
  name: string
  lang: string | null
  note: string | null
  vacancy: { id: number; title: string; company: string | null } | null
  source_variant: CvVariantRef | null
  source_snapshot: CvVariantRef | null
  skills: Record<string, number | null> // skill → years; null — without years (§5.1, 018 §3.6)
  build_ok: boolean | null
  build_pages: number | null
  build_error: string | null
  version: number
  created_at: string
  updated_at: string
  applications: CvLibraryApplication[]
  snapshots: CvVariantRef[]
  body: string | null // only for one document, not in lists
}

export type CvDocumentOrigin = 'empty' | 'variant' | 'snapshot' | 'document'

export type CvDocumentPatch = {
  name?: string
  lang?: string | null
  note?: string | null
  vacancy_id?: number | null
  skills?: Record<string, number | null>
}

export interface CvChange {
  kind: 'added' | 'removed' | 'changed'
  section: string
  what: string
  before: string | null
  after: string | null
}

export interface CvDivergence {
  changes: CvChange[]
  skills_added: string[]
  skills_removed: string[]
  orphans: string[]
  new_errors: string[]
  text_diff: string
}

export interface CvProfileVersionRow {
  id: number
  number: number
  created_at: string
  is_current: boolean
  restorable: boolean
  restored_from: number | null
  previous_id: number | null
  change_count: number
  sections: string[]
  snapshots: number
  variants: number
}

export interface CvVersionDiff {
  against_number: number | null
  against_date: string | null
  report: CvDivergence | null
}

export interface CvRestorePreview {
  report: CvDivergence
  variants: { id: number; name: string; orphans: number; new_errors: number }[]
}

export interface CvVariantDivergence {
  pinned: boolean
  version_number: number | null
  version_date: string | null
  current_number: number
  report: CvDivergence | null
  count: number
}

export interface CvSnapshotDivergence {
  has_base: boolean
  version_number: number | null
  version_date: string | null
  current_number: number
  same_version: boolean
  report: CvDivergence | null
}

export interface CvFileOut extends CvPurpose {
  id: number
  name: string
  filename: string
  content_type: string
  size: number
  lang: string | null
  note: string
  origin: 'application' | 'upload'
  created_at: string
  updated_at: string
  applications: CvLibraryApplication[]
}

export interface ExternalCvOut {
  id: number
  name: string
  platform: string
  link: string
  snapshot_id: number | null
  variant_id: number | null
  created_at: string
  updated_at: string
}
