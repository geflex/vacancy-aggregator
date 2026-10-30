import { useQuery } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'

import { api } from '../api/client'
import type { ExtractOut, Mention } from '../api/types'
import type { Span, TextMap } from '../lib/textmap'
import { buildTextMap, offsetOf, paint, rangeOf, trimSpan, wordAt } from '../lib/textmap'

/** A word clicked or a fragment selected in the description (spec 008 §3). */
export interface Pick {
  text: string
  span: Span
  word: boolean
  shift: boolean
}

export type PickHandler = (pick: Pick) => void

/** Highlight layers: the value (§4), picked fragments of a skill group (§5.2), mentions outside them (§5.3). */
export type Layer = 'value' | 'picked' | 'outside'

interface PickerState {
  map: TextMap | null
  setMap: (map: TextMap | null) => void
  /** Of `map.text`: where the extractor's values are mentioned. */
  mentions: Mention[]
  /** The editor in pick mode, if any. */
  handler: { current: PickHandler | null }
  active: boolean
  setHandler: (h: PickHandler | null) => void
  hover: Span[]
  setHover: (spans: Span[]) => void
  setLayer: (layer: Exclude<Layer, 'value'> | 'draft', spans: Span[]) => void
  /** The property being edited: undo is off meanwhile (§6). */
  editing: string | null
  setEditing: (name: string | null) => void
}

const PickerContext = createContext<PickerState | null>(null)

/** Null outside the vacancy card (the comparison screen edits without picking). */
export const usePicker = () => useContext(PickerContext)

export function extractText(text: string) {
  return api<ExtractOut>('/extract', { method: 'POST', json: { text } })
}

export function PickerProvider({ children }: { children: ReactNode }) {
  const [map, setMap] = useState<TextMap | null>(null)
  const handler = useRef<PickHandler | null>(null)
  const [active, setActive] = useState(false)
  const [hover, setHover] = useState<Span[]>([])
  const [layers, setLayers] = useState<Record<string, Span[]>>({})
  const [editing, setEditing] = useState<string | null>(null)
  const extracted = useQuery({
    queryKey: ['extract', map?.text],
    queryFn: () => extractText(map!.text),
    enabled: !!map?.text,
    staleTime: Infinity,
  })
  const setHandler = useCallback((h: PickHandler | null) => {
    handler.current = h
    setActive(!!h)
  }, [])
  const setLayer = useCallback(
    (layer: string, spans: Span[]) => setLayers((ls) => (JSON.stringify(ls[layer] ?? []) === JSON.stringify(spans) ? ls : { ...ls, [layer]: spans })),
    [],
  )

  // While editing, the draft is highlighted instead of the hovered property.
  const draft = layers.draft
  const value = editing ? draft : hover
  useEffect(() => {
    const ranges = (spans: Span[] | undefined) => (map ? (spans ?? []).map((s) => rangeOf(map, s)).filter((r) => r !== null) : [])
    paint('va-value', ranges(value), 1)
    paint('va-picked', ranges(layers.picked))
    paint('va-outside', ranges(layers.outside))
  }, [map, value, layers])
  useEffect(() => () => ['va-value', 'va-picked', 'va-outside'].forEach((n) => paint(n, [])), [])

  // Editing: scroll to the first occurrence when none is visible (hovering never scrolls).
  useEffect(() => {
    if (!editing || !map || !draft?.length) return
    const ranges = draft.map((s) => rangeOf(map, s)).filter((r) => r !== null)
    const root = map.nodes[0]?.node.parentElement?.closest<HTMLElement>('.vacancy-split-main')
    const scrolls = root && root.scrollHeight > root.clientHeight && getComputedStyle(root).overflowY !== 'visible'
    const view = scrolls ? root.getBoundingClientRect() : { top: 0, bottom: window.innerHeight }
    const visible = ranges.some((r) => {
      const rect = r.getBoundingClientRect()
      return rect.bottom > view.top && rect.top < view.bottom
    })
    if (!visible) ranges[0]?.startContainer.parentElement?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [editing, map, draft])

  const state = useMemo<PickerState>(
    () => ({
      map, setMap, mentions: extracted.data?.mentions ?? [], handler, active, setHandler,
      hover, setHover, setLayer, editing, setEditing,
    }),
    [map, extracted.data, active, setHandler, hover, setLayer, editing],
  )
  return <PickerContext value={state}>{children}</PickerContext>
}

/** The description in pick mode: a click takes the word, a selection — the fragment (spec 008 §3). */
export function PickableDescription({ contentKey, children }: { contentKey: string; children: ReactNode }) {
  const picker = usePicker()
  const root = useRef<HTMLDivElement>(null)
  const down = useRef<{ x: number; y: number } | null>(null)
  const setMap = picker?.setMap

  useLayoutEffect(() => {
    if (!setMap || !root.current) return
    setMap(buildTextMap(root.current))
    return () => setMap(null)
  }, [setMap, contentKey])

  if (!picker) return children
  const { map, handler, active } = picker

  const onMouseUp = (e: React.MouseEvent) => {
    const pick = handler.current
    if (!pick || !map || !root.current) return
    const selection = window.getSelection()
    if (selection && !selection.isCollapsed && root.current.contains(selection.anchorNode)) {
      const range = selection.getRangeAt(0)
      const span = trimSpan(map.text, [offsetOf(map, range.startContainer, range.startOffset), offsetOf(map, range.endContainer, range.endOffset)])
      selection.removeAllRanges()
      if (span[1] > span[0]) pick({ text: map.text.slice(...span), span, word: false, shift: e.shiftKey })
      return
    }
    // A click, not a drag that ended where it started.
    const start = down.current
    if (start && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 4) return
    const caret = caretAt(e.clientX, e.clientY)
    if (!caret || !root.current.contains(caret.node)) return
    const span = wordAt(map.text, offsetOf(map, caret.node, caret.offset))
    if (span) pick({ text: map.text.slice(...span), span, word: true, shift: e.shiftKey })
  }

  return (
    <div ref={root} className={active ? 'picking' : undefined}
      onMouseDown={(e) => (down.current = { x: e.clientX, y: e.clientY })}
      onMouseUp={onMouseUp}
      onClickCapture={(e) => active && (e.target as Element).closest('a') && e.preventDefault()}>
      {children}
    </div>
  )
}

function caretAt(x: number, y: number): { node: Node; offset: number } | null {
  if ('caretPositionFromPoint' in document) {
    const p = document.caretPositionFromPoint(x, y)
    return p ? { node: p.offsetNode, offset: p.offset } : null
  }
  const r = (document as Document & { caretRangeFromPoint?: (x: number, y: number) => Range | null }).caretRangeFromPoint?.(x, y)
  return r ? { node: r.startContainer, offset: r.startOffset } : null
}
