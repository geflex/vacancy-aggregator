import { useState } from 'react'

/** Order of a registry table by the number of vacancies; `null` — the registry's own order (007 §4). */
export type CountOrder = 'desc' | 'asc' | null

const NEXT: Record<'desc' | 'asc' | 'none', CountOrder> = { none: 'desc', desc: 'asc', asc: null }

export function useCountOrder() {
  const [order, setOrder] = useState<CountOrder>(null)
  return { order, cycle: () => setOrder((o) => NEXT[o ?? 'none']) }
}

/**
 * `items` sorted by `count` in `order`; ties keep the registry order. Items without a count
 * (`null`, e.g. «не навык») go last either way.
 */
export function sortByCount<T>(items: T[], order: CountOrder, count: (item: T) => number | null): T[] {
  if (!order) return items
  const sign = order === 'desc' ? -1 : 1
  return [...items].sort((a, b) => {
    const x = count(a)
    const y = count(b)
    if (x === null || y === null) return (x === null ? 1 : 0) - (y === null ? 1 : 0)
    return sign * (x - y)
  })
}
