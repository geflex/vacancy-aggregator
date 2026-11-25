import type { AnalystPreset, InterviewPreset, LlmConfig, MetadataPreset, TailorPreset } from '../../api/types'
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
      name: 'run_sql',
      rule: 'Ответ — всегда вызов инструмента (run_sql, lookup или cannot_answer), без текста вокруг',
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

const TAILOR: StepPresetKind = {
  title: 'Пресеты адаптации резюме',
  defaultLabel: 'По умолчанию в «Адаптации»',
  help: 'Шаг «Предложения» получает итоговое резюме без контактов и вакансию и возвращает структурированный список правок: заголовок, «О себе», компании, достижения, навыки и группы. Пустой промпт — встроенный.',
  empty: 'Пресетов нет — адаптация недоступна.',
  deleteNote: 'История адаптаций с этим пресетом останется.',
  steps: [{ value: 'suggest', label: 'Предложения (suggest)' }],
  newParams: { max_tokens: 4000, temperature: 0.3 },
  presets: (c) => c.tailor_presets,
  defaultId: (c) => c.default_tailor_preset,
  builtIn: (c) => c.default_tailor_prompts,
  body: (presets, defaultId) => ({ tailor_presets: presets as TailorPreset[], default_tailor_preset: defaultId }),
  tools: {
    suggest: { name: 'TailorReply', rule: 'Ответ — всегда вызов инструмента TailorReply (suggestions), без текста вокруг' },
  },
}

const METADATA: StepPresetKind = {
  title: 'Пресеты дозаполнения метаданных',
  defaultLabel: 'По умолчанию в «Дозаполнении»',
  help: 'По умолчанию промпт просит формат работы, страну удалёнки, минимальный опыт, английский и навыки. Остальные поля есть в схеме — добавьте их в промпт, чтобы заполнять. Пустой промпт — встроенный.',
  empty: 'Пресетов нет — дозаполнение недоступно.',
  deleteNote: 'Предложения не хранятся: история с этим пресетом не нужна.',
  steps: [{ value: 'fill', label: 'Дозаполнение (fill)' }],
  newParams: { max_tokens: 2000, temperature: 0 },
  presets: (c) => c.metadata_presets,
  defaultId: (c) => c.default_metadata_preset,
  builtIn: (c) => c.default_metadata_prompts,
  body: (presets, defaultId) => ({ metadata_presets: presets as MetadataPreset[], default_metadata_preset: defaultId }),
  tools: {
    fill: { name: 'MetadataFillReply', rule: 'Ответ — всегда вызов инструмента MetadataFillReply, без текста вокруг' },
  },
}

type PresetsProps = { config: LlmConfig; onDirtyChange?: (dirty: boolean) => void }

/** Settings → «LLM» → presets of the analyst (spec 025 §6, §7.2). */
export function AnalystPresets({ config, onDirtyChange }: PresetsProps) {
  return <StepPresets config={config} kind={ANALYST} onDirtyChange={onDirtyChange} />
}

/** Settings → «LLM» → presets of the interview preparation (spec 026 §9). */
export function InterviewPresets({ config, onDirtyChange }: PresetsProps) {
  return <StepPresets config={config} kind={INTERVIEW} onDirtyChange={onDirtyChange} />
}

/** Settings → «LLM» → presets of resume tailoring (spec 037 §4.1). */
export function TailorPresets({ config, onDirtyChange }: PresetsProps) {
  return <StepPresets config={config} kind={TAILOR} onDirtyChange={onDirtyChange} />
}

/** Settings → «LLM» → presets of the vacancy metadata fill (spec 047 §5.2). */
export function MetadataPresets({ config, onDirtyChange }: PresetsProps) {
  return <StepPresets config={config} kind={METADATA} onDirtyChange={onDirtyChange} />
}
