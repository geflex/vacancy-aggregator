// Positions and comparison (spec 006).

import type { FieldType } from './dictionaries'
import type { Metadata } from './vacancies'

export interface CompareVacancy {
  id: number
  group_id: number
  source_id: string
  source_name: string
  platform: string
  url: string | null
  published_at: string | null
  is_archived: boolean
  is_canonical: boolean
  link_pending: boolean
  link_score: number | null
  title: string
  platform_title: string
  description_text: string
  platform_description_text: string | null // set when the description is overridden by hand
  manual_metadata: Metadata
  metadata_origin: Record<string, string>
}

export type MergeStatus = 'same' | 'filled' | 'union' | 'by_trust' | 'differs' | 'conflict' | 'resolved' | 'empty'

/** 3 manual, 2 platform, 1 extracted from text (spec 006 §3.2). */
export interface CompareValue {
  value: unknown
  tier: 1 | 2 | 3
}

export interface CompareField {
  key: string // "salary": the five salary fields at once
  label: string
  type: FieldType | 'salary' | 'extra'
  status: MergeStatus
  value: unknown
  resolution: { from: number } | { value: unknown } | null
  values: Record<number, CompareValue>
}

export interface CompareOut {
  same_position: boolean
  group_id: number | null
  vacancies: CompareVacancy[] // the requested ones first
  fields: CompareField[]
  preview: { filled: number; union: number; conflicts: number }
  similarity: number | null
}

export interface PendingNext {
  group_id: number
  ids: number[]
}
