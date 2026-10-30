/** The description's rendered text with positions back to the DOM (spec 008 §3, §4). */

export type Span = [number, number]

export interface TextMap {
  text: string
  nodes: { node: Text; start: number }[]
}

const isBlock = (el: Element) => !getComputedStyle(el).display.startsWith('inline')

/** Text nodes in order; a block boundary or `<br>` becomes `\n`, so `<li>Python</li><li>Go</li>` stay apart. */
export function buildTextMap(root: HTMLElement): TextMap {
  const blockOf = new Map<Element, Element>()
  const block = (node: Node): Element => {
    let el = node.parentElement ?? root
    const path: Element[] = []
    while (el !== root && !blockOf.has(el) && !isBlock(el)) {
      path.push(el)
      el = el.parentElement ?? root
    }
    const found = blockOf.get(el) ?? el
    for (const p of [...path, el]) blockOf.set(p, found)
    return found
  }
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT)
  const nodes: TextMap['nodes'] = []
  let text = ''
  let lastBlock: Element | null = null
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node instanceof HTMLBRElement) {
      text += '\n'
      continue
    }
    if (!(node instanceof Text) || !node.data) continue
    const b = block(node)
    if (lastBlock && b !== lastBlock && !text.endsWith('\n')) text += '\n'
    lastBlock = b
    nodes.push({ node, start: text.length })
    text += node.data
  }
  return { text, nodes }
}

/** A DOM range for text positions; separators map to the neighbouring node's edge. */
export function rangeOf(map: TextMap, [start, end]: Span): Range | null {
  const at = (offset: number, fromEnd: boolean): [Text, number] | null => {
    const nodes = map.nodes
    for (let i = 0; i < nodes.length; i++) {
      const { node, start: s } = nodes[i]
      const e = s + node.data.length
      if (offset < s) return fromEnd && i > 0 ? [nodes[i - 1].node, nodes[i - 1].node.data.length] : [node, 0]
      if (offset < e || (offset === e && fromEnd)) return [node, offset - s]
    }
    const last = nodes.at(-1)
    return last ? [last.node, last.node.data.length] : null
  }
  const a = at(start, false)
  const b = at(end, true)
  if (!a || !b) return null
  const range = document.createRange()
  range.setStart(...a)
  range.setEnd(...b)
  return range
}

/** The text position of a DOM boundary point (selection, caret). */
export function offsetOf(map: TextMap, container: Node, offset: number): number {
  if (container instanceof Text) {
    const entry = map.nodes.find((n) => n.node === container)
    if (entry) return entry.start + Math.min(offset, container.data.length)
  }
  const point = document.createRange()
  point.setStart(container, offset)
  const next = map.nodes.find((n) => point.comparePoint(n.node, 0) >= 0)
  return next ? next.start : map.text.length
}

const EDGE_PUNCT = ',.;:!?()«»"\'“”„'

/** The word at a position: non-space characters without surrounding punctuation (`C++`, `@hr_name`). */
export function wordAt(text: string, offset: number): Span | null {
  let start = offset
  let end = offset
  while (start > 0 && !/\s/.test(text[start - 1])) start--
  while (end < text.length && !/\s/.test(text[end])) end++
  while (start < end && EDGE_PUNCT.includes(text[start])) start++
  while (end > start && EDGE_PUNCT.includes(text[end - 1])) end--
  return end > start ? [start, end] : null
}

/** Trim the span to non-space characters. */
export function trimSpan(text: string, [start, end]: Span): Span {
  while (start < end && /\s/.test(text[start])) start++
  while (end > start && /\s/.test(text[end - 1])) end--
  return [start, end]
}

/** Spaces trimmed, repeated spaces and line breaks collapsed. */
export const normalizeFragment = (s: string) => s.trim().split(/\s+/).join(' ')

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

function allMatches(text: string, re: RegExp): Span[] {
  return [...text.matchAll(re)].filter((m) => m[0]).map((m) => [m.index, m.index + m[0].length])
}

/** A value as a separate "word": case ignored, spaces match any whitespace. */
export function findText(text: string, needle: string): Span[] {
  const parts = needle.trim().split(/\s+/).filter(Boolean)
  if (!parts.length) return []
  return allMatches(text, new RegExp(`(?<![\\p{L}\\p{N}])${parts.map(escape).join('\\s+')}(?![\\p{L}\\p{N}])`, 'giu'))
}

/** `250000` finds `250 000`, `250,000`, `250000` and `250k`/`250к`. */
export function findNumber(text: string, value: number): Span[] {
  if (!Number.isFinite(value)) return []
  const [int, frac] = String(Math.abs(value)).split('.')
  const groups = int.replace(/\B(?=(\d{3})+(?!\d))/g, ' ').split(' ')
  const alternatives = [`${groups.join('[ \\u00a0\\u202f.,]?')}${frac ? `[.,]${frac}` : ''}`]
  if (!frac && value % 1000 === 0 && value >= 1000) alternatives.push(`${value / 1000}\\s?[kкKК]`)
  return allMatches(text, new RegExp(`(?<![\\d.,])(?:${alternatives.join('|')})(?![\\d])`, 'gu'))
}

/** The first number of a fragment: `250 000`, `3,5`, `3k`/`3к` -> 3000. */
export function parseNumber(fragment: string): number | null {
  const m = fragment.match(/(\d{1,3}(?:[   .,]\d{3})+(?!\d)|\d+(?:[.,]\d+)?)(\s?(?:k|к|тыс)(?![a-zа-яё]))?/i)
  if (!m) return null
  const grouped = /[   .,]\d{3}$/.test(m[1]) && /^\d{1,3}(?:[   .,]\d{3})+$/.test(m[1])
  const number = grouped ? Number(m[1].replace(/[^\d]/g, '')) : Number(m[1].replace(',', '.'))
  return m[2] ? Math.round(number * 1000) : number
}

/** CSS Custom Highlight API: the description's DOM is never changed; no API — no highlight. */
export function paint(name: string, ranges: Range[], priority = 0) {
  if (typeof CSS === 'undefined' || !('highlights' in CSS)) return
  if (!ranges.length) {
    CSS.highlights.delete(name)
    return
  }
  const highlight = new Highlight(...ranges)
  highlight.priority = priority
  CSS.highlights.set(name, highlight)
}

export const within = ([s, e]: Span, [a, b]: Span) => s >= a && e <= b
export const overlaps = ([s, e]: Span, [a, b]: Span) => s < b && e > a
