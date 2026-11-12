import type { AnalystPreset, InterviewPreset, LlmConfig } from '../../api/types'
import { type StepPresetKind, StepPresets } from './StepPresets'

const ANALYST: StepPresetKind = {
  title: 'Пресеты аналитика',
  defaultLabel: 'По умолчанию в «Аналитике»',
  help: 'Шаг «Запрос» пишет SQL по вопросу, «Ответ» — вывод по результату. Описание схемы базы добавляется к промпту запроса всегда; пустой промпт — встроенный.',
  empty: 'Пресетов нет — аналитик недоступен.',
  deleteNote: 'Журнал вопросов с этим пресетом останется.',
  steps: [
    { value: 'generate_sql', label: 'Запрос (generate_sql)' },
    { value: 'answer', label: 'Ответ (answer)' },
  ],
  newParams: { max_tokens: 2000, temperature: 0 },
  presets: (c) => c.analyst_presets,
  defaultId: (c) => c.default_analyst_preset,
  builtIn: (c) => c.default_analyst_prompts,
  body: (presets, defaultId) => ({ analyst_presets: presets as AnalystPreset[], default_analyst_preset: defaultId }),
  tools: {
    generate_sql: {
      name: 'SqlDraft',
      rule: 'Ответ — всегда вызов инструмента SqlDraft (reasoning, sql или cannot_answer), без текста вокруг',
    },
  },
}

const INTERVIEW: StepPresetKind = {
  title: 'Пресеты подготовки к собеседованию',
  defaultLabel: 'По умолчанию в «Подготовке»',
  help: 'Шаг «Вопрос» формулирует вопрос по теме и сложности, «Оценка» оценивает ответ по рубрике 0–4, «Не знаю» объясняет ответ. Тему и сложность выбирает код; пустой промпт — встроенный.',
  empty: 'Пресетов нет — подготовка недоступна.',
  deleteNote: 'Сессии с этим пресетом останутся, но незавершённые продолжить не получится.',
  steps: [
    { value: 'ask', label: 'Вопрос (ask)' },
    { value: 'grade', label: 'Оценка (grade)' },
    { value: 'dont_know', label: 'Не знаю (dont_know)' },
  ],
  newParams: { max_tokens: 2000, temperature: 0.3 },
  presets: (c) => c.interview_presets,
  defaultId: (c) => c.default_interview_preset,
  builtIn: (c) => c.default_interview_prompts,
  body: (presets, defaultId) => ({ interview_presets: presets as InterviewPreset[], default_interview_preset: defaultId }),
  tools: {
    ask: { name: 'Question', rule: 'Ответ — всегда вызов инструмента Question (subtopic, question), без текста вокруг' },
    grade: { name: 'Grade', rule: 'Ответ — всегда вызов инструмента Grade (correct, missing, reference, score), без текста вокруг' },
    dont_know: { name: 'Reference', rule: 'Ответ — всегда вызов инструмента Reference (reference), без текста вокруг' },
  },
}

/** Settings → «LLM» → presets of the analyst (spec 025 §6, §7.2). */
export function AnalystPresets({ config }: { config: LlmConfig }) {
  return <StepPresets config={config} kind={ANALYST} />
}

/** Settings → «LLM» → presets of the interview preparation (spec 026 §9). */
export function InterviewPresets({ config }: { config: LlmConfig }) {
  return <StepPresets config={config} kind={INTERVIEW} />
}
