import { ApiError, request } from '../api/client'
import type { CommandKind, Generation, LlmCommand, LlmProvider } from '../api/types'

export type StreamEvent =
  | { generation_id: number }
  | { delta: string }
  | { done: true; usage: { input_tokens: number | null; output_tokens: number | null } }
  | { error: string }

/** POST the form and read the NDJSON stream line by line (spec 015 §7). Aborting stops the
 * generation: the server keeps what had arrived as `stopped`. */
export async function streamCoverLetter(vacancyId: number, body: FormData, onEvent: (e: StreamEvent) => void, signal: AbortSignal): Promise<void> {
  const response = await request(`/api/vacancies/${vacancyId}/cover-letter`, { method: 'POST', body, signal })
  await readNdjson(response, onEvent)
}

/** A streamed response, one JSON object per line; a refused request throws its `ApiError`. */
export async function readNdjson<E>(response: Response, onEvent: (e: E) => void): Promise<void> {
  if (!response.ok || !response.body) {
    let detail: any = null
    try {
      detail = (await response.json())?.detail
    } catch {
      /* not JSON */
    }
    if (typeof detail === 'string') throw new ApiError(response.status, detail)
    if (detail?.message) throw new ApiError(response.status, detail.message, detail.errors ?? [])
    throw new ApiError(response.status, `HTTP ${response.status}`)
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    let newline
    while ((newline = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, newline).trim()
      buffer = buffer.slice(newline + 1)
      if (line) onEvent(JSON.parse(line) as E)
    }
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer) as E)
}

export const commandTitle = (c: { id: string; name?: string }) => c.name || c.id

export const KIND_LABEL: Record<CommandKind, string> = {
  prompt: 'Промпт',
  cover_letter: 'Сопроводительное',
  tailor: 'Адаптация резюме',
  interview: 'Подготовка к собеседованию',
  analyst: 'Аналитик',
  metadata: 'Дозаполнение метаданных',
  feed_review: 'Разбор ленты',
}

/** Parameters layered over inherited ones (spec 055 §4.2): `null` removes the key. */
export function mergeParams(base: Record<string, unknown>, override: Record<string, unknown>): Record<string, unknown> {
  const out = { ...base }
  for (const [key, value] of Object.entries(override)) {
    if (value === null) delete out[key]
    else out[key] = value
  }
  return out
}

/** Provider → command → step (spec 055 §4.2); a step is optional. */
export function effectiveParams(
  provider: LlmProvider | undefined,
  command: Pick<LlmCommand, 'params'>,
  step?: { params: Record<string, unknown> },
): Record<string, unknown> {
  const merged = mergeParams(provider?.params ?? {}, command.params)
  return step ? mergeParams(merged, step.params) : merged
}

export const providerModel = (provider: LlmProvider | undefined, id: string | null | undefined) =>
  provider?.models.find((m) => m.id === id) ?? null

/** A model missing from the provider's manual list is a warning, not an error (spec 055 §4.1). */
export function modelWarning(provider: LlmProvider | undefined, model: string | null | undefined): string | null {
  if (!provider || !model?.trim() || provider.models.length === 0) return null
  return provider.models.some((m) => m.id === model) ? null : `модели «${model}» нет в списке провайдера`
}

/** A parameter value as typed in the editor: number, bool, null, JSON object/array, or string. */
export function parseValue(text: string): unknown {
  const t = text.trim()
  if (t === '') return ''
  if (t === 'true') return true
  if (t === 'false') return false
  if (t === 'null') return null
  if (/^-?\d+(\.\d+)?$/.test(t)) return Number(t)
  if (t.startsWith('{') || t.startsWith('[') || t.startsWith('"')) {
    try {
      return JSON.parse(t)
    } catch {
      return text
    }
  }
  return text
}

export const formatValue = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v))

/** `temperature=0.7 · max_tokens=1000` — the params of a history row, without model/stream. */
export function paramsLine(params: Record<string, unknown>): string {
  return Object.entries(params)
    .filter(([k]) => k !== 'model' && k !== 'stream')
    .map(([k, v]) => `${k}=${formatValue(v)}`)
    .join(' · ')
}

export const STATUS_LABELS: Record<Generation['status'], string> = {
  running: 'идёт',
  done: 'готово',
  stopped: 'остановлено',
  error: 'ошибка',
}
export const STATUS_COLORS: Record<Generation['status'], string> = {
  running: 'blue',
  done: 'green',
  stopped: 'yellow',
  error: 'red',
}

/** Resume formats the generation can read (spec 015 §4.1); a `.tex` goes as its PDF (020 §5.2). */
export function fileProblem(file: File | null): string | null {
  if (!file) return null
  const ext = file.name.toLowerCase().split('.').pop()
  return ext === 'pdf' || ext === 'txt' || ext === 'md' || ext === 'tex' ? null : 'для генерации — PDF, TXT, MD или TEX'
}

/** A library file the generation can read (spec 034 §3): TXT/MD only. */
export function libraryFileProblem(filename: string): string | null {
  const ext = filename.toLowerCase().split('.').pop()
  return ext === 'txt' || ext === 'md' ? null : 'для генерации по файлу из библиотеки — TXT или MD'
}
