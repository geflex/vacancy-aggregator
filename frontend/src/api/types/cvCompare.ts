// Comparing two resumes (spec 032); keep in sync with `domain/cv/compare.py`, `cv/compare.py`.

import type { CvLang } from './cv'
import type { CvDivergence } from './cvLibrary'

export interface CvCompareEditItem {
  section: string
  kind: string
  element: string
  ref: string
  before: string | null
  after: string | null
  /** Own override of the variant; false — inherited from its parents or a snapshot. */
  own: boolean
  /** The same edit with the same value on both sides: not a difference. */
  shared: boolean
}

export interface CvCompareEdits {
  count: number
  summary: string[]
  items: CvCompareEditItem[]
}

export interface CvCompareSide {
  kind: 'variant' | 'base'
  id: number | null
  name: string
  lang: CvLang
  own: CvCompareEdits
  inherited: CvCompareEdits
  errors: string[]
  warnings: string[]
  orphans: string[]
}

export interface CvCompareListItem {
  key: string
  text: string
  /** The same element looks different on the other side. */
  changed: boolean
}

export interface CvCompareListRow {
  key: string
  left: CvCompareListItem | null
  right: CvCompareListItem | null
  /** A company's stack and achievements, a group's skills. */
  children: CvCompareList[]
}

export interface CvCompareList {
  key: string
  label: string
  /** The relative order of the common elements differs. */
  order_changed: boolean
  /** Aligned: the common element is one row. */
  rows: CvCompareListRow[]
  /** Each side in its own order, for «как есть» and the lines. */
  left: CvCompareListItem[]
  right: CvCompareListItem[]
}

export interface CvCompareTexts {
  left: string
  right: string
}

export interface CvCompare {
  left: CvCompareSide
  right: CvCompareSide
  /** The differences; `text_diff` is built with the neutral template. */
  report: CvDivergence
  /** Both TXT outputs through the built-in template. */
  text_neutral: CvCompareTexts
  /** Both TXT outputs through each side's own template. */
  text_own: CvCompareTexts
  lists: CvCompareList[]
}