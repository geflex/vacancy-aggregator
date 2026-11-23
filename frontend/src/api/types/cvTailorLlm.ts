// A preset of the resume tailoring (spec 037 §4.1): one step, `suggest`.

export type TailorStep = 'suggest'

export interface TailorPreset {
  id: string
  name: string
  provider: string
  model: string
  params: Record<string, unknown>
  prompts: Partial<Record<TailorStep, string>>
}
