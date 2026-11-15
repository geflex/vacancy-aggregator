import { ActionIcon, Alert, Anchor, Badge, Button, Chip, Group, Input, Stack, Text, Tooltip } from '@mantine/core'
import { IconRotate2, IconX } from '@tabler/icons-react'
import { Link } from 'react-router'

import { useKeepReturned, useSettings } from '../api/hooks'
import type { HideReason, VacancyItem } from '../api/types'
import { formatDate } from '../lib/format'
import { HIDE_REASONS, changeText, reasonLabel, returnPhrase, type HidingSettings } from '../lib/hideReasons'

/** Hiding reasons to pick (spec 029 §3.2) and whether the position will come back by itself. */
export function HideReasonsField({ value, onChange }: { value: HideReason[]; onChange: (v: HideReason[]) => void }) {
  const hiding = useSettings().data?.effective.hiding as HidingSettings | undefined
  return (
    <Input.Wrapper label="Что не подошло">
      <Chip.Group multiple value={value} onChange={(v) => onChange(v as HideReason[])}>
        <Group gap={6} mt={6}>
          {HIDE_REASONS.map((r) => <Chip key={r.key} value={r.key} size="xs">{r.label}</Chip>)}
        </Group>
      </Chip.Group>
      <Text size="xs" c="dimmed" mt={6}>{returnPhrase(value, hiding)}</Text>
    </Input.Wrapper>
  )
}

type HideState = Pick<VacancyItem, 'id' | 'hidden' | 'hide_reasons' | 'returned_at' | 'returned_changes'> & { hidden_auto?: boolean }

/** A hidden position — its reasons; a returned one — «Условия изменились» with the changes in a
 * tooltip and «Оставить» (spec 029 §3.2, §4.3). */
export function HideStateBadges({ v, returned = true }: { v: HideState; returned?: boolean }) {
  const keep = useKeepReturned()
  if (v.hidden) {
    const reasons = v.hide_reasons.map((r) => (
      <Badge key={r} variant="light" color="gray" size="sm" tt="none">скрыта: {reasonLabel(r).toLowerCase()}</Badge>
    ))
    // Hidden by the collector, not by the user (spec 030 §7).
    if (!v.hidden_auto) return reasons
    return [
      ...reasons,
      <Tooltip key="auto" label="Скрыта при сборе: вакансия не на разрешённом языке (настройки → «Язык вакансии»)" multiline maw={320}>
        <Badge variant="light" color="gray" size="sm" tt="none">скрыта автоматически</Badge>
      </Tooltip>,
    ]
  }
  if (!returned || !v.returned_at) return null
  const changes = (
    <Stack gap={2}>
      {v.returned_changes.map((c) => <Text key={`${c.vacancy_id}-${c.field}`} size="xs">{changeText(c)}</Text>)}
    </Stack>
  )
  return (
    <Tooltip label={changes} multiline maw={360}>
      <Badge variant="light" color="orange" size="sm" tt="none" leftSection={<IconRotate2 size={10} />}
        rightSection={
          <ActionIcon size={14} variant="transparent" color="orange" aria-label="Оставить" loading={keep.isPending}
            onClick={(e) => { e.preventDefault(); keep.mutate(v.id) }}>
            <IconX size={10} />
          </ActionIcon>
        }>
        условия изменились
      </Badge>
    </Tooltip>
  )
}

/** «Вернулась <дата>: …» above the description (spec 029 §4.3): what changed, links to the
 * revisions in «История на площадке», «Оставить». */
export function ReturnedNote({ v }: { v: HideState }) {
  const keep = useKeepReturned()
  if (v.hidden || !v.returned_at) return null
  return (
    <Alert color="orange" variant="light" icon={<IconRotate2 size={16} />} p="xs"
      title={`Вернулась ${formatDate(v.returned_at)}: работодатель изменил условия`}>
      <Stack gap={4}>
        {v.returned_changes.map((c) => (
          <Group key={`${c.vacancy_id}-${c.field}`} gap={6} wrap="nowrap">
            <Text size="sm">{changeText(c)}</Text>
            <Anchor component={Link} size="xs" to={`/vacancies/${c.vacancy_id}#revision-${c.revision_id}`}>
              {c.vacancy_id === v.id ? 'в истории' : 'в истории другой вакансии позиции'}
            </Anchor>
          </Group>
        ))}
        <Group>
          <Button size="compact-xs" variant="light" color="orange" loading={keep.isPending} onClick={() => keep.mutate(v.id)}>
            Оставить в ленте
          </Button>
        </Group>
      </Stack>
    </Alert>
  )
}
