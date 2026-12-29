import { PurposeModal, PurposeButton } from '../Purpose'
import {
  ActionIcon,
  Anchor,
  Badge,
  Group,
  HoverCard,
  Menu,
  Stack,
  Text,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import {
  IconArrowsLeftRight,
  IconCamera,
  IconCameraPlus,
  IconCopy,
  IconDots,
  IconDownload,
  IconFileCv,
  IconTarget,
  IconFileText,
  IconFileTypography,
  IconGitBranch,
  IconTrash,
} from '@tabler/icons-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import {
  useCreateCvDocument,
  useCvVariants,
  useDeleteCvDocument,
  useDeleteCvFile,
  useDeleteCvSnapshot,
  useDeleteCvVariant,
} from '../../../api/hooks'
import type { CvLibraryItem, CvLibraryKind } from '../../../api/types'
import { CopyVariantModal } from '../CopyVariantModal'
import { EditsBadge } from '../EditsBadge'
import { SnapshotCopyModal } from '../Divergence'
import { TakeSnapshotModal } from '../TakeSnapshotModal'
import { OUTCOME_COLORS, STAGE_COLORS, useLabels } from '../../../lib/applications'
import { formatDate, formatDay, plural } from '../../../lib/format'
import { editable, itemPath } from './query'
import type { RowActions } from './query'
import { ExternalCvsBadge } from '../ExternalCvsBadge'

// --- rows ----------------------------------------------------------------------------------------

export function KindIcon({ kind }: { kind: CvLibraryKind }) {
  if (kind === 'variant') 
    return <Tooltip label="Вариант"><IconFileCv style={{flexShrink: 0}} size={16} color="var(--mantine-color-blue-6)" /></Tooltip>
  if (kind === 'snapshot') return <Tooltip label="Снимок — не меняется"><IconCamera style={{flexShrink: 0}} size={16} color="var(--mantine-color-teal-6)" /></Tooltip>
  if (kind === 'document') return <Tooltip label="TeX-документ — свёрстан вручную"><IconFileTypography style={{flexShrink: 0}} size={16} color="var(--mantine-color-violet-6)" /></Tooltip>
  return <Tooltip label="Файл"><IconFileText style={{flexShrink: 0}} size={16} color="var(--mantine-color-gray-6)" /></Tooltip>
}

/** «N · дальше: M · оффер: K» with the applications on hover (spec 016 §5.3). */
export function Applications({ item, compact = false }: { item: CvLibraryItem; compact?: boolean }) {
  const labels = useLabels()
  if (!item.applications_count) return null
  const parts = [compact ? String(item.applications_count) : `откликов: ${item.applications_count}`]
  if (item.advanced_count) parts.push(`дальше: ${item.advanced_count}`)
  if (item.offer_count) parts.push(`оффер: ${item.offer_count}`)
  return (
    <HoverCard width={380} shadow="md" openDelay={200} withinPortal>
      <HoverCard.Target>
        {compact ? (
          <Text size="sm" c={item.offer_count ? 'green' : item.advanced_count ? 'violet' : undefined} style={{ whiteSpace: 'nowrap', cursor: 'default' }}>
            {parts.join(' · ')}
          </Text>
        ) : (
          <Badge size="sm" variant="light" color={item.offer_count ? 'green' : item.advanced_count ? 'violet' : 'gray'} style={{ cursor: 'default', flexShrink: 0 }}>
            {parts.join(' · ')}
          </Badge>
        )}
      </HoverCard.Target>
      <HoverCard.Dropdown>
        <Stack gap={6}>
          {item.applications.map((a) => (
            <Group key={`${a.vacancy_id}-${a.applied_at}`} gap={6} wrap="nowrap" justify="space-between">
              <Anchor component={Link} to={`/vacancies/${a.vacancy_id}`} size="sm" truncate style={{ minWidth: 0 }}>
                {a.company ? `${a.company} — ` : ''}{a.title}
              </Anchor>
              <Group gap={4} wrap="nowrap">
                <Badge size="xs" color={STAGE_COLORS[a.stage] ?? 'gray'}>{labels.stage(a.stage)}</Badge>
                {a.outcome && <Badge size="xs" variant="outline" color={OUTCOME_COLORS[a.outcome] ?? 'gray'}>{labels.outcome(a.outcome)}</Badge>}
                <Text size="xs" c="dimmed">{formatDate(a.applied_at)}</Text>
              </Group>
            </Group>
          ))}
          {item.applications_count > item.applications.length && (
            <Text size="xs" c="dimmed">и ещё {item.applications_count - item.applications.length}</Text>
          )}
        </Stack>
      </HoverCard.Dropdown>
    </HoverCard>
  )
}

function Badges({ item }: { item: CvLibraryItem }) {
  return (
    <>
      {item.lang && <Badge size="sm" variant="light" style={{ flexShrink: 0 }}>{item.lang.toUpperCase()}</Badge>}
      <ExternalCvsBadge clickable cvs={item.external_cvs} />
      {item.kind === 'variant' && <EditsBadge count={item.edits} summary={item.edits_summary} />}
      {item.errors > 0 && <Badge size="sm" color="red">ошибок: {item.errors}</Badge>}
      {item.build_failed && <Badge size="sm" color="red">не собирается</Badge>}
    </>
  )
}

export function Actions({ item, actions }: { item: CvLibraryItem; actions: RowActions }) {
  const { onCopy, onTex } = actions
  const [snapshotCopy, setSnapshotCopy] = useState<'copy' | 'child' | null>(null)
  const [purpose, setPurpose] = useState(false)
  const [variantChild, setVariantChild] = useState(false)
  const [taking, setTaking] = useState(false)
  const variants = useCvVariants().data ?? []
  const removeVariant = useDeleteCvVariant()
  const removeSnapshot = useDeleteCvSnapshot()
  const removeFile = useDeleteCvFile()
  const removeDocument = useDeleteCvDocument()
  const copyDocument = useCreateCvDocument()
  const navigate = useNavigate()
  // A snapshot of a TeX document has no profile base: no copy or child (spec 020 §6).
  const ofDocument = item.kind === 'snapshot' && !!item.parent_key?.startsWith('d:')
  const used = item.applications_count
    ? `Используется в ${item.applications_count} ${plural(item.applications_count, 'отклике', 'откликах', 'откликах')} — файлы в откликах останутся.`
    : 'Откликов с ним нет.'
  const confirmDelete = () => {
    if (item.kind === 'variant') {
      const children = variants.filter((v) => v.parent_id === item.id).length
      modals.openConfirmModal({
        title: `Удалить вариант «${item.name}»?`,
        children: (
          <Text size="sm">
            {children > 0
              ? `У него ${children} наследник(ов): унаследованное от него станет их собственным, резюме наследников не изменятся.`
              : 'Снимки этого варианта останутся в библиотеке.'}
          </Text>
        ),
        labels: { confirm: 'Удалить', cancel: 'Отмена' },
        confirmProps: { color: 'red' },
        onConfirm: () => removeVariant.mutate(item.id),
      })
      return
    }
    if (item.kind === 'document') {
      modals.openConfirmModal({
        title: `Удалить TeX-документ «${item.name}»?`,
        children: <Text size="sm">{item.snapshots_count ? 'Его снимки и отклики останутся.' : 'Откликов с ним нет.'}</Text>,
        labels: { confirm: 'Удалить', cancel: 'Отмена' },
        confirmProps: { color: 'red' },
        onConfirm: () => removeDocument.mutate(item.id),
      })
      return
    }
    modals.openConfirmModal({
      title: `Удалить ${item.kind === 'snapshot' ? 'снимок' : 'файл'} «${item.name}» из библиотеки?`,
      children: <Text size="sm">{used}</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => (item.kind === 'snapshot' ? removeSnapshot : removeFile).mutate(item.id),
    })
  }
  const download = {
    variant: `/api/cv/variants/${item.id}/pdf`,
    document: `/api/cv/documents/${item.id}/pdf`,
    snapshot: `/api/cv/snapshots/${item.id}/pdf`,
    file: `/api/cv/files/${item.id}/download`,
  }[item.kind]
  return (
    <Menu position="bottom-end" withinPortal>
      <Menu.Target>
        <ActionIcon size="sm" variant="subtle" color="gray"><IconDots size={14} /></ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Item leftSection={<IconTarget size={14} />} onClick={() => setPurpose(true)}>Назначение</Menu.Item>
        {item.kind === 'variant' && (
          <Menu.Item leftSection={<IconCopy size={14} />} onClick={() => onCopy({ id: item.id, name: item.name })}>Копировать</Menu.Item>
        )}
        {item.kind === 'variant' && (
          <Menu.Item leftSection={<IconGitBranch size={14} />} onClick={() => setVariantChild(true)}>Создать наследника</Menu.Item>
        )}
        {item.kind === 'variant' && (
          <Menu.Item leftSection={<IconArrowsLeftRight size={14} />}
            onClick={() => navigate(`/cv/compare?left=${item.id}&right=base`)}>Сравнить</Menu.Item>
        )}
        {item.kind === 'snapshot' && !ofDocument && (
          <>
            <Menu.Item leftSection={<IconCopy size={14} />} onClick={() => setSnapshotCopy('copy')}>Копировать</Menu.Item>
            <Menu.Item leftSection={<IconGitBranch size={14} />} onClick={() => setSnapshotCopy('child')}>Создать наследника</Menu.Item>
          </>
        )}
        {item.kind === 'document' && (
          <Menu.Item leftSection={<IconCopy size={14} />}
            onClick={() => copyDocument.mutate({ origin: 'document', source_id: item.id }, { onSuccess: (made) => navigate(`/cv/documents/${made.id}`) })}>
            Копировать
          </Menu.Item>
        )}
        {(item.kind === 'variant' || item.kind === 'snapshot') && (
          <Menu.Item leftSection={<IconFileTypography size={14} />} disabled={item.kind === 'variant' && item.errors > 0}
            onClick={() => onTex({ origin: item.kind as 'variant' | 'snapshot', id: item.id, name: item.name })}>
            Править как TeX
          </Menu.Item>
        )}
        {(item.kind === 'variant' || item.kind === 'document') && (
          <Menu.Item leftSection={<IconCameraPlus size={14} />}
            disabled={(item.kind === 'variant' && item.errors > 0) || item.build_failed} onClick={() => setTaking(true)}>
            Сделать снимок
          </Menu.Item>
        )}
        <Menu.Item leftSection={<IconDownload size={14} />} component="a" href={download}
          disabled={(item.kind === 'variant' && item.errors > 0) || item.build_failed}>
          Скачать {item.kind === 'file' ? 'файл' : 'PDF'}
        </Menu.Item>
        <Menu.Item leftSection={<IconTrash size={14} />} color="red" onClick={confirmDelete}>Удалить</Menu.Item>
      </Menu.Dropdown>
      {purpose && <PurposeModal kind={item.kind} item={item} close={() => setPurpose(false)} />}
      <CopyVariantModal source={variantChild ? { id: item.id, name: item.name } : null} child opened={variantChild}
        onClose={() => setVariantChild(false)} />
      <SnapshotCopyModal snapshot={snapshotCopy ? { id: item.id, name: item.name } : null} child={snapshotCopy === 'child'}
        onClose={() => setSnapshotCopy(null)} />
      <TakeSnapshotModal source={taking ? { kind: item.kind as 'variant' | 'document', id: item.id, name: item.name } : null}
        onClose={() => setTaking(false)} />
    </Menu>
  )
}

export function Row({ item, depth, lead, actions }: { item: CvLibraryItem; depth: number; lead?: ReactNode; actions: RowActions }) {
  const date = editable(item) ? item.updated_at : item.created_at
  return (
    <Group justify="space-between" gap="xs" py={6} pr={{ base: 6, sm: 'md' }}
      pl={{ base: 6 + depth * 12, sm: 12 + depth * 24 }} wrap="nowrap"
      style={{ borderBottom: '1px solid var(--mantine-color-default-border)', opacity: item.matched ? 1 : 0.45 }}>
      <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
        <div style={{ width: 18, display: 'flex' }}>{lead}</div>
        <KindIcon kind={item.kind} />
        <Text component={Link} to={itemPath(item)} title={item.name} fw={item.kind === 'variant' ? 500 : 400} truncate>{item.name}</Text>
        <PurposeButton compact kind={item.kind} item={item} />
        <Badges item={item} />
        {item.vacancy && (
          <Text component={Link} to={`/vacancies/${item.vacancy.id}`} size="sm" c="dimmed" truncate>
            → {item.vacancy.company ? `${item.vacancy.company} — ` : ''}{item.vacancy.title}
          </Text>
        )}
        {item.kind === 'file' && item.file && <Text size="xs" c="dimmed" truncate>{item.file.name}</Text>}
      </Group>
      <Group gap="xs" wrap="nowrap">
        <Applications item={item} />
        <Tooltip label={`${editable(item) ? 'Правка' : 'Создан'} · ${formatDate(date)}`}>
          <Text size="xs" c="dimmed" ta="right" style={{ whiteSpace: 'nowrap' }}>
            <Text span inherit visibleFrom="sm">{formatDate(date)}</Text>
            <Text span inherit hiddenFrom="sm">{formatDay(date)}</Text>
          </Text>
        </Tooltip>
        <Actions item={item} actions={actions} />
      </Group>
    </Group>
  )
}
