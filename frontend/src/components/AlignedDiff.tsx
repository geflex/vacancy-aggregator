import { Text } from '@mantine/core'
import { useMemo } from 'react'

import { type Row, sideBySide } from '../lib/linediff'

/** Lines aligned side by side, changes inside a line highlighted (like VS Code's diff, 006 §4). */
export function AlignedDiff({ left, right, onlyDiff = false, headers }: {
  left: string
  right: string
  /** Only changed rows: no unchanged context (spec 032 §3.2). */
  onlyDiff?: boolean
  /** Column captions («Было» / «Стало»), e.g. a single field's change (spec 037 §5.1). */
  headers?: [string, string]
}) {
  const rows = useMemo(() => {
    const all = sideBySide(left, right)
    return onlyDiff ? all.filter((row) => row.kind !== 'same') : all
  }, [left, right, onlyDiff])
  const cell = (line: Row['left'], side: 'left' | 'right', kind: Row['kind']) => {
    if (!line) return [<td key={`${side}n`} className="ld-num ld-filler" />, <td key={side} className="ld-filler" />]
    return [
      <td key={`${side}n`} className="ld-num">{line.n}</td>,
      <td key={side} className={kind === 'changed' ? `ld-${side}` : undefined}>
        {line.segments.map((s, i) => <span key={i} className={s.changed ? `ld-${side}-mark` : undefined}>{s.text}</span>)}
      </td>,
    ]
  }
  if (!rows.length) return <Text size="sm" c="dimmed">{onlyDiff ? 'Различий в тексте нет' : 'Описаний нет'}</Text>
  return (
    <table className="line-diff">
      <colgroup><col width={36} /><col /><col width={36} /><col /></colgroup>
      {headers && (
        <thead>
          <tr>
            <th className="ld-num" />
            <th className="ld-head">{headers[0]}</th>
            <th className="ld-num" />
            <th className="ld-head">{headers[1]}</th>
          </tr>
        </thead>
      )}
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>
            {cell(r.left, 'left', r.kind)}
            {cell(r.right, 'right', r.kind)}
          </tr>
        ))}
      </tbody>
    </table>
  )
}