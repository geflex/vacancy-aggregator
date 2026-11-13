// Applications and the board (spec 002).

import type { CvVariantRef } from './cv'
import type { VacancyItem } from './vacancies'

export interface ApplicationEvent {
  id: number
  created_at: string
  kind: 'applied' | 'stage' | 'outcome'
  from_value: string | null
  to_value: string | null
  comment: string
}

export interface ApplicationOut {
  vacancy_id: number
  applied_at: string
  stage: string
  outcome: string | null
  cover_letter: string
  resume: { name: string; content_type: string; size: number; source_name: string | null }
  /** The resume file is a snapshot of this variant (spec 009 §7). */
  cv_variant: CvVariantRef | null
  /** The library item the resume is (spec 016 §9). */
  cv_snapshot: CvVariantRef | null
  cv_file: CvVariantRef | null
  /** The TeX document its snapshot was made from (spec 020 §6). */
  cv_document: CvVariantRef | null
  events: ApplicationEvent[]
  can_cancel: boolean
}

export interface CatalogItem<T = string> {
  value: T
  label: string
}

/** Priority levels, stages, outcomes with labels (GET /applications/catalog). */
export interface ApplicationCatalog {
  priorities: CatalogItem<number>[]
  stages: CatalogItem[]
  outcomes: CatalogItem[]
}

export interface BoardItem {
  vacancy: VacancyItem
  applied_at: string
  last_event_at: string
}
