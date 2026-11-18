import { Badge, Group, Table, Text } from '@mantine/core'
import { Fragment, useLayoutEffect, useRef, useState } from 'react'

import type { CvCompareList, CvCompareListItem } from '../../../api/types'

/** A list item; `only` — it has no counterpart on the other side (spec 032 §3.4). */
function ItemBody({ item, only }: { item: CvCompareListItem; only?: 'left' | 'right' }) {
  return (
    <Group gap={6} wrap="nowrap" align="flex-start">
      <Text size="sm" style={{ minWidth: 0 }}>{item.text}</Text>
      {item.changed && <Badge size="xs" variant="light" color="blue" style={{ flexShrink: 0 }}>изменено</Badge>}
      {only && (
        <Badge size="xs" variant="light" color="gray" style={{ flexShrink: 0 }}>
          только {only === 'left' ? 'слева' : 'справа'}
        </Badge>
      )}
    </Group>
  )
}

const cellClass = (changed: boolean, hovered: boolean) =>
  `cv-compare-cell${changed ? ' is-changed' : ''}${hovered ? ' is-hovered' : ''}`

/** Aligned: the element both sides have is one row, even when its place in the lists differs. */
function AlignedRows({ list }: { list: CvCompareList }) {
  const [hovered, setHovered] = useState<string | null>(null)
  return (
    <Table.ScrollContainer minWidth={640}>
      <div className="cv-compare-grid">
        {list.rows.map((row) => (
          <Fragment key={row.key}>
            <div
              className={cellClass(!!row.left?.changed, hovered === row.key)}
              onMouseEnter={() => setHovered(row.key)}
              onMouseLeave={() => setHovered(null)}
            >
              {row.left
                ? <ItemBody item={row.left} />
                : row.right && <Text size="xs" c="dimmed">только справа</Text>}
            </div>
            <div
              className={cellClass(!!row.right?.changed, hovered === row.key)}
              onMouseEnter={() => setHovered(row.key)}
              onMouseLeave={() => setHovered(null)}
            >
              {row.right
                ? <ItemBody item={row.right} />
                : row.left && <Text size="xs" c="dimmed">только слева</Text>}
            </div>
          </Fragment>
        ))}
      </div>
    </Table.ScrollContainer>
  )
}

/** As is: each side in its own order, the same element joined by a line (spec 032 §3.4). */
function LinkedColumns({ list }: { list: CvCompareList }) {
  const host = useRef<HTMLDivElement>(null)
  const leftRefs = useRef(new Map<string, HTMLDivElement>())
  const rightRefs = useRef(new Map<string, HTMLDivElement>())
  const [paths, setPaths] = useState<{ key: string; d: string }[]>([])
  const [hovered, setHovered] = useState<string | null>(null)

  useLayoutEffect(() => {
    const measure = () => {
      const box = host.current
      if (!box) return
      const base = box.getBoundingClientRect()
      const out: { key: string; d: string }[] = []
      for (const [key, left] of leftRefs.current) {
        const right = rightRefs.current.get(key)
        if (!right) continue
        const a = left.getBoundingClientRect()
        const b = right.getBoundingClientRect()
        const x1 = a.right - base.left
        const y1 = a.top + a.height / 2 - base.top
        const x2 = b.left - base.left
        const y2 = b.top + b.height / 2 - base.top
        const bend = Math.max(14, (x2 - x1) / 2)
        out.push({ key, d: `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}` })
      }
      setPaths(out)
    }
    measure()
    const observer = new ResizeObserver(measure)
    if (host.current) observer.observe(host.current)
    return () => observer.disconnect()
  }, [list])

  const leftKeys = new Set(list.left.map((i) => i.key))
  const rightKeys = new Set(list.right.map((i) => i.key))
  const ref = (side: 'left' | 'right', key: string) => (el: HTMLDivElement | null) => {
    const store = side === 'left' ? leftRefs.current : rightRefs.current
    if (el) store.set(key, el)
    else store.delete(key)
  }
  const column = (side: 'left' | 'right') => {
    const items = side === 'left' ? list.left : list.right
    const other = side === 'left' ? rightKeys : leftKeys
    return (
      <div className="cv-compare-column">
        {items.map((item) => (
          <div
            key={item.key}
            ref={ref(side, item.key)}
            className={cellClass(item.changed, hovered === item.key)}
            onMouseEnter={() => setHovered(item.key)}
            onMouseLeave={() => setHovered(null)}
          >
            <ItemBody item={item} only={other.has(item.key) ? undefined : side} />
          </div>
        ))}
      </div>
    )
  }
  return (
    <Table.ScrollContainer minWidth={720}>
      <div ref={host} className="cv-compare-lines-host">
        <svg className="cv-compare-lines" aria-hidden>
          {paths.map((p) => (
            <path key={p.key} d={p.d} className={hovered === p.key ? 'is-hovered' : undefined} />
          ))}
        </svg>
        {column('left')}
        {column('right')}
      </div>
    </Table.ScrollContainer>
  )
}

/** One ordered list: aligned rows or each side's own order with the lines. */
export function SideBySide({ list, aligned }: { list: CvCompareList; aligned: boolean }) {
  return aligned ? <AlignedRows list={list} /> : <LinkedColumns list={list} />
}