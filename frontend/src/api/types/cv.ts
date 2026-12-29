// Resumes (spec 009); keep in sync with `cv/model.py`, `cv/resolve`.

export type CvLang = 'ru' | 'en'

/** A bilingual text; a missing translation is an error where it is shown. */
export interface CvText {
  ru?: string | null
  en?: string | null
}

export type CvContactKind = 'telegram' | 'email' | 'phone' | 'linkedin' | 'github' | 'site' | 'other'

export interface CvContact { id: string; kind: CvContactKind; label: string; url: string; off_by_default?: boolean }

export interface CvLocation { id: string; name: CvText }

/** A job title a company can show; the first one is its default (spec 031 §3.2). */
export interface CvPosition { id: string; title: CvText }

/** An additional wording of an achievement (spec 031 §3.3). */
export interface CvWording { id: string; label?: string; text: CvText; skills?: string[] }

/** A variant's choice of the main wording (spec 031 §4.3). */
export const MAIN_WORDING = 'main'

export interface CvProject { id: string; text: CvText; off_by_default?: boolean }

export interface CvAchievement {
  id: string
  /** Not in a variant until it includes it (spec 009 §3.1). */
  off_by_default?: boolean
  /** The main wording, its label and skills. */
  text: CvText
  label?: string
  wordings?: CvWording[]
  skills: string[]
  /** A project of the same company (spec 010 §5). */
  project?: string | null
}

export interface CvCompany {
  id: string
  /** Not in a variant until it includes it (spec 009 §3.1). */
  off_by_default?: boolean
  name: string
  /** The English name in an `en` resume; absent — the Russian one (spec 033 §3). */
  name_en?: string | null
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
  title: CvText
  about: CvText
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
  /** One choice (spec 031 §4.2): a position's id or an own text. */
  position?: string
  position_text?: CvText
  page_break?: boolean
  /** Show this company's projects (spec 010 §5); absent — inherited. */
  show_projects?: boolean
  projects?: Record<string, { include?: boolean }>
  /** One choice (spec 031 §4.3): an own text or a wording (`main` — the main one). */
  achievements?: Record<string, { include?: boolean; text?: CvText; wording?: string }>
  achievement_order?: string[]
  stack?: Record<string, boolean>
  /** Skills first (spec 018 §3.4). */
  stack_order?: string[]
}

export type CvSection = 'experience' | 'education' | 'skills' | 'languages'

/** A variant's overrides: a partial document; absent — inherited (spec 009 §4). */
export interface CvOverrides {
  lang?: CvLang
  title?: CvText
  about?: CvText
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
  /** A shown company's position (`companies.<c>.position` → id or `own`) and a shown
   * achievement's wording (`companies.<c>.achievements.<a>` → `main`, id or `own`). */
  choices: Record<string, string>
}

export interface CvUsedIn { id: number; name: string }

/** Where the profile's items are shown (spec 031 §8.1). */
export interface CvProfileUsage {
  achievements: Record<string, { variants: CvUsedIn[]; wordings: Record<string, CvUsedIn[]> }>
  positions: Record<string, Record<string, CvUsedIn[]>>
}

export interface AttachedExternalCv {
  id: number
  platform: string
  name: string
}

export interface CvPurpose {
  note: string | null
  specializations: string[]
}

export interface CvVariantOut extends CvPurpose {
  id: number
  name: string
  parent_id: number | null
  vacancy: { id: number; title: string; company: string | null } | null
  lang: CvLang
  updated_at: string
  errors: number
  warnings: number
  external_cvs: AttachedExternalCv[]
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
