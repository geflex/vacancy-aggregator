// Run lists and notification previews (spec 039 §8).

export interface RunVacancyOut {
  vacancy_id: number | null
  title: string
  url: string | null
  company: string | null
  salary: string | null
  auto_linked: boolean
  deleted: boolean
  position: number
}

export interface RunVacanciesOut {
  new: RunVacancyOut[]
  updated: RunVacancyOut[]
  returned: RunVacancyOut[]
}

export type SyntheticSample = 'full' | 'many' | 'failures' | 'empty'

export interface NotificationPreviewRequest {
  template: string
  run_id?: number | null
  kind?: 'run' | 'digest'
  sample?: SyntheticSample
}

export interface NotificationPreviewOut {
  text: string | null
  error: string | null
}

export interface NotificationTestOut {
  sent: boolean
  empty: boolean
  error: string | null
}

export interface NotificationTemplateOut {
  template: string
}
