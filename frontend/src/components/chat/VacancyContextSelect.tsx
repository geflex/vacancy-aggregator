import { Select } from '@mantine/core'
import { useState } from 'react'

import { useFeed } from '../../api/hooks'

interface Props {
  value: number | null
  /** The chosen vacancy's title from the chat or the picker: kept when the search changes. */
  title: string | null
  onChange: (id: number | null, title: string | null) => void
}

/**
 * The optional vacancy of a general chat's context (spec 051 §3.4). A vacancy list is thousands
 * long, so the options come from the feed's search instead of being loaded at once.
 */
export function VacancyContextSelect({ value, title, onChange }: Props) {
  const [search, setSearch] = useState('')
  const [opened, setOpened] = useState(false)
  const query = search.trim()
  const feed = useFeed(
    { q: query || undefined, visibility: 'all', show_archived: true },
    opened,
  )
  const items = feed.data?.pages.flatMap((page) => page.items) ?? []
  const options = items.map((item) => ({
    value: String(item.id),
    label: [item.title, item.metadata.company].filter(Boolean).join(' — '),
  }))
  const known = value !== null && options.some((option) => option.value === String(value))
  if (value !== null && !known) {
    options.unshift({ value: String(value), label: title ?? `Вакансия ${value}` })
  }
  return (
    <Select
      size="xs"
      label="Вакансия в контексте"
      w={300}
      searchable
      clearable
      placeholder="Не выбрана"
      value={value === null ? null : String(value)}
      data={options}
      searchValue={search}
      onSearchChange={setSearch}
      onDropdownOpen={() => setOpened(true)}
      onDropdownClose={() => setOpened(false)}
      nothingFoundMessage={query.length < 2 ? 'Начните вводить название' : 'Не найдено'}
      onChange={(picked) => {
        const item = options.find((option) => option.value === picked)
        onChange(picked ? Number(picked) : null, item?.label ?? null)
        setSearch('')
      }}
    />
  )
}
