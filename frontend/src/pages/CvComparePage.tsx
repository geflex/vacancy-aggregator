import {
  Alert,
  Anchor,
  Badge,
  Card,
  Divider,
  Group,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
} from '@mantine/core'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { useCvCompare, useCvVariants } from '../api/hooks'
import type { CvCompare, CvCompareSide } from '../api/types'
import { DivergenceReport } from '../components/cv/Divergence'
import { CvPreview } from '../components/cv/Preview'
import { EditsCompare } from '../components/cv/compare/EditsCompare'
import { OrderedComparison } from '../components/cv/compare/OrderedComparison'
import { ResumeTextDiff } from '../components/cv/compare/ResumeTextDiff'
import { EditsBadge } from '../components/cv/EditsBadge'
import { PageHeader } from '../components/PageHeader'
import { QueryStatus } from '../components/QueryStatus'

type Tab = 'summary' | 'side' | 'edits' | 'pdf'

const TABS: { value: Tab; label: string }[] = [
  { value: 'summary', label: 'Сводка' },
  { value: 'side', label: 'Рядом' },
  { value: 'edits', label: 'Правки' },
  { value: 'pdf', label: 'PDF' },
]

function SideSummary({ side }: { side: CvCompareSide }) {
  return (
    <Stack gap={4} style={{ minWidth: 0 }}>
      <Group gap="xs" wrap="nowrap">
        <Text fw={600} truncate>{side.name}</Text>
        <Badge size="sm" variant="light">{side.lang.toUpperCase()}</Badge>
        <EditsBadge count={side.own.count} summary={side.own.summary} />
      </Group>
      <Group gap="xs">
        {side.kind === 'variant' && side.id !== null && (
          <Anchor component={Link} to={`/cv/${side.id}`} size="sm">Открыть</Anchor>
        )}
        {side.inherited.count > 0 && (
          <Text size="xs" c="dimmed">унаследовано правок: {side.inherited.count}</Text>
        )}
        {side.errors.length > 0 && <Badge size="xs" color="red">ошибок: {side.errors.length}</Badge>}
        {side.warnings.length > 0 && <Badge size="xs" color="yellow">предупреждений: {side.warnings.length}</Badge>}
        {side.orphans.length > 0 && <Badge size="xs" color="orange">осиротевших: {side.orphans.length}</Badge>}
      </Group>
    </Stack>
  )
}

function SideIssues({ side }: { side: CvCompareSide }) {
  if (!side.errors.length && !side.orphans.length) return null
  return (
    <Stack gap={6}>
      {side.errors.length > 0 && (
        <Alert color="red" p="xs" title={`Ошибки — ${side.name}: PDF не соберётся`}>
          {side.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      {side.orphans.length > 0 && (
        <Alert color="orange" p="xs" title={`Правки без элемента — ${side.name}`}>
          {side.orphans.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
    </Stack>
  )
}

/** Both sides' PDFs side by side (spec 032 §5); for the base — its own file, not the variant's. */
function PdfCompare({ data }: { data: CvCompare }) {
  const leftId = data.left.id
  if (leftId === null) return null
  const leftUrl = `/api/cv/variants/${leftId}/pdf?download=false`
  const rightUrl = data.right.kind === 'base'
    ? `/api/cv/variants/${leftId}/base/pdf?download=false`
    : `/api/cv/variants/${data.right.id}/pdf?download=false`
  return (
    <SimpleGrid cols={{ base: 1, xl: 2 }} spacing="md">
      <Stack gap={4}>
        <Text size="sm" fw={500}>{data.left.name}</Text>
        <div className="pdf-compare"><CvPreview url={leftUrl} version={`${leftId}-${data.left.lang}`} /></div>
      </Stack>
      <Stack gap={4}>
        <Text size="sm" fw={500}>{data.right.name}</Text>
        <div className="pdf-compare">
          <CvPreview url={rightUrl} version={`${leftId}-${data.right.id ?? 'base'}-${data.right.lang}`} />
        </div>
      </Stack>
    </SimpleGrid>
  )
}

/** Comparing two resumes, or one and its base (spec 032 §5). */
export function CvComparePage() {
  const [params, setParams] = useSearchParams()
  const variants = useCvVariants()
  const [aligned, setAligned] = useState(false)
  const [diffMode, setDiffMode] = useState<'neutral' | 'own'>('neutral')
  const [onlyDiff, setOnlyDiff] = useState(false)

  const leftParam = Number(params.get('left'))
  const left = leftParam > 0 ? leftParam : null
  const rightParam = params.get('right') ?? 'base'
  const rightValue = Number(rightParam)
  const right: number | 'base' = rightParam === 'base' || !(rightValue > 0) ? 'base' : rightValue
  const tabParam = params.get('tab')
  const tab: Tab = TABS.some((t) => t.value === tabParam) ? (tabParam as Tab) : 'summary'
  const q = useCvCompare(left, right)

  const patch = (next: Record<string, string | undefined>) => {
    const copy = new URLSearchParams(params)
    for (const [field, value] of Object.entries(next)) {
      if (value === undefined) copy.delete(field)
      else copy.set(field, value)
    }
    setParams(copy, { replace: true })
  }

  const options = (variants.data ?? []).map((v) => ({ value: String(v.id), label: v.name }))
  const rightOptions = [
    { value: 'base', label: left === null ? 'Основа' : 'Основа выбранного варианта' },
    ...options.filter((o) => Number(o.value) !== left),
  ]

  const chooseLeft = (value: string | null) => {
    if (!value) return
    patch({ left: value, right: right === Number(value) ? 'base' : undefined })
  }

  if (left === null) {
    return (
      <Stack maw={1400}>
        <PageHeader>Сравнение резюме</PageHeader>
        <Card withBorder>
          <Stack gap="sm">
            <Text size="sm" c="dimmed">Выберите вариант слева — справа можно взять другой вариант или его основу.</Text>
            <Select
              label="Слева"
              placeholder={variants.data?.length ? 'Выберите вариант' : 'Резюме пока нет'}
              data={options}
              value={null}
              onChange={chooseLeft}
              disabled={!options.length}
              searchable
              w={360}
            />
          </Stack>
        </Card>
      </Stack>
    )
  }

  if (q.data === undefined) {
    return (
      <Stack maw={1400}>
        <PageHeader>Сравнение резюме</PageHeader>
        <QueryStatus query={q} />
      </Stack>
    )
  }
  const data = q.data
  const texts = diffMode === 'own' ? data.text_own : data.text_neutral

  return (
    <Stack gap="sm" maw={1400}>
      <PageHeader>Сравнение резюме</PageHeader>
      <Card withBorder>
        <Stack gap="sm">
          <Group align="flex-end" gap="md">
            <Select
              label="Слева"
              data={options}
              value={String(left)}
              onChange={chooseLeft}
              searchable
              style={{ flex: 1 }}
            />
            <Select
              label="Справа"
              data={rightOptions}
              value={right === 'base' ? 'base' : String(right)}
              onChange={(value) => value && patch({ right: value })}
              searchable
              style={{ flex: 1 }}
            />
          </Group>
          <Divider />
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
            <SideSummary side={data.left} />
            <SideSummary side={data.right} />
          </SimpleGrid>
        </Stack>
      </Card>

      {data.left.lang !== data.right.lang && (
        <Alert color="yellow" p="xs">
          Стороны на разных языках ({data.left.lang.toUpperCase()} и {data.right.lang.toUpperCase()}):
          «было → стало» сравнивает текст на двух языках.
        </Alert>
      )}

      <Group justify="space-between">
        <SegmentedControl
          size="xs"
          value={tab}
          onChange={(value) => patch({ tab: value })}
          data={TABS}
          style={{ alignSelf: 'flex-start' }}
        />
        {tab !== 'pdf' && (
          <Switch
            size="xs"
            label="Только различия"
            checked={onlyDiff}
            onChange={(e) => setOnlyDiff(e.currentTarget.checked)}
          />
        )}
      </Group>

      <Card withBorder>
        {tab === 'summary' && (
          <Stack gap="sm">
            <SideIssues side={data.left} />
            <SideIssues side={data.right} />
            <Group justify="space-between">
              <Text fw={600}>Чем отличаются резюме</Text>
              <Switch
                size="xs"
                label="Текст шаблонами сторон"
                checked={diffMode === 'own'}
                onChange={(e) => setDiffMode(e.currentTarget.checked ? 'own' : 'neutral')}
              />
            </Group>
            <DivergenceReport
              report={data.report}
              textDiff={<ResumeTextDiff left={texts.left} right={texts.right} onlyDiff={onlyDiff} />}
            />
          </Stack>
        )}

        {tab === 'side' && (
          <Stack gap="sm">
            <Group justify="space-between">
              <Text size="sm" c="dimmed">
                Одинаковые элементы соединены линией; выровнять их в одну строку — переключателем.
              </Text>
              <Switch
                size="xs"
                label="Выровнять порядок"
                checked={aligned}
                onChange={(e) => setAligned(e.currentTarget.checked)}
              />
            </Group>
            {data.lists.map((list) => (
              <OrderedComparison key={list.key} list={list} aligned={aligned} onlyDiff={onlyDiff} />
            ))}
          </Stack>
        )}

        {tab === 'edits' && <EditsCompare left={data.left} right={data.right} onlyDiff={onlyDiff} />}

        {tab === 'pdf' && <PdfCompare data={data} />}
      </Card>
    </Stack>
  )
}