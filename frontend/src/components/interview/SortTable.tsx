import { firstDir } from '../../lib/interview'
import { clickHint, clickSort, type ColumnKind, type ColumnSort } from '../../lib/tableSort'
import { SortHeader } from '../CountSortHeader'

/** A header of a table with no order of its own (spec 001 §8.0): `kind` gives the hint and the
 * first direction; a third click turns the column's first direction back on. */
export function Header<K extends string>({ sort, setSort, by, label, kind, align }: {
  sort: ColumnSort<K>
  setSort: (s: ColumnSort<K>) => void
  by: K
  label: string
  kind: ColumnKind
  align?: 'left' | 'center' | 'right'
}) {
  const next = clickSort(sort, by, firstDir(kind), false) ?? sort
  return (
    <SortHeader label={label} order={sort.by === by ? sort.dir : null} align={align ?? (kind === 'text' ? 'left' : 'right')}
      hint={clickHint(next, kind)} onClick={() => setSort(next)} />
  )
}
