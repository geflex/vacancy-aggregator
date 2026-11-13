// Mirrors src/vacancy_aggregator/api/schemas.py.

export type Metadata = Record<string, unknown>

export interface VacancyItem {
  id: number
  source_id: string
  source_name: string
  platform: string
  title: string
  url: string | null
  published_at: string | null
  first_seen_at: string
  snippet: string
  metadata: Metadata // the position's (spec 006 §3.4)
  group_id: number // every vacancy has a position (spec 006 §2)
  group_size: number
  group_conflicts: number // unresolved metadata conflicts of the position
  is_canonical: boolean
  is_new: boolean
  hidden: boolean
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
  followed_platform: string | null // spec 005: data taken from this platform's page
  // Spec 021: the company of the registry (the position's; the vacancy's own in the card).
  company: string | null // canonical name, or the spelling if not in the registry yet
  company_id: number | null
  company_raw: string | null // the spelling of the metadata
  company_notes: string
  company_applications: number // applications to other positions of the company
  company_last_application: CompanyApplication | null
}

/** An application to a vacancy of the company (spec 021 §4.3). */
export interface CompanyApplication {
  vacancy_id: number
  title: string
  applied_at: string
  stage: string
  outcome: string | null
}

export interface CompanyName {
  id: number
  name: string
  origin: 'auto' | 'manual' // attached by key / by the user (spec 021 §2)
  vacancies: number
}

export interface Company {
  id: number
  name: string
  notes: string
  names: CompanyName[]
  vacancies: number
  applications: number
}

export interface CompanyDetail extends Company {
  applications_list: CompanyApplication[]
}

export interface CompanyDuplicate {
  a: Company
  b: Company
  reason: 'translit' | 'prefix' | 'similar'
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
  platform_title: string
  added_by_link: boolean // spec 023: refreshed from the page it was added by
  platform_description_html: string | null
  platform_description_text: string | null
  group: GroupMember[]
  application: ApplicationOut | null
  /** Resume variants made for this vacancy (spec 009 §4.3). */
  cv_variants: CvVariantRef[]
  followed_url: string | null // spec 005: the platform vacancy the data comes from
  post_text: string | null // the post's own text when the data comes from the platform
}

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

export interface VacancyCreate {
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

export interface RunOut {
  id: number
  source_id: string
  batch_id: string
  trigger: string
  status: 'queued' | 'running' | 'success' | 'partial' | 'failed'
  requested_at: string
  started_at: string | null
  finished_at: string | null
  fetched: number
  matched: number
  created: number
  updated: number
  skipped: number
  error: string | null
  vacancy_id: number | null // a one-vacancy refresh; the vacancy added by a link (spec 023)
}

export interface SourceOut {
  id: string
  name: string
  platform: string
  enabled: boolean
  in_config: boolean
  schedule: string | null
  url: string | null
  search_urls: { label: string; url: string }[]
  total: number
  new_count: number
  last_run: RunOut | null
  running: boolean
}

export interface EnqueueResult {
  batch_id: string
  queued: string[]
  busy: string[]
}

export interface ExclusionOut {
  id: number
  source_id: string
  external_id: string
  title: string
  company: string | null
  url: string | null
  deleted_at: string
}

export interface ExclusionPage {
  items: ExclusionOut[]
  total: number
}

export type SettingsDocument = Record<string, unknown> & {
  keywords?: string[]
  sources?: SourceDocument[]
}

export type SourceDocument = Record<string, unknown> & {
  id: string
  platform: string
}

export interface SettingsOut {
  document: SettingsDocument
  effective: Record<string, any>
  raw: string
  path: string
  version: string
  warnings: string[]
}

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

export interface Area {
  id: string
  name: string
  areas: Area[]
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
  work_format?: string[]
  employment?: string[]
  seniority?: string[]
  english_min?: string
  experience_min?: number
  experience_max?: number
  match_min?: number // the skill match range, 0…100 (spec 011 §6.7)
  match_max?: number
  specialization?: string[]
  skills?: string[]
  tags?: string[]
  has_contacts?: boolean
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
  only_overrides?: boolean
  linked?: boolean | 'pending'
  missing?: string[] // fields filtered as «не задано»
  strict?: string[] // list fields whose value set must equal the selection («строго»)
  exclude?: string[] // list fields whose selection is excluded («исключить»)
  confirmed?: string[] // fields matched against confirmed values only («только подтверждённые»)
  show_hidden?: boolean
  show_archived?: boolean
  extra?: string[]
  dedup?: boolean
  sort?: 'match' | 'published' | 'first_seen' | 'relevance' | 'priority'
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

// --- spec 006: positions, comparison ---------------------------------------------------------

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

// --- resumes (spec 009); keep in sync with `cv/model.py`, `cv/resolve.py`, `api/schemas.py` ---

export type CvLevel = 'junior' | 'middle' | 'senior' | 'lead'
export type CvLang = 'ru' | 'en'

/** A bilingual text; a missing translation is an error where it is shown. */
export interface CvText {
  ru?: string | null
  en?: string | null
}

export type CvContactKind = 'telegram' | 'email' | 'phone' | 'linkedin' | 'github' | 'site' | 'other'

export interface CvContact { id: string; kind: CvContactKind; label: string; url: string; off_by_default?: boolean }
export interface CvLocation { id: string; name: CvText }
export interface CvPosition { level: CvLevel; title?: CvText | null }
export interface CvProject { id: string; text: CvText }
export interface CvAchievement {
  id: string
  text: CvText
  levels: CvLevel[]
  skills: string[]
  /** A project of the same company (spec 010 §5). */
  project?: string | null
}

export interface CvCompany {
  id: string
  name: string
  location?: string | null
  /** YYYY-MM */
  start: string
  /** YYYY-MM; null — to the present */
  end?: string | null
  positions: CvPosition[]
  stack: string[]
  projects: CvProject[]
  achievements: CvAchievement[]
}

export interface CvEducation {
  id: string
  name: CvText
  qualification: CvText
  location?: string | null
  start?: number | null
  end: number
}

export interface CvLanguage { id: string; name: CvText; level: CvText }

export interface CvProfileDocument {
  name: CvText
  location?: string | null
  contacts: CvContact[]
  locations: CvLocation[]
  levels: Record<CvLevel, { position: CvText; title: CvText; grade?: CvText | null }>
  about: CvText
  about_by_level: Partial<Record<CvLevel, CvText>>
  labels: Record<string, CvText>
  companies: CvCompany[]
  education: CvEducation[]
  languages: CvLanguage[]
  /** Groups of «Навыки», skills in the resume's order (spec 018 §3.5). */
  skill_categories: CvSkillCategory[]
  /** By canonical skill name (spec 018 §3). */
  skill_options: Record<string, CvSkillOptions>
  /** Out of the stacks: in the match without years; hidden in «Навыки» unless turned off (spec 018 §3.6). */
  core_skills: string[]
}

export interface CvSkillCategory { id: string; name: CvText; skills: string[] }

/** How a skill is shown; absent — inherited (spec 018 §3). `alias: ""` — none. */
export interface CvSkillOptions {
  hide_in_skills?: boolean
  hide_in_stacks?: boolean
  /** Nowhere in the text, not in the match; its own achievements off (spec 018 §3.1). */
  exclude?: boolean
  alias?: string
}

export const SKILL_FLAGS = ['hide_in_skills', 'hide_in_stacks', 'exclude'] as const
export type CvSkillFlag = (typeof SKILL_FLAGS)[number]

export interface CvProfileOut {
  document: CvProfileDocument
  version: number
  updated_at: string
}

export interface CvCompanyOverride {
  include?: boolean
  position?: CvLevel
  page_break?: boolean
  projects?: Record<string, { include?: boolean }>
  achievements?: Record<string, { include?: boolean; text?: CvText }>
  achievement_order?: string[]
  stack?: Record<string, boolean>
  /** Skills first (spec 018 §3.4). */
  stack_order?: string[]
}

export type CvSection = 'experience' | 'education' | 'skills' | 'languages'

/** A variant's overrides: a partial document; absent — inherited (spec 009 §4). */
export interface CvOverrides {
  lang?: CvLang
  level?: CvLevel
  title?: CvText
  about?: CvText
  show_projects?: boolean
  company_order?: string[]
  companies?: Record<string, CvCompanyOverride>
  skills?: Record<string, CvSkillOptions>
  core_skills?: Record<string, boolean>
  /** {category id: skills first} */
  skill_order?: Record<string, string[]>
  education?: Record<string, { include?: boolean }>
  languages?: Record<string, { include?: boolean; level?: CvText }>
  contacts?: Record<string, { include?: boolean }>
  layout?: {
    justify?: boolean
    date_format?: 'YYYY.MM' | 'MM.YYYY' | 'month'
    filename?: string
    max_pages?: number
    section_breaks?: Partial<Record<CvSection, boolean>>
    /** The PDF's: `builtin:latex`, `builtin:html` or an own template's id (spec 010 §3). */
    template?: string
    /** Markdown and TXT outputs' templates (spec 010 §4.1). */
    markdown_template?: string
    text_template?: string
    /** Achievements under their projects (spec 010 §5). */
    group_by_project?: boolean
  }
}

export type CvEngine = 'latex' | 'html' | 'markdown' | 'text'

export interface CvTemplate {
  id: string
  name: string
  engine: CvEngine
  body: string
  builtin: boolean
}

export interface CvIssue { severity: 'error' | 'warning'; ref: string; message: string }

export interface CvResolved {
  lang: CvLang
  level: CvLevel
  grade: string
  name: string
  title: string
  /** `stack` — shown names; `skills` — canonical, shown somewhere (spec 018). */
  companies: { id: string; name: string; position: string; dates: string; stack: string[]; skills: string[]; page_break: boolean }[]
  /** `category` — the profile category's id; `skills` — shown names, `names` — canonical. */
  skills: { category: string; name: string; skills: string[]; names: string[] }[]
  core_skills: string[]
  layout: { filename: string; template: string; markdown_template: string; text_template: string; group_by_project: boolean }
}

export interface CvResolution {
  cv: CvResolved
  issues: CvIssue[]
  /** By element path: in the resume, and whether it would be without a manual choice. */
  elements: Record<string, { included: boolean; auto: boolean }>
}

export interface CvVariantOut {
  id: number
  name: string
  parent_id: number | null
  vacancy: { id: number; title: string; company: string | null } | null
  lang: CvLang
  level: CvLevel
  updated_at: string
  errors: number
  warnings: number
}

export interface CvVariantDetail extends CvVariantOut {
  own: CvOverrides
  inherited: CvOverrides // with a snapshot parent's base (spec 017 §5.4)
  resolution: CvResolution
  parent_snapshot: CvVariantRef | null
  root_id: number // pinning and «Перенести» belong to the chain's root (spec 017 §5.3)
  profile_version: CvVersionRef | null // pinned
  profile: CvProfileDocument | null // the pinned version's document
}

export interface CvVersionRef { id: number; number: number; created_at: string }

export interface CvVariantRef { id: number; name: string }

export type CvVacancySkillStatus = 'in_cv' | 'hidden' | 'core' | 'in_profile' | 'none'

export interface CvVacancySkill {
  name: string
  status: CvVacancySkillStatus
  reasons: ('hidden' | 'stack_hidden' | 'removed' | 'no_category' | 'excluded')[]
}

// --- spec 014: apply deadline, daily goal, stats ---------------------------------------------

export interface TodayStats {
  day: string
  applications: number
  goal: number | null // null: no goal
  expiring: number // positions whose last day is today, without an application yet
  deadline_days: number
  deadline_warn_days: number
  timezone: string
}

export interface DayStats {
  day: string
  new: number
  applications: number
  goal: number | null
  hidden: number
  expired: number
}


// --- LLM cover letters (spec 015) ---

export type LlmProtocol = 'anthropic' | 'openai'

export interface LlmProvider {
  id: string
  name: string
  protocol: LlmProtocol
  base_url: string | null
  api_key_env: string | null
  pdf_input: boolean
}

export interface LlmPreset {
  id: string
  name: string
  provider: string
  model: string
  /** Request-body fields as the provider's API names them; sent as is, null — not sent. */
  params: Record<string, unknown>
  system_prompt: string
  /** null — the provider's flag. */
  pdf_input: boolean | null
}

export interface LlmKeyStatus {
  set: boolean
  last4: string | null
  source: 'settings' | 'env' | null
}

export interface LlmConfig {
  providers: LlmProvider[]
  presets: LlmPreset[]
  default_preset: string | null
  errors: string[]
  version: string
  keys: Record<string, LlmKeyStatus>
  known_params: Record<LlmProtocol, string[]>
  default_system_prompt: string
  analyst_presets: AnalystPreset[]
  default_analyst_preset: string | null
  /** The built-in prompt of each analyst step. */
  default_analyst_prompts: Record<AnalystStep, string>
  interview_presets: InterviewPreset[]
  default_interview_preset: string | null
  /** The built-in prompt of each interview step. */
  default_interview_prompts: Record<InterviewStep, string>
}

// --- analyst (spec 025) ---------------------------------------------------------------------------

export type AnalystStep = 'generate_sql' | 'answer'

/** A preset of the analyst (spec 025 §6): a system prompt per step, empty — the built-in one. */
export interface AnalystPreset {
  id: string
  name: string
  provider: string
  model: string
  params: Record<string, unknown>
  prompts: Partial<Record<AnalystStep, string>>
}

export interface AnalystStatus {
  available: boolean
  /** What to set up when it is not available. */
  reason: string | null
  presets: { id: string; title: string }[]
  default_preset: string | null
}

export interface AnalystAttempt {
  n: number
  sql: string | null
  reasoning: string
  error: string | null
  rows: number | null
  empty: boolean
}

export interface AnalystResult {
  columns: string[]
  rows: unknown[][]
  /** There were more rows than the limit. */
  truncated: boolean
}

export type AnalystRunStatus = 'running' | 'done' | 'no_answer' | 'stopped' | 'error'

export interface AnalystRunSummary {
  id: number
  created_at: string
  question: string
  preset_id: string | null
  model: string
  status: AnalystRunStatus
  input_tokens: number | null
  output_tokens: number | null
  duration_ms: number | null
  wrong: boolean
}

export interface AnalystRun extends AnalystRunSummary {
  provider_id: string
  params: Record<string, unknown>
  prompts: Record<string, string>
  attempts: AnalystAttempt[]
  sql: string | null
  /** The answer, or why there is none. */
  answer: string
  result: AnalystResult | null
  error: string | null
  tokens: Record<string, { input: number; output: number }>
  wrong_comment: string
}

export interface AnalystRunsPage {
  items: AnalystRunSummary[]
  next_before: number | null
}

/** One line of the run's NDJSON stream (spec 025 plan §3). */
export type AnalystEvent =
  | { run_id: number }
  | { step: 'schema' | 'generate_sql' | 'execute' | 'answer'; n?: number }
  | { attempt: AnalystAttempt }
  | { result: AnalystResult | null; sql: string | null; answer: string }
  | { no_answer: string; result: AnalystResult | null; sql: string | null }
  | { done: true; status: AnalystRunStatus; tokens: { input: number; output: number }; duration_ms: number }
  | { error: string }

export type GenerationStatus = 'running' | 'done' | 'stopped' | 'error'

export interface Generation {
  id: number
  created_at: string
  vacancy_id: number | null
  vacancy_title: string | null
  cv_variant_id: number | null
  resume_mode: 'variant' | 'text' | 'pdf'
  resume_filename: string | null
  preset_id: string | null
  provider_id: string
  protocol: LlmProtocol
  model: string
  params: Record<string, unknown>
  lang: 'ru' | 'en'
  output: string
  status: GenerationStatus
  error: string | null
  input_tokens: number | null
  output_tokens: number | null
  duration_ms: number | null
  rating: number | null
  note: string
  applied: boolean
}

export interface GenerationDetail extends Generation {
  system_prompt: string
  user_prompt: string
  resume_sha256: string | null
}

export interface GenerationsPage {
  items: Generation[]
  total: number
}

export type GenerationSort = 'date' | 'vacancy' | 'preset' | 'tokens' | 'duration' | 'status' | 'rating'

export interface GenerationFilters {
  vacancy_id?: number
  preset_id?: string
  provider_id?: string
  model?: string
  status?: string
  min_rating?: number
  applied?: boolean
  sort?: GenerationSort
  order?: 'asc' | 'desc' // the column's first direction if not set
  limit?: number
  offset?: number
}

export interface GenerationSummaryRow {
  preset_id: string | null
  provider_id: string
  model: string
  count: number
  rated: number
  avg_rating: number | null
  avg_input_tokens: number | null
  avg_output_tokens: number | null
  avg_duration_ms: number | null
  applied: number
  errors: number
}

// --- The resume library (spec 016; api/schemas.py, domain/cv_library.py) ---

export type CvLibraryKind = 'variant' | 'document' | 'snapshot' | 'file'

export interface CvLibraryApplication {
  vacancy_id: number
  title: string
  company: string | null
  stage: string
  outcome: string | null
  applied_at: string
}

export interface CvLibraryItem {
  key: string // "v:1", "d:1", "s:1", "f:1"
  kind: CvLibraryKind
  id: number
  name: string
  lang: string | null
  level: string | null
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
}

export interface CvLibraryQuery {
  q?: string
  kinds?: CvLibraryKind[]
  langs?: string[]
  levels?: string[]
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

export interface CvSnapshotOut {
  id: number
  name: string
  variant: CvVariantRef | null
  lang: string | null
  level: string | null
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
  document: CvVariantRef | null // a TeX document's snapshot (spec 020 §6)
  has_base: boolean // spec 017 §4: can be copied / inherited from
  profile_version: CvVersionRef | null
  children: CvVariantRef[]
}

// --- TeX documents (spec 020; api/schemas.py CvDocument*) ---

export interface CvDocumentOut {
  id: number
  name: string
  lang: string | null
  level: string | null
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
  level?: string | null
  note?: string | null
  vacancy_id?: number | null
  skills?: Record<string, number | null>
}

// --- Divergence report (spec 017 §7; cv/divergence.py) ---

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

export interface CvFileOut {
  id: number
  name: string
  filename: string
  content_type: string
  size: number
  lang: string | null
  level: string | null
  note: string
  origin: 'application' | 'upload'
  created_at: string
  updated_at: string
  applications: CvLibraryApplication[]
}

// --- interview preparation (spec 026) -------------------------------------------------------------

export type InterviewStep = 'ask' | 'grade' | 'dont_know'

/** A preset of the interview preparation (spec 026 §9): one model, a prompt per step. */
export interface InterviewPreset {
  id: string
  name: string
  provider: string
  model: string
  params: Record<string, unknown>
  prompts: Partial<Record<InterviewStep, string>>
}

export type InterviewMode = 'train' | 'exam'
export type ProfileContext = 'none' | 'years' | 'full'
export type InterviewStatusName = 'active' | 'done' | 'stopped' | 'abandoned'
/** Where the session's graph is: not started, waiting for an answer, a step to finish, over. */
export type InterviewGraphState = 'new' | 'waiting' | 'pending' | 'finished'

export interface InterviewStatus {
  available: boolean
  reason: string | null
  presets: { id: string; title: string }[]
  default_preset: string | null
  questions: number
  mode: InterviewMode
  profile_context: ProfileContext
  due_topics: number
}

export interface InterviewPlannedTopic {
  topic: string
  weight: number
  difficulty: number
  due: boolean
  weak: boolean
  in_vacancy: boolean
}

export interface InterviewVacancyPlan {
  vacancy_id: number
  title: string
  seniority: string | null
  topics: InterviewPlannedTopic[]
}

export interface InterviewCreate {
  vacancy_id: number | null
  topics?: string[]
  questions?: number
  mode?: InterviewMode
  profile_context?: ProfileContext
  preset_id?: string | null
}

export interface InterviewAnswer {
  id: number
  n: number
  topic: string
  subtopic: string
  difficulty: number
  question: string
  /** null — «Не знаю» (or no answer yet, then `answered_at` is null too). */
  answer: string | null
  score: number | null
  correct: string
  missing: string[]
  reference: string
  asked_at: string
  answered_at: string | null
  wrong_grade: boolean
  wrong_comment: string
}

export interface InterviewSessionSummary {
  id: number
  created_at: string
  finished_at: string | null
  kind: 'vacancy' | 'review'
  vacancy_id: number | null
  vacancy_title: string
  mode: InterviewMode
  questions: number
  answered: number
  avg_score: number | null
  status: InterviewStatusName
  model: string
  /** The chosen topics' names in the plan's order. */
  topics: string[]
}

export interface InterviewSummaryTopic {
  topic: string
  answers: number
  avg_score: number | null
  difficulty: number
  dont_know: number
  unlearned: boolean
  box: number | null
  due_at: string | null
}

export interface InterviewSessionTopic { topic: string; weight: number; difficulty: number; due: boolean }

export interface InterviewSession extends Omit<InterviewSessionSummary, 'topics'> {
  profile_context: ProfileContext
  preset_id: string | null
  topics: InterviewSessionTopic[]
  context: { vacancy?: string | null; experience?: Record<string, string>; history?: Record<string, string[]> }
  prompts: Record<string, string>
  tokens: Record<string, { input: number; output: number }>
  summary: { topics: InterviewSummaryTopic[]; reason: string | null } | null
  state: InterviewGraphState
  answers: InterviewAnswer[]
}

/** A question on a topic with its session (spec 026 §8.5); an exam still going — without grades. */
export interface InterviewTopicAnswer extends InterviewAnswer {
  session: Pick<InterviewSessionSummary, 'id' | 'created_at' | 'kind' | 'vacancy_id' | 'vacancy_title' | 'mode' | 'status'>
}

export interface InterviewTopic {
  topic: string
  answers: number
  dont_know: number
  avg_score: number
  weakness: number
  weak: boolean
  unlearned: boolean
  last_difficulty: number
  box: number
  due_at: string
  due: boolean
}

export interface InterviewAskedQuestion {
  n: number
  topic: string
  subtopic: string
  difficulty: number
  question: string
  score: number | null
}

export interface InterviewGrade {
  n: number
  answer: string | null
  score: number
  correct: string
  missing: string[]
  reference: string
}

/** A line of the NDJSON stream of a session's step (spec 026 plan §3). */
export type InterviewEvent =
  | { session_id: number }
  | { step: string; topic?: string }
  | { question: InterviewAskedQuestion }
  | { grade: InterviewGrade }
  | { waiting: number }
  | { summary: InterviewSession['summary']; status: InterviewStatusName }
  | { error: string; state?: InterviewGraphState }
  | { done: true; state: InterviewGraphState; status: InterviewStatusName }
