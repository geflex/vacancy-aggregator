// Vacancies, the feed and its filters.

import type { ApplicationOut } from './applications'
import type { CompanyApplication } from './companies'
import type { CvVariantRef } from './cv'
import type { RunOut } from './sources'

export type Metadata = Record<string, unknown>

/** Reasons to hide a position (spec 029 §3.1). */
export type HideReason = 'salary' | 'experience' | 'english' | 'language' | 'location' | 'employment' | 'stack' | 'requirements' | 'company' | 'other'

/** A watched field the employer changed, which returned the position (spec 029 §4.3). */
export interface ReturnedChange {
  vacancy_id: number
  revision_id: number
  field: string
  old: unknown
  new: unknown
  manual: unknown // the manual value of the field, if set
}

/** A publication date of the position and the source that gave it (spec 048 §4.1). */
export interface PublicationRef {
  at: string
  source_id: string
  source_name: string
}

export interface VacancyItem {
  creation_method: 'manual' | 'by_link' | 'collected'
  id: number
  source_id: string
  source_name: string
  platform: string
  title: string
  url: string | null
  published_at: string | null
  first_seen_at: string
  /** The position's first and last publication, each with the source that gave it (spec 048). */
  first_publication: PublicationRef
  last_publication: PublicationRef
  snippet: string
  metadata: Metadata
  /** Spec 052 §3.10: platform / extracted / llm / manual / mixed / missing per field. */
  metadata_origins: Record<string, string> // the position's (spec 006 §3.4)
  group_id: number // every vacancy has a position (spec 006 §2)
  group_size: number
  group_conflicts: number // unresolved metadata conflicts of the position
  is_canonical: boolean
  is_new: boolean
  hidden: boolean
  // Spec 029: why the position is hidden; the mark «returned» and what changed.
  hide_reasons: HideReason[]
  returned_at: string | null
  hidden_auto: boolean // hidden by the collector for the language (spec 030 §7)
  returned_changes: ReturnedChange[]
  is_archived: boolean
  has_overrides: boolean
  rank: number | null
  match: SkillMatch | null // how its skills match mine (spec 011 §6)
  // Spec 002: the user's own data.
  priority: number | null
  notes: string
  stage: string | null // null: no application
  outcome: string | null
  other_application: boolean
  // Spec 004: an unconfirmed auto link of this vacancy / anyone in its group.
  link_pending: boolean
  link_score: number | null
  group_pending: boolean
  compare_with: number | null // the pair for «ещё в N» → the comparison (spec 001 §8.1)
  followed_platform: string | null // spec 005: data taken from this platform's page
  // Spec 021: the company of the registry (the position's; the vacancy's own in the card).
  company: string | null // canonical name, or the spelling if not in the registry yet
  company_id: number | null
  company_raw: string | null // the spelling of the metadata
  company_notes: string
  company_applications: number // applications to other positions of the company
  company_last_application: CompanyApplication | null
}

/** Spec 011 §6.2: the score 0…100, required skills I lack, skills with fewer years than asked. */
export interface SkillMatch {
  score: number
  missing: string[]
  short: { name: string; years: number; min_years: number }[]
}

/** Spec 011 §6.6: the profile and every resume variant against one vacancy. */
export interface CvMatches {
  profile: SkillMatch | null
  variants: { variant_id: number; match: SkillMatch | null }[]
  snapshots: { snapshot_id: number; match: SkillMatch | null }[] // spec 016 §8
  documents: { document_id: number; match: SkillMatch | null }[] // spec 020 §5.1
}

export interface FeedPage {
  items: VacancyItem[]
  next_cursor: string | null
  total: number | null
}

export interface GroupMember {
  id: number
  source_id: string
  source_name: string
  title: string
  url: string | null
  published_at: string | null
  company: string | null
  location: string[]
  /** Nodes of the places registry (spec 022 §4.2). */
  place: string[]
  hidden: boolean
  is_canonical: boolean
  link_pending: boolean
  link_score: number | null
}

export interface DedupStatus {
  pending_groups: number
  stale: number
  total: number
}

/** A change of the platform's data (spec 028 §3.4): `{field: {old, new}}`, `meta.<key>` for
 * the platform's properties. */
export interface VacancyRevision {
  id: number
  changed_at: string
  kind: 'collect' | 'refresh' | 'by_link' | 'closed'
  edited: boolean
  run_id: number | null
  changes: Record<string, { old: unknown; new: unknown }>
}

export interface VacancyDetail extends VacancyItem {
  description_html: string | null
  description_text: string
  source_metadata: Metadata
  manual_metadata: Metadata
  position_metadata: Metadata // `metadata` here is the vacancy's own (spec 006 §3.4)
  // The company block (spec 021 §4.3): its spellings, applications to its other positions.
  company_names: string[]
  company_applications_list: CompanyApplication[]
  metadata_origin: Record<string, string>
  /** Spec 047 §6.1: what the hand fill replaced — `{field: {value, origin}}`. */
  filled_previous: Record<string, { value: unknown; origin: string | null }>
  platform_title: string
  added_by_link: boolean // spec 023: refreshed from the page it was added by
  // Spec 028 §4.1: changes on the platform; the time of the last employer's edit.
  revisions_count: number
  edited_at: string | null
  platform_description_html: string | null
  platform_description_text: string | null
  group: GroupMember[]
  application: ApplicationOut | null
  /** Resume variants made for this vacancy (spec 009 §4.3). */
  cv_variants: CvVariantRef[]
  followed_url: string | null // spec 005: the platform vacancy the data comes from
  post_text: string | null // the post's own text when the data comes from the platform
}

export interface VacancyCreate {
  source_id: string
  title: string
  url?: string | null
  description_text?: string | null
  published_at?: string | null
  metadata?: Metadata
}

/** A pasted link (spec 023 §7): what it points to, before loading. */
export interface LinkCheck {
  platform: string | null // null: not recognized
  url: string | null // canonical
  chat: string | null // a Telegram post: `@username` or `c/<id>`
  sources: { id: string; name: string }[] // whose settings it may be loaded with, default first
  existing: number | null // the vacancy of this page, if stored
  error: string | null // a redirect link failed to expand
}

export interface ByLinkResult {
  run: RunOut | null
  existing: number | null
}

export interface SimilarItem {
  vacancy: VacancyItem
  similarity: number
}

/** A candidate of the skills block (spec 042 §4.2): no more than 10 common names. */
export interface SkillSimilarItem {
  vacancy: VacancyItem
  similarity: number
  common: string[]
}

export interface DuplicatesCounts {
  linked: number
  pending: number
  text: number
  skills: number
}

/** The duplicates tab and its counters in one answer (spec 042 §6). */
export interface VacancyDuplicates {
  counts: DuplicatesCounts
  text: SimilarItem[]
  skills: SkillSimilarItem[]
  /** The stored text pairs do not cover the current settings: «похожесть пересчитывается». */
  text_stale: boolean
}

/** What the duplicates block asks for; defaults come from the settings (spec 042 §6). */
export interface DuplicatesQuery {
  text_threshold?: number
  skills_threshold?: number
  skip_other_grade?: boolean
  skip_other_role?: boolean
}

/** Feed filters as URL query params (FeedQuery on the backend). */
export interface FeedFilters {
  source_id?: string
  q?: string
  /** Where `q` searches: only the title or only the text; none — both (spec §8.2, B73). */
  q_in?: 'title' | 'text'
  company?: string[]
  salary_min?: number
  salary_max?: number
  currency?: string
  /** Nodes of the places registry; a country matches its cities (spec 022 §4.1). */
  place?: string[]
  /** Countries and regions of remote work (spec 043). */
  remote_country?: string[]
  work_format?: string[]
  employment?: string[]
  seniority?: string[]
  english_min?: string
  language?: string[] // of the text (spec 030 §6.2)
  experience_min?: number
  experience_max?: number
  match_min?: number // the skill match range, 0…100 (spec 011 §6.7)
  match_max?: number
  specialization?: string[]
  skills?: string[]
  tags?: string[]
  /** Contact values, case and edge spaces ignored (spec 001 §8.2, #188). */
  contacts?: string[]
  has_contacts?: boolean
  /** «Почта» (any e-mail), «только почта» (all are e-mails), «есть, кроме почты» (some is not). */
  contacts_email?: 'any' | 'only' | 'other'
  priority?: number[]
  has_application?: boolean
  applied_to_company?: boolean // another position of the company has an application (spec 021 §4.3)
  stage?: string[]
  outcome?: string[] // 'none': applied, no outcome yet
  published_from?: string
  published_to?: string
  // Days back, the period's relative mode (spec 001 §8.2): resolved into the dates above by feedQuery.
  published_days_from?: number
  published_days_to?: number
  /** The position's last publication (spec 048 §4.3): the same exact/relative modes. */
  last_published_from?: string
  last_published_to?: string
  last_published_days_from?: number
  last_published_days_to?: number
  only_overrides?: boolean
  edited?: boolean // edited by the employer on the platform (spec 028 §4.2)
  linked?: boolean | 'pending'
  /** Sources of the position's vacancies, any of them (spec §8.2, #229). */
  group_source?: string[]
  missing?: string[] // fields filtered as «не задано»
  strict?: string[] // list fields whose value set must equal the selection («строго»)
  exclude?: string[] // list fields whose selection is excluded («исключить»)
  confirmed?: string[] // fields matched against confirmed values only («только подтверждённые»)
  /** Spec 029 §6: visible (default) / hidden / all positions. */
  visibility?: 'hidden' | 'all'
  returned?: boolean // only positions returned after hiding
  hidden_auto?: boolean // hidden by the collector for the language (spec 030 §7)
  notes?: 'has' | 'none'
  hide_reasons?: HideReason[]
  show_archived?: boolean // the feed hides archived ones unless true (spec 001 §8.2)
  show_outcome?: boolean // the feed hides positions with an outcome unless true
  extra?: string[]
  dedup?: boolean
  sort?: 'match' | 'published' | 'last_published' | 'first_seen' | 'relevance' | 'priority'
  order?: 'asc' // the sort direction; none — descending (spec 001 §8.1)
  rank_by?: number // a resume variant to rank by; none — the profile (spec 011 §6.3)
  rank_document?: number // a TeX document to rank by, instead of a variant (spec 020 §5.1)
  expired_on?: string // positions expired that day without an application (spec 014 §5.2)
}

/** A saved filter set: the feed's URL query without the source (spec 001 §8.2, B58). */
export interface SavedFilter {
  id: number
  name: string
  query: string
  updated_at: string
}
