import { Select } from '@mantine/core'
import type { SelectProps } from '@mantine/core'
import { useState } from 'react'

/**
 * A searchable picker that adds the chosen item to a list and stays empty: no value of its own,
 * and the typed text is cleared on a pick (a bare `Select` with `value={null}` keeps it).
 */
export function AddSelect({ onAdd, ...props }: Omit<SelectProps, 'value' | 'onChange' | 'searchable' | 'searchValue' | 'onSearchChange'> & {
  onAdd: (value: string) => void
}) {
  const [search, setSearch] = useState('')
  return (
    <Select {...props} searchable value={null} searchValue={search} onSearchChange={setSearch}
      onChange={(v) => {
        setSearch('')
        if (v) onAdd(v)
      }} />
  )
}
