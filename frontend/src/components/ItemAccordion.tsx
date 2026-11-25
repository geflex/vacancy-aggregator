import { Accordion, Group, Text } from '@mantine/core'
import type { ReactNode } from 'react'

/**
 * A list of items inside a card (spec 001 §8.0): a collapsed row is a title and a summary, with the
 * item's buttons on the right; rows are divided by lines; one item at a time is open, its fields
 * below the row. The open item is the caller's, so a new item can be opened at once. With `many`
 * several are open at once instead (the variant's «Только правки», spec 009 §10).
 */
export function ItemAccordion<T>({ items, keyOf, leading, title, summary, actions, children, value, onChange, many }: {
  items: T[]
  /** Before the chevron, outside the row's button (e.g. a checkbox). */
  leading?: (item: T, index: number) => ReactNode
  keyOf: (item: T, index: number) => string
  /** Empty — «placeholder» in the dimmed colour. */
  title: (item: T, index: number) => ReactNode
  summary: (item: T, index: number) => ReactNode
  actions: (item: T, index: number) => ReactNode
  children: (item: T, index: number) => ReactNode
  value: string | null
  onChange: (value: string | null) => void
  many?: { value: string[]; onChange: (value: string[]) => void }
}) {
  if (!items.length) return null
  const rows = items.map((item, i) => {
        const key = keyOf(item, i)
        return (
          <Accordion.Item key={key} value={key}>
            <Group wrap="nowrap" gap={4}>
              {leading?.(item, i)}
              <Accordion.Control>
                <Text size="sm" fw={500} truncate>{title(item, i)}</Text>
                <Text size="xs" c="dimmed" truncate>{summary(item, i)}</Text>
              </Accordion.Control>
              {actions(item, i)}
            </Group>
            <Accordion.Panel>{children(item, i)}</Accordion.Panel>
          </Accordion.Item>
        )
      })
  // Closed panels stay mounted: their fields keep a draft while another item is open (spec 001 §8.0).
  return many ? (
    <Accordion multiple keepMounted value={many.value} onChange={many.onChange} chevronPosition="left" className="va-item-accordion">
      {rows}
    </Accordion>
  ) : (
    <Accordion keepMounted value={value} onChange={onChange} chevronPosition="left" className="va-item-accordion">
      {rows}
    </Accordion>
  )
}
