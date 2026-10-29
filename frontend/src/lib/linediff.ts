import { diffArrays } from 'diff'

/** A piece of a line: `changed` — differs from the paired line on the other side. */
export interface Segment {
  text: string
  changed: boolean
}

/** One row of a side-by-side diff: a line on each side, `null` — no line there (filler). */
export interface Row {
  left: { n: number; segments: Segment[] } | null
  right: { n: number; segments: Segment[] } | null
  kind: 'same' | 'changed'
}

const norm = (line: string) => line.trim().replace(/\s+/g, ' ')

const TOKEN = /[\p{L}\p{N}]+|\s+|[^\p{L}\p{N}\s]+/gu
const isWord = (t: string) => /[\p{L}\p{N}]/u.test(t)

function common(a: string, b: string, fromEnd: boolean): number {
  let n = 0
  const max = Math.min(a.length, b.length)
  while (n < max && a.at(fromEnd ? -1 - n : n) === b.at(fromEnd ? -1 - n : n)) n++
  return n
}

/** Inner diff of a pair of lines by words, like VS Code: a word replaced by a word of the same
 * root shows only the differing part (Разраб[атывать] / Разраб[отка]); a space between two changes
 * joins them into one highlight. */
function inner(a: string, b: string): [Segment[], Segment[]] {
  const left: Segment[] = []
  const right: Segment[] = []
  const parts = diffArrays(a.match(TOKEN) ?? [], b.match(TOKEN) ?? [])
  for (let i = 0; i < parts.length; i++) {
    const p = parts[i]
    const next = parts[i + 1]
    if (p.removed && next?.added && p.value.length === 1 && next.value.length === 1 && isWord(p.value[0])) {
      const [x, y] = [p.value[0], next.value[0]]
      const head = common(x, y, false)
      const tail = Math.min(common(x, y, true), Math.min(x.length, y.length) - head)
      if (head >= 3) {
        left.push({ text: x.slice(0, head), changed: false }, { text: x.slice(head, x.length - tail), changed: true }, { text: x.slice(x.length - tail), changed: false })
        right.push({ text: y.slice(0, head), changed: false }, { text: y.slice(head, y.length - tail), changed: true }, { text: y.slice(y.length - tail), changed: false })
        i++
        continue
      }
    }
    const text = p.value.join('')
    const between = !p.added && !p.removed && !text.trim() && i > 0 && next && (next.added || next.removed)
    if (!p.added) left.push({ text, changed: !!p.removed || !!between })
    if (!p.removed) right.push({ text, changed: !!p.added || !!between })
  }
  return [left, right]
}

// jsdiff's diffWords counts only Latin letters as word characters: Cyrillic words fall apart.
const WORD = /[\p{L}\p{N}]+/gu

/** 0..1: how much of the two lines is the same, by words (any two sentences share most letters,
 * so characters would pair unrelated lines). */
function similarity(a: string, b: string): number {
  // Russian endings vary (сбор / сбора, автоматизировать / автоматизация): compare word stems.
  const stems = (text: string) => (text.toLowerCase().match(WORD) ?? []).map((w) => w.slice(0, 5))
  const x = stems(a)
  const y = stems(b)
  if (!x.length || !y.length) return 0
  const size = (words: string[]) => words.reduce((n, w) => n + w.length, 0)
  const same = diffArrays(x, y).reduce((n, p) => n + (p.added || p.removed ? 0 : size(p.value)), 0)
  return (2 * same) / (size(x) + size(y))
}

const PAIR_MIN = 0.3

/** Pair the lines of a changed block in order, maximizing the total similarity (like an aligned
 * merge view): unpaired lines get a filler on the other side. */
type Line = { line: string; n: number }

function align(a: Line[], b: Line[]): Row[] {
  const sim = a.map((x) => b.map((y) => similarity(x.line, y.line)))
  const best: number[][] = Array.from({ length: a.length + 1 }, () => Array(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      const pair = sim[i][j] >= PAIR_MIN ? sim[i][j] + best[i + 1][j + 1] : -1
      best[i][j] = Math.max(pair, best[i + 1][j], best[i][j + 1])
    }
  }
  const rows: Row[] = []
  let i = 0
  let j = 0
  const only = (side: 'left' | 'right') => {
    if (side === 'left') {
      rows.push({ left: { n: a[i].n, segments: [{ text: a[i].line, changed: false }] }, right: null, kind: 'changed' })
      i++
    } else {
      rows.push({ left: null, right: { n: b[j].n, segments: [{ text: b[j].line, changed: false }] }, kind: 'changed' })
      j++
    }
  }
  while (i < a.length && j < b.length) {
    if (sim[i][j] >= PAIR_MIN && best[i][j] === sim[i][j] + best[i + 1][j + 1]) {
      const [l, r] = inner(a[i].line, b[j].line)
      rows.push({ left: { n: a[i].n, segments: l }, right: { n: b[j].n, segments: r }, kind: 'changed' })
      i++
      j++
    } else if (best[i][j] === best[i + 1][j]) only('left')
    else only('right')
  }
  while (i < a.length) only('left')
  while (j < b.length) only('right')
  return rows
}

/** Side-by-side line diff like VS Code's: lines compared without edge whitespace, a changed block's
 * lines aligned to their most similar counterparts, changes inside a line highlighted. Blank lines
 * are left out: as equal lines they would cut every changed block into unrelated one-liners. */
export function sideBySide(leftText: string, rightText: string): Row[] {
  const lines = (text: string) =>
    text.split('\n').map((line, i) => ({ line, n: i + 1 })).filter(({ line }) => norm(line))
  const a = lines(leftText)
  const b = lines(rightText)
  const rows: Row[] = []
  let i = 0
  let j = 0
  let removed: typeof a = []
  let added: typeof b = []
  const flush = () => {
    rows.push(...align(removed, added))
    removed = []
    added = []
  }
  for (const part of diffArrays(a.map((x) => norm(x.line)), b.map((x) => norm(x.line)))) {
    const count = part.value.length
    if (part.removed) {
      removed.push(...a.slice(i, i + count))
      i += count
    } else if (part.added) {
      added.push(...b.slice(j, j + count))
      j += count
    } else {
      flush()
      for (let k = 0; k < count; k++, i++, j++) {
        rows.push({
          left: { n: a[i].n, segments: [{ text: a[i].line, changed: false }] },
          right: { n: b[j].n, segments: [{ text: b[j].line, changed: false }] },
          kind: 'same',
        })
      }
    }
  }
  flush()
  return rows
}
