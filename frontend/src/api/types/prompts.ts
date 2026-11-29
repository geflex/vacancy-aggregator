// The prompt library (spec 050).

export interface Prompt {
  id: string
  name: string
  text: string
  requires: string[]
  /** The command kinds/steps the prompt is meant for; empty — universal (spec 055 §6.1). */
  for: string[]
}

export interface PromptOut extends Prompt {
  builtin: boolean
  used_in: string[]
}

export interface PromptConfig {
  prompts: PromptOut[]
  errors: string[]
  version: string
}

export interface PromptConfigWrite {
  prompts: Prompt[]
  version: string | null
}
