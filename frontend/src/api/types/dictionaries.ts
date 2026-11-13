// Skills, specializations, places, metadata fields and facets.

import type { Metadata } from './vacancies'

export type FieldType = 'string' | 'number' | 'bool' | 'enum' | 'string_list' | 'enum_list' | 'skill_list'

/** An item of `skills` (spec §5.2). */
export interface Skill {
  name: string
  min_years?: number | null
  optional?: boolean | null
  /** Found in the text, added to the platform's skills; source_metadata only (spec 007 §3.1). */
  extracted?: boolean
}

/** An item of the skills registry (spec 007 §2). */
export interface SkillEntry {
  name: string
  synonyms: string[]
  not_skill: boolean
}

export interface SkillsOut {
  skills: (SkillEntry & { vacancies: number })[]
  version: string
  path: string
  /** Of skills.yaml on disk; the previous registry stays in use. */
  errors: string[]
  /** Vacancies to re-extract with the current registry. */
  stale: number
  total: number
}

export interface UnknownSkill {
  name: string
  vacancies: number
}

/** An item of the specializations registry (spec 013 §2). */
export interface SpecializationEntry {
  name: string
  synonyms: string[]
  /** Searched only if no other specialization is found in the title. */
  fallback: string[]
}

export interface SpecializationsOut {
  specializations: (SpecializationEntry & { vacancies: number })[]
  version: string
  path: string
  /** Of specializations.yaml on disk; the previous registry stays in use. */
  errors: string[]
  /** Vacancies to re-extract with the current registries. */
  stale: number
  total: number
}

/** Vacancy titles without a specialization (spec 013 §4.2). */
export interface UnmatchedTitle {
  title: string
  vacancies: number
}

/** A node of the places registry (spec 022 §2.1). */
export type PlaceKind = 'country' | 'city' | 'region'

export interface PlaceCity {
  name: string
  synonyms: string[]
  vacancies: number
}

export interface PlaceCountry {
  name: string
  /** ISO 3166-1 alpha-2. */
  code: string | null
  synonyms: string[]
  /** With the country itself or any of its cities. */
  vacancies: number
  cities: PlaceCity[]
}

export interface PlaceRegion {
  name: string
  synonyms: string[]
  vacancies: number
}

export interface PlacesOut {
  countries: PlaceCountry[]
  regions: PlaceRegion[]
  ignore: string[]
  version: string
  path: string
  /** Of places.yaml on disk; the previous registry stays in use. */
  errors: string[]
  /** Vacancies to re-extract with the current registries. */
  stale: number
  total: number
}

/** What is sent to add or change a node. */
export interface PlaceIn {
  kind: PlaceKind
  name: string
  synonyms: string[]
  code?: string | null
  /** A city's country. */
  country?: string | null
}

/** Location strings without a single place (spec 022 §4.3). */
export interface UnmatchedLocation {
  text: string
  vacancies: number
}

/** Where the extractor's value is mentioned in the text, UTF-16 positions (spec 008 §7). */
export interface Mention {
  field: string
  value: string
  start: number
  end: number
}

export interface ExtractOut {
  metadata: Metadata
  mentions: Mention[]
}

export interface FieldOut {
  name: string
  type: FieldType
  label: string
  values: string[]
}

export interface Facets {
  values: Record<string, [string, number][]>
  companies: [number, string, number][] // the company filter: id, canonical name, vacancies (spec 021 §4.1)
  extra_keys: string[]
}
