import { Select } from '@mantine/core'
import { useState } from 'react'

import { useFeed } from '../../api/hooks'
import type { ChatFilter } from '../../api/chat'

interface Props {
  value: ChatFilter
  /** The chosen vacancy's title when it is not among the searched items yet. */
  vacancyTitle: string | null
  onChange: (value: ChatFilter) => void
}

/**
 * The vacancy filter of the chat list (issue #211): all chats, the general ones, or one vacancy.
 * A vacancy list is thousands long, so its options come from the feed's search.
 */
export function ChatVacancyFilter({ value, vacancyTitle, onChange }: Props) {
  const [search, setSearch] = useState('')
  const [opened, setOpened] = useState(false)
  const query = search.trim()
  const feed = useFeed(
    { q: query || undefined, visibility: 'all', show_archived: true },
    opened,
  )
  const items = feed.data?.pages.flatMap((page) => page.items) ?? []
  const options = [
    { value: 'all', label: 'Все' },
    { value: 'none', label: 'Без вакансии' },
    ...items.map((item) => ({
      value: String(item.id),
      label: [item.title, item.metadata.company].filter(Boolean).join(' — '),
    })),
  ]
  const selected = String(value)
  if (typeof value === 'number' && !options.some((option) => option.value === selected)) {
    options.push({ value: selected, label: vacancyTitle ?? `Вакансия ${value}` })
  }
  return (
    <Select
      size="xs"
      label="Вакансия"
      searchable
      value={selected}
      data={options}
      searchValue={search}
      onSearchChange={setSearch}
      onDropdownOpen={() => setOpened(true)}
      onDropdownClose={() => setOpened(false)}
      nothingFoundMessage={query.length < 2 ? 'Начните вводить название' : 'Не найдено'}
      onChange={(picked) => {
        if (!picked) return
        onChange(picked === 'all' || picked === 'none' ? picked : Number(picked))
        setSearch('')
      }}
    />
  )
}
