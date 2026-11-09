import { Alert, Anchor, Badge, Button, Card, Center, Group, Loader, Modal, Stack, Text, Tooltip } from '@mantine/core'
import { useState } from 'react'
import { Link } from 'react-router'

import { useCvProfileVersions, useCvRestorePreview, useCvVersionDiff, useRestoreCvVersion } from '../../api/hooks'
import type { CvProfileVersionRow } from '../../api/types'
import { formatDate } from '../../lib/format'
import { ItemAccordion } from '../ItemAccordion'
import { SubmitButton } from '../SubmitButton'
import { DivergenceReport } from './Divergence'

const NO_CHANGES = 'Изменений нет.'

function summaryOf(v: CvProfileVersionRow): string {
  const parts: string[] = []
  if (v.previous_id !== null) parts.push(v.change_count ? `изменений: ${v.change_count} · ${v.sections.join(', ')}` : 'без изменений')
  if (v.restored_from !== null) parts.push(`откат к версии ${v.restored_from}`)
  if (v.snapshots || v.variants) parts.push(`используется: снимков ${v.snapshots}, вариантов ${v.variants}`)
  return parts.join(' · ') || 'Первая из сохранившихся версий'
}

/** The profile's versions: what changed in each, and rollback (spec 024 §5). */
export function ProfileHistory({ dirty, profileVersion }: { dirty: boolean; profileVersion: number | null }) {
  const versions = useCvProfileVersions()
  const [open, setOpen] = useState<string | null>(null)
  const [target, setTarget] = useState<CvProfileVersionRow | null>(null)
  if (versions.isPending) return <Center py="xl"><Loader size="sm" /></Center>
  if (versions.isError) return <Alert color="red">{versions.error.message}</Alert>
  return (
    <>
      <Card withBorder py="xs">
        <ItemAccordion
          items={versions.data}
          keyOf={(v) => String(v.id)}
          title={(v) => (
            <>
              Версия {v.number} · {formatDate(v.created_at)}
              {v.is_current && <Badge component="span" size="xs" variant="light" ml={8}>текущая</Badge>}
            </>
          )}
          summary={summaryOf}
          actions={() => null}
          value={open}
          onChange={setOpen}
        >
          {/* A panel stays mounted when closed: only the open row loads its report. */}
          {(v) => open === String(v.id) && <VersionPanel version={v} dirty={dirty} onRestore={() => setTarget(v)} />}
        </ItemAccordion>
      </Card>
      <RestoreModal target={target} profileVersion={profileVersion} onClose={() => setTarget(null)} onDone={() => { setTarget(null); setOpen(null) }} />
    </>
  )
}

function VersionPanel({ version, dirty, onRestore }: { version: CvProfileVersionRow; dirty: boolean; onRestore: () => void }) {
  const diff = useCvVersionDiff(version.id)
  return (
    <Stack gap="sm">
      {diff.isPending ? (
        <Center py="sm"><Loader size="sm" /></Center>
      ) : diff.data?.report ? (
        <Stack gap={4}>
          <Text size="xs" c="dimmed">По сравнению с версией {diff.data.against_number} от {formatDate(diff.data.against_date)}</Text>
          <DivergenceReport report={diff.data.report} emptyText={NO_CHANGES} />
        </Stack>
      ) : (
        <Text size="sm" c="dimmed">Первая из сохранившихся версий.</Text>
      )}
      {version.restorable && (
        <Group justify="flex-end">
          {/* Rollback replaces the document: it would silently wipe the draft (spec 024 §5.1). */}
          <Tooltip label="Сначала сохраните или отмените правки" disabled={!dirty}>
            <Button size="xs" variant="light" data-disabled={dirty || undefined} onClick={(e) => { if (dirty) e.preventDefault(); else onRestore() }}>Откатить</Button>
          </Tooltip>
        </Group>
      )}
    </Stack>
  )
}

function RestoreModal({ target, profileVersion, onClose, onDone }: {
  target: CvProfileVersionRow | null
  profileVersion: number | null
  onClose: () => void
  onDone: () => void
}) {
  return (
    <Modal opened={target !== null} onClose={onClose} size="lg" title={target ? `Откатить профиль к версии ${target.number}` : ''}>
      {target && <RestoreForm key={target.id} target={target} profileVersion={profileVersion} onClose={onClose} onDone={onDone} />}
    </Modal>
  )
}

function RestoreForm({ target, profileVersion, onClose, onDone }: {
  target: CvProfileVersionRow
  profileVersion: number | null
  onClose: () => void
  onDone: () => void
}) {
  const preview = useCvRestorePreview(target.id)
  const restore = useRestoreCvVersion()
  if (preview.isPending) return <Center py="md"><Loader size="sm" /></Center>
  if (preview.isError) return <Alert color="red">{preview.error.message}</Alert>
  return (
    <Stack gap="sm">
      <Text size="sm">
        Создастся новая версия, история не теряется. Варианты на текущем профиле перестроятся; снимки и закреплённые варианты не изменятся.
      </Text>
      {preview.data.variants.length > 0 && (
        <Alert color="orange" p="xs" title="Затронутые варианты">
          <Stack gap={2}>
            {preview.data.variants.map((v) => (
              <Text key={v.id} size="sm">
                <Anchor component={Link} to={`/cv/${v.id}`} size="sm" onClick={onClose}>{v.name}</Anchor>
                {' — '}осиротевших правок: {v.orphans}, новых ошибок: {v.new_errors}
              </Text>
            ))}
          </Stack>
        </Alert>
      )}
      <Stack gap={4}>
        <Text size="sm" fw={500}>Что изменится в профиле</Text>
        <DivergenceReport report={preview.data.report} emptyText={NO_CHANGES} />
      </Stack>
      {restore.error && <Text size="sm" c="red">{restore.error.message}</Text>}
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={restore.isPending} onClick={() => restore.mutate({ id: target.id, version: profileVersion }, { onSuccess: onDone })}>Откатить</SubmitButton>
      </Group>
    </Stack>
  )
}
