// The company registry (spec 021).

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
