/**
 * The chat composer's draft kept in the browser (spec 045 §10.4).
 *
 * One record per chat and per vacancy while the chat does not exist yet: the text, the chosen
 * command and — for a new chat — the resume and preset, so leaving the page or reloading loses
 * nothing. An existing chat keeps its resume and preset in the chat row (PATCH).
 */

export interface ChatDraft {
  text: string
  command: string | null
  variant: number | null
  preset: string | null
  /** The context vacancy of a new general chat (spec 051 §3.4). */
  vacancy: number | null
  vacancyTitle: string | null
}

export const chatDraftKey = (scope: number | 'general', chatId: number | 'new') =>
  `va-chat-draft:${scope}:${chatId}`

export function readChatDraft(key: string): ChatDraft {
  try {
    const raw = localStorage.getItem(key)
    if (!raw) return { text: '', command: null, variant: null, preset: null, vacancy: null, vacancyTitle: null }
    const data = JSON.parse(raw) as Partial<ChatDraft>
    return {
      text: typeof data.text === 'string' ? data.text : '',
      command: typeof data.command === 'string' ? data.command : null,
      variant: typeof data.variant === 'number' ? data.variant : null,
      preset: typeof data.preset === 'string' ? data.preset : null,
      vacancy: typeof data.vacancy === 'number' ? data.vacancy : null,
      vacancyTitle: typeof data.vacancyTitle === 'string' ? data.vacancyTitle : null,
    }
  } catch {
    // A broken record or a private mode: an empty draft is better than a broken page.
    return { text: '', command: null, variant: null, preset: null, vacancy: null, vacancyTitle: null }
  }
}

export function patchChatDraft(key: string, patch: Partial<ChatDraft>): ChatDraft {
  const next = { ...readChatDraft(key), ...patch }
  try {
    localStorage.setItem(key, JSON.stringify(next))
  } catch {
    // Private mode: the draft lives in memory only.
  }
  return next
}

export function clearChatDraft(key: string) {
  try {
    localStorage.removeItem(key)
  } catch {
    // Private mode: nothing was stored.
  }
}
