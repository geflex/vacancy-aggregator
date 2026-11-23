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

// Spaces stick to the token before them: as tokens of their own they would be matched across
// unrelated words and shift the alignment of the words around them.
const TOKEN = /[\p{L}\p{N}]+[^\S\n]*|\n|[^\S\n]+|[^\p{L}\p{N}\s]+[^\S\n]*/gu
const ONE_WORD = /^[\p{L}\p{N}]+[^\S\n]*$/u
const same = (x: string, y: string) => x.trimEnd().toLowerCase() === y.trimEnd().toLowerCase()

/** A run of a block diff: text both sides share, or what one side has instead of the other.
 * `keep`: part of a word matched letter by letter — not to be dissolved by the cleanup. */
type Run = { eq: string; keep?: boolean } | { del: string; ins: string }

function common(a: string, b: string, fromEnd: boolean): number {
  let n = 0
  const max = Math.min(a.length, b.length)
  while (n < max && a.at(fromEnd ? -1 - n : n) === b.at(fromEnd ? -1 - n : n)) n++
  return n
}

function push(runs: Run[], run: Run) {
  const last = runs.at(-1)
  if (last && 'eq' in last && 'eq' in run && !last.keep && !run.keep) last.eq += run.eq
  else if (last && 'del' in last && 'del' in run) {
    last.del += run.del
    last.ins += run.ins
  } else if ('eq' in run ? run.eq : run.del || run.ins) runs.push(run)
}

/** Like diff-match-patch's semantic cleanup: a shared bit no longer than the changes on both of
 * its sides is a coincidence («в», «и», a space), not a match — it becomes part of the change. */
function cleanup(runs: Run[]): Run[] {
  const size = (r: Run | undefined) => (r && 'del' in r ? Math.max(r.del.length, r.ins.length) : 0)
  for (let changed = true; changed; ) {
    changed = false
    const out: Run[] = []
    for (let i = 0; i < runs.length; i++) {
      const r = runs[i]
      if ('eq' in r && !r.keep && i > 0 && i < runs.length - 1 && r.eq.length <= size(runs[i - 1]) && r.eq.length <= size(runs[i + 1])) {
        push(out, { del: r.eq, ins: r.eq })
        changed = true
      } else push(out, 'eq' in r ? { ...r } : { ...r })
    }
    runs = out
  }
  return runs
}

/** Two different words as runs: only the differing part changed when they are similar —
 * Разраб[атывать] / Разраб[отка], [О]фициальное / [о]фициальное; `null` when they are not. */
function wordRuns(x: string, y: string): Run[] | null {
  if (x[0] !== y[0] && x[0]?.toLowerCase() === y[0]?.toLowerCase()) {
    const rest = x.length > 1 && y.length > 1 ? wordRuns(x.slice(1), y.slice(1)) : null
    return rest && [{ del: x[0], ins: y[0] }, ...rest]
  }
  const head = common(x, y, false)
  const tail = Math.min(common(x, y, true), Math.min(x.length, y.length) - head)
  if (head + tail < 3 || 2 * (head + tail) < Math.min(x.length, y.length)) return null
  return [
    { eq: x.slice(0, head), keep: true },
    { del: x.slice(head, x.length - tail), ins: y.slice(head, y.length - tail) },
    { eq: x.slice(x.length - tail), keep: true },
  ]
}

/** After the cleanup: a word replaced by a similar one shows only the differing part. */
function refine(runs: Run[]): Run[] {
  const out: Run[] = []
  for (const r of runs) {
    const parts = 'del' in r && ONE_WORD.test(r.del) && ONE_WORD.test(r.ins) ? wordRuns(r.del, r.ins) : null
    for (const part of parts ?? [r]) push(out, part)
  }
  return out
}

const stem = (t: string) => (ONE_WORD.test(t) && t.trimEnd().length >= 4 ? t.toLowerCase().slice(0, 4) : null)

/** A replaced stretch of tokens: words with the same stem (Разрабатывать / Разработка) are
 * matched letter by letter, the rest is changed. */
function replaced(a: string[], b: string[]): Run[] {
  const runs: Run[] = []
  let i = 0
  let j = 0
  for (const p of diffArrays(a, b, { comparator: (x, y) => stem(x) !== null && stem(x) === stem(y) })) {
    const n = p.value.length
    if (p.added) push(runs, { del: '', ins: b.slice(j, (j += n)).join('') })
    else if (p.removed) push(runs, { del: a.slice(i, (i += n)).join(''), ins: '' })
    else for (let t = 0; t < n; t++, i++, j++) (wordRuns(a[i], b[j]) ?? [{ del: a[i], ins: b[j] }]).forEach((r) => push(runs, r))
  }
  return runs
}

/** Runs of a token diff; tokens compare case-insensitively (VS Code finds «фициальное» in
 * «Официальное» / «официальное»), a case difference is then marked letter by letter, and a word
 * replaced by a single similar word too. */
function tokenRuns(a: string[], b: string[]): Run[] {
  const runs: Run[] = []
  let i = 0
  let j = 0
  const parts = diffArrays(a, b, { comparator: same })
  for (let k = 0; k < parts.length; k++) {
    const p = parts[k]
    const n = p.value.length
    if (!p.added && !p.removed) {
      for (let t = 0; t < n; t++, i++, j++) {
        for (const r of a[i] === b[j] ? [{ eq: a[i] }] : wordRuns(a[i], b[j]) ?? [{ del: a[i], ins: b[j] }]) push(runs, r)
      }
      continue
    }
    const next = parts[k + 1]
    if (p.removed && next?.added && n === 1 && next.value.length === 1 && ONE_WORD.test(a[i]) && ONE_WORD.test(b[j])) {
      const word = wordRuns(a[i], b[j])
      if (word) {
        word.forEach((r) => push(runs, r))
        i++
        j++
        k++
        continue
      }
    }
    if (p.removed && next?.added) {
      // What one side has instead of the other: words of the same root still pair up.
      replaced(a.slice(i, (i += n)), b.slice(j, (j += next.value.length))).forEach((r) => push(runs, r))
      k++
    } else if (p.removed) push(runs, { del: a.slice(i, (i += n)).join(''), ins: '' })
    else push(runs, { del: '', ins: b.slice(j, (j += n)).join('') })
  }
  return runs
}

/** Highlights of a changed block, like VS Code: the block's text is compared as a whole (by
 * words), so a line split into several on the other side still shows what they share; the result
 * is cut back into the lines of each side. */
function blockDiff(a: string[], b: string[]): [Segment[][], Segment[][]] {
  const runs = tokenRuns(a.join('\n').match(TOKEN) ?? [], b.join('\n').match(TOKEN) ?? [])
  const left: Segment[][] = [[]]
  const right: Segment[][] = [[]]
  const add = (lines: Segment[][], text: string, changed: boolean) =>
    text.split('\n').forEach((piece, k) => {
      if (k > 0) lines.push([])
      if (piece) lines.at(-1)!.push({ text: piece, changed })
    })
  for (const r of refine(cleanup(runs))) {
    if ('eq' in r) {
      add(left, r.eq, false)
      add(right, r.eq, false)
    } else {
      add(left, r.del, true)
      add(right, r.ins, true)
    }
  }
  return [left.map(untrim), right.map(untrim)]
}

/** Spaces at the edges of a line are not a change (they are not compared either). */
function untrim(line: Segment[]): Segment[] {
  const out: Segment[] = []
  line.forEach((seg, k) => {
    const lead = k === 0 && seg.changed ? seg.text.length - seg.text.trimStart().length : 0
    const trail = k === line.length - 1 && seg.changed ? seg.text.length - seg.text.trimEnd().length : 0
    if (lead) out.push({ text: seg.text.slice(0, lead), changed: false })
    const body = seg.text.slice(lead, seg.text.length - trail)
    if (body) out.push({ text: body, changed: seg.changed })
    if (trail && body) out.push({ text: seg.text.slice(seg.text.length - trail), changed: false })
  })
  return out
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

type Line = { line: string; n: number }

/** Pair the lines of a changed block in order, maximizing the total similarity (like an aligned
 * merge view): unpaired lines get a filler on the other side. */
function align(a: Line[], b: Line[]): Row[] {
  const [segA, segB] = blockDiff(a.map((x) => x.line), b.map((x) => x.line))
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
      rows.push({ left: { n: a[i].n, segments: segA[i] }, right: null, kind: 'changed' })
      i++
    } else {
      rows.push({ left: null, right: { n: b[j].n, segments: segB[j] }, kind: 'changed' })
      j++
    }
  }
  while (i < a.length && j < b.length) {
    if (sim[i][j] >= PAIR_MIN && best[i][j] === sim[i][j] + best[i + 1][j + 1]) {
      rows.push({ left: { n: a[i].n, segments: segA[i] }, right: { n: b[j].n, segments: segB[j] }, kind: 'changed' })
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
 * lines aligned to their most similar counterparts, changes highlighted across the block. Blank lines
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

/** A changed field's words, one line per side: what differs is marked, the rest reads as text
 * (spec 032 §3.2). The same tokenizer as the line diff above, so Cyrillic words do not fall apart. */
export function inlineDiff(leftText: string, rightText: string): { left: Segment[]; right: Segment[] } {
  const [left, right] = blockDiff([leftText], [rightText])
  const join = (lines: Segment[][]): Segment[] =>
    lines.flatMap((segments, i) => (i ? [{ text: '\n', changed: false }, ...segments] : segments))
  return { left: join(left), right: join(right) }
}
