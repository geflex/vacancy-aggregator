import { Alert, Anchor, Badge, Button, Card, Collapse, Group, Stack, Text, Textarea, Title, Tooltip } from '@mantine/core'
import { IconBuilding } from '@tabler/icons-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'

import { useEditCompany } from '../api/hooks'
import type { CompanyApplication, VacancyDetail, VacancyItem } from '../api/types'
import { OUTCOME_COLORS, STAGE_COLORS, useLabels } from '../lib/applications'
import { formatDay, plural } from '../lib/format'

/** «этап, итог» of an application: the outcome when there is one. */
function useApplicationState() {
  const labels = useLabels()
  return (a: CompanyApplication) => (a.outcome ? labels.outcome(a.outcome) : labels.stage(a.stage))
}

/** «N откл.» next to the company in the feed and on the board (spec 021 §4.3). */
export function CompanyApplicationsBadge({ v }: { v: VacancyItem }) {
  const state = useApplicationState()
  const last = v.company_last_application
  if (!v.company_applications || !last) return null
  return (
    <Tooltip
      multiline
      w={280}
      label={`${plural(v.company_applications, 'отклик', 'отклика', 'откликов')} в эту компанию на другие вакансии; последний — ${formatDay(last.applied_at)}, ${state(last)}: «${last.title}»`}
    >
      <Badge size="sm" variant="light" color={last.outcome ? (OUTCOME_COLORS[last.outcome] ?? 'gray') : 'blue'} leftSection={<IconBuilding size={11} />}>
        {v.company_applications} откл.
      </Badge>
    </Tooltip>
  )
}

/** Applications to the company, the latest first (spec 021 §4.3). */
export function CompanyApplications({ items }: { items: CompanyApplication[] }) {
  const labels = useLabels()
  if (!items.length) return <Text size="sm" c="dimmed">Откликов в компанию нет</Text>
  return (
    <Stack gap={4}>
      {items.map((a) => (
        <Group key={a.vacancy_id} gap="xs" wrap="nowrap">
          <Text size="xs" c="dimmed" w={90} style={{ flexShrink: 0 }}>{formatDay(a.applied_at)}</Text>
          <Anchor component={Link} to={`/vacancies/${a.vacancy_id}`} size="sm" lineClamp={1} style={{ flex: 1 }}>{a.title}</Anchor>
          <Badge size="xs" variant="filled" color={STAGE_COLORS[a.stage] ?? 'gray'}>{labels.stage(a.stage)}</Badge>
          {a.outcome && <Badge size="xs" variant="outline" color={OUTCOME_COLORS[a.outcome] ?? 'gray'}>{labels.outcome(a.outcome)}</Badge>}
        </Group>
      ))}
    </Stack>
  )
}

/** Render with `key={companyId}`; follows a save from elsewhere unless edited (like vacancy notes). */
export function CompanyNotesEditor({ companyId, notes, onDirtyChange }: {
  companyId: number
  notes: string
  /** A dialog around the editor asks before closing with this draft (spec 001 §8.0). */
  onDirtyChange?: (dirty: boolean) => void
}) {
  const edit = useEditCompany()
  const [draft, setDraft] = useState(notes)
  const [saved, setSaved] = useState(notes)
  if (notes !== saved) {
    setSaved(notes)
    if (draft === saved) setDraft(notes)
  }
  const dirty = draft !== notes
  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])
  return (
    <Stack gap={4}>
      <Textarea autosize minRows={2} maxRows={15} placeholder="Заметки о компании — общие для всех её вакансий"
        value={draft} onChange={(e) => setDraft(e.currentTarget.value)} />
      {dirty && (
        <Group gap="xs" justify="end">
          <Button size="compact-xs" variant="subtle" onClick={() => setDraft(notes)}>Отмена</Button>
          <Button size="compact-xs" loading={edit.isPending} onClick={() => edit.mutate({ op: 'patch', id: companyId, notes: draft })}>
            Сохранить
          </Button>
        </Group>
      )}
    </Stack>
  )
}

/** The card's «Компания» block (spec 021 §4.3): the company, its notes and applications to it. */
export function CompanyBlock({ vacancy }: { vacancy: VacancyDetail }) {
  if (vacancy.company_id === null || !vacancy.company) return null
  const others = vacancy.company_names.filter((n) => n !== vacancy.company)
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs" wrap="nowrap">
        <Group gap="xs" wrap="nowrap">
          <Title order={5}>Компания</Title>
          <Anchor component={Link} to={`/?company=${vacancy.company_id}`} size="sm" fw={500}>
            {vacancy.company}
          </Anchor>
        </Group>
        <Anchor component={Link} to={`/settings/companies?company=${vacancy.company_id}`} size="xs" c="dimmed">в реестре</Anchor>
      </Group>
      {others.length > 0 && <Text size="xs" c="dimmed" mb="xs">Также: {others.join(' · ')}</Text>}
      <CompanyNotesEditor key={vacancy.company_id} companyId={vacancy.company_id} notes={vacancy.company_notes} />
      <Text size="sm" fw={500} mt="sm" mb={4}>Отклики в эту компанию</Text>
      <CompanyApplications items={vacancy.company_applications_list} />
    </Card>
  )
}

/** Over the application form: the company was already applied to (spec 021 §4.3). Does not block. */
export function CompanyWarning({ vacancy }: { vacancy: VacancyDetail }) {
  const state = useApplicationState()
  const [open, setOpen] = useState(false)
  const items = vacancy.company_applications_list
  if (!items.length) return null
  const last = items[0]
  return (
    <Alert color="yellow" variant="light" p="xs">
      <Text size="sm">
        В эту компанию уже {plural(items.length, 'отклик', 'отклика', 'откликов')}, последний — {formatDay(last.applied_at)}, {state(last)}.{' '}
        <Anchor component="button" type="button" size="sm" onClick={() => setOpen((o) => !o)}>{open ? 'Скрыть' : 'Показать'}</Anchor>
      </Text>
      <Collapse expanded={open} mt={open ? 'xs' : 0}>
        <CompanyApplications items={items} />
      </Collapse>
    </Alert>
  )
}
