import { ApiError, request } from '../api/client'
import type { Generation, LlmConfig, LlmPreset } from '../api/types'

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

/** What can be changed for one generation (spec 015 §4.2 p.2). */
export interface PresetDraft {
  provider: string
  model: string
  params: Record<string, unknown>
  /** The prompt library's id; empty — the built-in prompt. */
  prompt: string | null
  pdf_input: boolean | null
}

export const draftOf = (p: LlmPreset): PresetDraft => ({
  provider: p.provider,
  model: p.model,
  params: p.params ?? {},
  prompt: p.prompt ?? null,
  pdf_input: p.pdf_input ?? null,
})

export const sameDraft = (a: PresetDraft, b: PresetDraft) => JSON.stringify(a) === JSON.stringify(b)

export function pdfInput(config: LlmConfig, draft: PresetDraft): boolean {
  if (draft.pdf_input !== null) return draft.pdf_input
  return !!config.providers.find((p) => p.id === draft.provider)?.pdf_input
}

export const presetTitle = (p: { id: string; name?: string }) => p.name || p.id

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
