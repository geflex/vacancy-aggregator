import { useState } from 'react'

// Sorting tables by a click on a column header, one column at a time (spec 001 §8.0).

export type SortDir = 'asc' | 'desc'
export interface ColumnSort<K extends string> { by: K; dir: SortDir }
/** What a column holds: decides the hint wording. */
export type ColumnKind = 'text' | 'number' | 'flag'

/**
 * A click on column `by`: another column → its `first` direction (the previous sort is dropped);
 * the same one → the reverse; once more → the table's own order (`null`) if it has one, else
 * `first` again.
 */
export function clickSort<K extends string>(cur: ColumnSort<K> | null, by: K, first: SortDir, ownOrder: boolean): ColumnSort<K> | null {
  if (!cur || cur.by !== by) return { by, dir: first }
  if (cur.dir === first) return { by, dir: first === 'asc' ? 'desc' : 'asc' }
  return ownOrder ? null : { by, dir: first }
}

const HINTS: Record<ColumnKind, Record<SortDir, string>> = {
  text: { asc: 'Сортировать от А до Я', desc: 'Сортировать от Я до А' },
  number: { asc: 'Сортировать по возрастанию', desc: 'Сортировать по убыванию' },
  flag: { asc: 'Сначала неотмеченные', desc: 'Сначала отмеченные' },
}

/** The header's hint: what the next click does. */
export function clickHint(next: ColumnSort<string> | null, kind: ColumnKind): string {
  return next ? HINTS[kind][next.dir] : 'Вернуть исходный порядок'
}

/** Order of a registry table by the number of vacancies; `null` — the registry's own order (007 §4). */
export type CountOrder = SortDir | null

export function useCountOrder() {
  const [order, setOrder] = useState<CountOrder>(null)
  return { order, cycle: () => setOrder(nextCountOrder) }
}

/** The registries' «Вакансий»: descending → ascending → the registry order. */
export function nextCountOrder(order: CountOrder): CountOrder {
  return clickSort(order && { by: 'count', dir: order }, 'count', 'desc', true)?.dir ?? null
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
