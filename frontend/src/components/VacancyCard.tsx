import { ActionIcon, Anchor, Badge, Card, Group, Stack, Text, Tooltip } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { IconArrowForwardUp, IconClock, IconCopy, IconEdit, IconLinkPlus, IconExternalLink, IconEye, IconEyeOff, IconLanguage, IconTrash } from '@tabler/icons-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { useDeleteVacancy, useLanguageSettings, useSetHidden, useToday } from '../api/hooks'
import { confirmDeleteVacancy } from './DeleteVacancy'
import { ApplicationBadges, NotesPopover } from './Application'
import { CompanyApplicationsBadge } from './Company'
import { HideModal } from './HideModal'
import { HideStateBadges } from './HideReasons'
import { MatchBadge } from './MatchBadge'
import type { VacancyItem } from '../api/types'
import { DEADLINE_COLORS, deadlineBadge, deadlineHint, deadlineOf, deadlinePhrase } from '../lib/deadline'
import { PLATFORM_LABELS, asList, experienceLabel, formatSalary, valueLabel } from '../lib/format'
import { languageBadges, languageName } from '../lib/languages'
import { formatPlaces, usePlaceIndex } from '../lib/places'
import { publicationHint, publicationRange } from '../lib/publication'
import { vacancyLink } from '../lib/match'

export const ORIGIN_LABELS: Record<string, string> = {
  platform: 'площадка',
  extracted: 'из текста',
  llm: 'LLM',
  manual: 'вручную',
  mixed: 'смешано / из группы',
  missing: 'не задано',
}

export function MetaBadges({ md, origins }: { md: VacancyItem['metadata']; origins?: Record<string, string> }) {
  const language = useLanguageSettings()
  const withOrigin = (field: string, badge: ReactNode, key: string) => {
    const origin = origins?.[field]
    if (!origin) return badge
    return <Tooltip key={key} label={`Источник: ${ORIGIN_LABELS[origin] ?? origin}`}>{badge}</Tooltip>
  }
  // Spec 013 §4.1: specializations first; no employment, the minimal experience instead.
  const badges: ReactNode[] = []
  for (const s of asList(md.specialization)) badges.push(withOrigin('specialization', <Badge key={`sp-${s}`} variant="light" color="indigo" tt="none">{s}</Badge>, `sp-${s}`))
  for (const f of asList(md.work_format)) badges.push(withOrigin('work_format', <Badge key={`wf-${f}`} variant="light" color="teal">{valueLabel('work_format', f)}</Badge>, `wf-${f}`))
  if (md.seniority) badges.push(withOrigin('seniority', <Badge key="sen" variant="light" color="grape">{valueLabel('seniority', String(md.seniority))}</Badge>, 'sen'))
  const experience = experienceLabel(md.experience_min)
  if (experience) badges.push(withOrigin('experience_min', <Badge key="exp" variant="light" color="gray" tt="none">{experience}</Badge>, 'exp'))
  if (md.english_level) badges.push(withOrigin('english_level', <Badge key="en" variant="light" color="blue">EN {String(md.english_level)}</Badge>, 'en'))
  // The language of the text (spec 030 §6.1): all but the norm; not allowed ones in orange.
  for (const l of languageBadges(md.language, language.allowed)) {
    badges.push(
      <Tooltip key={`lang-${l.code}`} label={`Язык вакансии: ${languageName(l.code)}${l.allowed ? '' : ' — не из разрешённых'}`}>
        <Badge variant="light" color={l.allowed ? 'gray' : 'orange'} leftSection={<IconLanguage size={10} />}>{l.code}</Badge>
      </Tooltip>,
    )
  }
  return <>{badges}</>
}

type DeadlineSource = Pick<VacancyItem, 'last_publication' | 'published_at' | 'first_seen_at' | 'hidden' | 'stage'>

/** The apply deadline when it is close or past (spec 014 §3.1). */
export function DeadlineBadge({ v }: { v: DeadlineSource }) {
  const deadline = deadlineOf(v, useToday().data)
  const label = deadline && deadlineBadge(deadline)
  if (!deadline || !label) return null
  return (
    <Tooltip label={deadlineHint(deadline)}>
      <Badge size="sm" variant="light" color={DEADLINE_COLORS[deadline.status]} tt="none">{label}</Badge>
    </Tooltip>
  )
}

/** The compact deadline of the vacancy page: a clock and «ещё 9 дней» (spec 048 §6.2). */
export function DeadlineText({ v }: { v: DeadlineSource }) {
  const deadline = deadlineOf(v, useToday().data)
  if (!deadline) return null
  const color = deadline.status === 'ok' ? 'dimmed' : `${DEADLINE_COLORS[deadline.status]}.7`
  return (
    <Tooltip label={deadlineHint(deadline)}>
      <Group gap={4} wrap="nowrap" style={{ cursor: 'help' }}>
        <IconClock size={14} />
        <Text size="sm" c={color}>{deadlinePhrase(deadline)}</Text>
      </Group>
    </Tooltip>
  )
}

/** «ещё в N»: the linked duplicates; orange with a link icon while an auto link is unconfirmed
 * (spec 004 §3.3). A click opens the comparison with a member — the unconfirmed one first. */
export function GroupBadge({ v }: { v: VacancyItem }) {
  const pending = v.group_pending
  const props = {
    variant: pending ? 'light' : 'filled',
    size: 'sm',
    color: pending ? 'orange' : 'violet',
    leftSection: pending ? <IconLinkPlus size={10} /> : <IconCopy size={10} />,
    children: `ещё в ${v.group_size - 1}`,
  } as const
  const badge = v.compare_with !== null
    ? <Badge {...props} component={Link} to={`/compare?ids=${v.id},${v.compare_with}`} style={{ cursor: 'pointer' }} />
    : <Badge {...props} />
  return (
    <Tooltip multiline maw={320} label={pending
      ? 'Дубли слинкованы автоматически и не подтверждены — клик: сравнить и подтвердить или отклонить'
      : 'Слинкованные дубли в других источниках — клик: сравнить'}>
      {badge}
    </Tooltip>
  )
}

/** The feed's «Ранжировать по»: the card's link carries it to the vacancy page (spec 011 §6.6, B72). */
export interface RankBy { rank_by?: number; rank_document?: number }

export function VacancyCard({ v, extra, rank }: { v: VacancyItem; extra?: ReactNode; rank?: RankBy }) {
  const salary = formatSalary(v.metadata)
  const location = formatPlaces(v.metadata.place, v.metadata.location, usePlaceIndex()) // spec 022 §4.2
  const company = v.company ?? (v.metadata.company as string | undefined)
  const setHidden = useSetHidden()
  const [hiding, hidingHandlers] = useDisclosure()
  const remove = useDeleteVacancy()
  const today = useToday().data
  const manual = v.creation_method !== 'collected'
  // In the common feed a group's card is its canonical vacancy: only that one is deleted.
  const confirmDelete = () =>
    confirmDeleteVacancy({
      manual,
      ownApplication: v.stage !== null && !v.other_application,
      inGroup: v.group_size > 1,
      onConfirm: (exclude) => remove.mutate({ id: v.id, exclude, manual }),
    })
  return (
    <Card withBorder padding="md" opacity={v.hidden ? 0.55 : 1}>
      <HideModal vacancy={v} opened={hiding} onClose={hidingHandlers.close} />
      <Stack gap={6}>
        <Group justify="space-between" wrap="nowrap" align="start">
          <Group gap="xs" wrap="nowrap" align="center" style={{ minWidth: 0 }}>
            {v.is_new && <Badge size="xs" color="orange">новая</Badge>}
            <MatchBadge match={v.match} compact />
            <Anchor component={Link} to={vacancyLink(v.id, rank)} fw={600} lineClamp={2}>
              {v.title}
            </Anchor>
          </Group>
          <Group gap={6} wrap="nowrap">
            {v.notes.trim() && <NotesPopover notes={v.notes} className="va-card-action" />}
            <Tooltip label={v.hidden ? 'Показать в лентах' : 'Скрыть'}>
              <ActionIcon size="sm" variant="subtle" color="gray" className="va-card-action" loading={setHidden.isPending}
                onClick={() => (v.hidden ? setHidden.mutate({ id: v.id, hidden: false }) : hidingHandlers.open())}>
                {v.hidden ? <IconEye size={16} /> : <IconEyeOff size={16} />}
              </ActionIcon>
            </Tooltip>
            <Tooltip label={v.group_size > 1 ? 'Удалить (только эту вакансию группы)' : 'Удалить'}>
              <ActionIcon size="sm" variant="subtle" color="gray" className="va-card-action" loading={remove.isPending} onClick={confirmDelete}>
                <IconTrash size={16} />
              </ActionIcon>
            </Tooltip>
            {v.has_overrides && (
              <Tooltip label="Есть ручные правки"><span className="va-card-action"><IconEdit size={16} /></span></Tooltip>
            )}
            {v.url && (
              <Tooltip label="Открыть оригинал">
                <ActionIcon component="a" href={v.url} target="_blank" rel="noopener noreferrer" size="sm"
                  variant="subtle" color="gray" className="va-card-action" aria-label="Открыть оригинал">
                  <IconExternalLink size={16} />
                </ActionIcon>
              </Tooltip>
            )}
          </Group>
        </Group>
        <Group gap="xs">
          {company && (
            <Group gap={4} wrap="nowrap">
              {v.company_id !== null ? (
                // The company's vacancies in the common feed (spec 001 §8.1).
                <Anchor component={Link} to={`/?company=${v.company_id}`} size="sm" fw={500} c="inherit" underline="hover"
                  title="Вакансии компании в общей ленте">{company}</Anchor>
              ) : (
                <Text size="sm" fw={500}>{company}</Text>
              )}
              {v.company_notes.trim() && <NotesPopover notes={v.company_notes} label="Заметки о компании" />}
              <CompanyApplicationsBadge v={v} />
            </Group>
          )}
          {salary && <Text size="sm" c="green.7" fw={600}>{salary}</Text>}
          {location && <Text size="sm" c="dimmed">{location}</Text>}
        </Group>
        <Group gap={6}>
          <Tooltip label={`Лента источника «${v.source_name}»`}>
            <Badge variant="outline" size="sm" component={Link} to={`/feed/${v.source_id}`} style={{ cursor: 'pointer' }}>
              {v.platform === 'telegram' ? v.source_name : PLATFORM_LABELS[v.platform] ?? v.source_name}
            </Badge>
          </Tooltip>
          {v.followed_platform && (
            <Tooltip label="Данные взяты со страницы вакансии по ссылке из поста">
              <Badge variant="light" size="sm" color="cyan" leftSection={<IconArrowForwardUp size={10} />}>
                {PLATFORM_LABELS[v.followed_platform] ?? v.followed_platform}
              </Badge>
            </Tooltip>
          )}
          {v.group_size > 1 && <GroupBadge v={v} />}
          <HideStateBadges v={v} />
          {v.hidden && <Badge size="sm" color="gray" variant="outline">скрыта</Badge>}
          {v.is_archived && <Badge size="sm" color="gray">архив</Badge>}
          <MetaBadges md={v.metadata} origins={v.metadata_origins} />
          <ApplicationBadges v={v} />
          <DeadlineBadge v={v} />
          <Tooltip multiline maw={360} label={
            <Text size="sm" style={{ whiteSpace: 'pre-line' }}>
              {publicationHint(v.first_publication, v.last_publication)}
            </Text>
          }>
            <Text size="xs" c="dimmed" ml="auto">{publicationRange(v.first_publication.at, v.last_publication.at, today)}</Text>
          </Tooltip>
        </Group>
        {v.snippet && (
          <Text size="sm" c="dimmed" lineClamp={3}>
            {v.snippet}
          </Text>
        )}
        {extra}
      </Stack>
    </Card>
  )
}
