import { ActionIcon, Group, Text, TextInput, Textarea, Tooltip } from '@mantine/core'
import { IconArrowDown, IconArrowUp, IconTrash } from '@tabler/icons-react'
import type { ReactNode } from 'react'

import type { CvText } from '../../api/types'

type BiTextProps = {
  label?: ReactNode
  value: CvText | null | undefined
  onChange: (value: CvText) => void
  multiline?: boolean
  description?: ReactNode
  placeholder?: { ru?: string; en?: string }
}

/** A bilingual text: RU and EN side by side (spec 009 §10). */
export function BiText({ label, value, onChange, multiline, description, placeholder }: BiTextProps) {
  const field = (lang: 'ru' | 'en') => {
    const props = {
      size: 'xs' as const,
      value: value?.[lang] ?? '',
      placeholder: placeholder?.[lang] ?? lang.toUpperCase(),
      onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
        onChange({ ...value, [lang]: e.currentTarget.value || null }),
      leftSection: <Text size="xs" c="dimmed">{lang.toUpperCase()}</Text>,
      leftSectionWidth: 30,
      style: { flex: 1 },
    }
    return multiline ? <Textarea {...props} autosize minRows={2} /> : <TextInput {...props} />
  }
  return (
    <div>
      {label && <Text size="sm" fw={500} mb={2}>{label}</Text>}
      <Group gap="xs" align="flex-start" wrap="nowrap">
        {field('ru')}
        {field('en')}
      </Group>
      {description && <Text size="xs" c="dimmed" mt={2}>{description}</Text>}
    </div>
  )
}

/** Up, down, delete for an item of a list. */
export function ItemActions({ index, count, onMove, onDelete }: {
  index: number
  count: number
  onMove: (from: number, to: number) => void
  onDelete?: () => void
}) {
  return (
    <Group gap={2} wrap="nowrap">
      <ActionIcon size="sm" variant="subtle" disabled={index === 0} onClick={() => onMove(index, index - 1)}>
        <IconArrowUp size={14} />
      </ActionIcon>
      <ActionIcon size="sm" variant="subtle" disabled={index === count - 1} onClick={() => onMove(index, index + 1)}>
        <IconArrowDown size={14} />
      </ActionIcon>
      {onDelete && (
        <Tooltip label="Удалить">
          <ActionIcon size="sm" variant="subtle" color="red" onClick={onDelete}><IconTrash size={14} /></ActionIcon>
        </Tooltip>
      )}
    </Group>
  )
}

export function YearsHint() {
  return <>«{'{years}'}» — общий стаж в годах из дат компаний.</>
}
