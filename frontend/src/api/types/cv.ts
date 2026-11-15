// Resumes (spec 009); keep in sync with `cv/model.py`, `cv/resolve`.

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

export interface CvPosition {
  level: CvLevel
  title?: CvText | null
  /** Direction id → the title in it; only additional directions (spec 031 §3.3). */
  by_direction?: Record<string, CvText>
}

export interface CvProject { id: string; text: CvText; off_by_default?: boolean }

export interface CvAchievement {
  id: string
  /** Not in a variant until it includes it (spec 009 §3.1). */
  off_by_default?: boolean
  text: CvText
  levels: CvLevel[]
  skills: string[]
  /** A project of the same company (spec 010 §5). */
  project?: string | null
  /** Direction ids; empty — for every direction (spec 031 §3.3). */
  directions?: string[]
}

export interface CvCompany {
  id: string
  /** Not in a variant until it includes it (spec 009 §3.1). */
  off_by_default?: boolean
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
  /** Not in a variant until it includes it (spec 009 §3.1). */
  off_by_default?: boolean
  name: CvText
  qualification: CvText
  location?: string | null
  start?: number | null
  end: number
}

export interface CvLanguage { id: string; name: CvText; level: CvText; off_by_default?: boolean }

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
  /** Resume directions, the first is the base one (spec 031 §3.1). */
  directions?: CvDirection[]
}

/** A resume direction (spec 031): a registry specialization, its spelling for `{direction}` and,
 * unless it is the base one, what differs from the profile. */
export interface CvDirection {
  id: string
  /** A canonical name of the specializations registry (spec 013). */
  specialization: string
  /** The spelling; empty — the specialization's name. */
  title: CvText
  levels?: Partial<Record<CvLevel, { title?: CvText | null }>>
  about?: CvText | null
  about_by_level?: Partial<Record<CvLevel, CvText>>
  skill_options?: Record<string, CvSkillOptions>
  skill_categories?: Record<string, CvCategoryOverride>
  category_order?: string[] | null
}

/** «Сделать основным» / deleting a direction (spec 031 §3.4, §3.6). */
export interface CvDirectionChange {
  rewritten: string[]
  changed: string[]
  profile: CvProfileOut | null
}

export interface CvSkillCategory { id: string; name: CvText; skills: string[]; off_by_default?: boolean }

/** A group in a variant: `skills` — true added (at the end), false removed (spec 018 §3.8). */
export interface CvCategoryOverride { include?: boolean; name?: CvText; skills?: Record<string, boolean> }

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
  /** The position's text over the found one (spec 031 §4.2). */
  position_title?: CvText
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
  /** A direction id (spec 031 §4.1). */
  direction?: string
  title?: CvText
  about?: CvText
  show_projects?: boolean
  company_order?: string[]
  companies?: Record<string, CvCompanyOverride>
  skills?: Record<string, CvSkillOptions>
  core_skills?: Record<string, boolean>
  /** {category id: skills first} */
  skill_order?: Record<string, string[]>
  /** «Навыки» groups: differences over the profile's; an id not in it — the variant's own (spec 018 §3.8). */
  skill_categories?: Record<string, CvCategoryOverride>
  /** Group ids first. */
  category_order?: string[]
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
  /** The direction's specialization and spelling (spec 031); null — the profile has none. */
  direction?: string | null
  direction_title?: string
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
  /** The direction's specialization (spec 031); null — the profile has no directions. */
  direction?: string | null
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
  edits: number // own edits and their summary, a section per line (spec 009 §4.5)
  edits_summary: string[]
}

export interface CvVersionRef { id: number; number: number; created_at: string }

export interface CvVariantRef { id: number; name: string }

export type CvVacancySkillStatus = 'in_cv' | 'hidden' | 'core' | 'in_profile' | 'none'

export interface CvVacancySkill {
  name: string
  status: CvVacancySkillStatus
  reasons: ('hidden' | 'stack_hidden' | 'removed' | 'no_category' | 'excluded')[]
}
