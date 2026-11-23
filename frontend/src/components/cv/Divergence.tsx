import { Alert, Badge, Button, Code, Collapse, Group, Modal, Radio, Stack, Text, TextInput, UnstyledButton } from '@mantine/core'
import { IconChevronDown, IconChevronRight } from '@tabler/icons-react'
import { useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router'

import { useCopyCvSnapshot, useRebaseCvVariant, useSnapshotDivergence, useVariantDivergence } from '../../api/hooks'
import type { CvChange, CvDivergence } from '../../api/types'
import { formatDate } from '../../lib/format'
import { AlignedDiff } from '../AlignedDiff'
import { SubmitButton } from '../SubmitButton'
import { QueryStatus } from '../QueryStatus'
import { InlineTextDiff } from './TextDiff'

const KIND: Record<CvChange['kind'], { label: string; color: string }> = {
  added: { label: 'добавлено', color: 'green' },
  removed: { label: 'удалено', color: 'red' },
  changed: { label: 'изменено', color: 'blue' },
}

/** What changes in the resume between two profiles (spec 017 §7). `textDiff` replaces the built-in
 * compact diff of the text (spec 032 §3.2: the compare screen shows it in two columns). `columns` —
 * a changed field's value is two columns too (the compare and tailoring screens, spec 032 §3.2). */
export function DivergenceReport({ report, emptyText = 'Итог не изменится.', textDiff, columns = false }: {
  report: CvDivergence
  emptyText?: string
  textDiff?: ReactNode
  columns?: boolean
}) {
  const [diffOpen, setDiffOpen] = useState(false)
  const empty =
    !report.changes.length && !report.skills_added.length && !report.skills_removed.length &&
    !report.orphans.length && !report.new_errors.length && !report.text_diff
  if (empty) return <Text size="sm" c="dimmed">{emptyText}</Text>
  const sections = [...new Set(report.changes.map((c) => c.section))]
  return (
    <Stack gap="xs">
      {report.new_errors.length > 0 && (
        <Alert color="red" p="xs" title="Появятся ошибки — PDF не соберётся, пока их не исправить">
          {report.new_errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      {report.orphans.length > 0 && (
        <Alert color="orange" p="xs" title="Правки варианта, чьих элементов больше нет в профиле">
          {report.orphans.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      {sections.map((section) => (
        <Stack key={section} gap={4}>
          <Text size="xs" fw={600} c="dimmed" tt="uppercase">{section}</Text>
          {report.changes.filter((c) => c.section === section).map((c, i) => (
            <Group key={i} gap={6} align="flex-start" wrap="nowrap">
              <Badge size="xs" variant="light" color={KIND[c.kind].color} style={{ flexShrink: 0, marginTop: 3 }}>{KIND[c.kind].label}</Badge>
              <Stack gap={0} style={{ minWidth: 0 }}>
                <Text size="sm" fw={500}>{c.what}</Text>
                {c.kind === 'changed' && c.before !== null && c.after !== null ? (
                  columns ? (
                    <AlignedDiff left={c.before} right={c.after} headers={['Было', 'Стало']} />
                  ) : (
                    <InlineTextDiff before={c.before} after={c.after} />
                  )
                ) : (
                  c.what !== (c.after ?? c.before) && <Text size="xs" c="dimmed">{c.after ?? c.before}</Text>
                )}
              </Stack>
            </Group>
          ))}
        </Stack>
      ))}
      {(report.skills_added.length > 0 || report.skills_removed.length > 0) && (
        <Stack gap={4}>
          <Text size="xs" fw={600} c="dimmed" tt="uppercase">Навыки</Text>
          <Group gap={4}>
            {report.skills_added.map((s) => <Badge key={s} size="sm" color="green" variant="light">+ {s}</Badge>)}
            {report.skills_removed.map((s) => <Badge key={s} size="sm" color="red" variant="light">− {s}</Badge>)}
          </Group>
        </Stack>
      )}
      {textDiff ?? (report.text_diff && (
        <>
          <UnstyledButton onClick={() => setDiffOpen((o) => !o)}>
            <Group gap={4}>
              {diffOpen ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
              <Text size="sm" c="dimmed">Текст резюме: было → стало</Text>
            </Group>
          </UnstyledButton>
          <Collapse expanded={diffOpen}>
            <Code block style={{ whiteSpace: 'pre-wrap', maxHeight: 360, overflow: 'auto' }}>
              {report.text_diff.split('\n').map((line, i) => (
                <span key={i} style={{ display: 'block', color: line.startsWith('+') ? 'var(--mantine-color-green-7)' : line.startsWith('-') ? 'var(--mantine-color-red-7)' : undefined }}>
                  {line || ' '}
                </span>
              ))}
            </Code>
          </Collapse>
        </>
      ))}
    </Stack>
  )
}

type CopyProps = {
  snapshot: { id: number; name: string } | null
  child: boolean
  onClose: () => void
}

/** «Копировать» / «Создать наследника» of a snapshot, on its profile version or on the current
 * one with the divergence report (spec 017 §5). */
export function SnapshotCopyModal({ snapshot, child, onClose }: CopyProps) {
  return (
    <Modal opened={snapshot !== null} onClose={onClose} size="lg"
      title={snapshot ? `${child ? 'Наследник' : 'Копия'} снимка «${snapshot.name}»` : ''}>
      {snapshot && <SnapshotCopyForm snapshot={snapshot} child={child} onClose={onClose} />}
    </Modal>
  )
}

function SnapshotCopyForm({ snapshot, child, onClose }: { snapshot: { id: number; name: string }; child: boolean; onClose: () => void }) {
  const info = useSnapshotDivergence(snapshot.id)
  const copy = useCopyCvSnapshot()
  const navigate = useNavigate()
  const [name, setName] = useState(child ? `${snapshot.name} — наследник` : `${snapshot.name} (копия)`)
  const [base, setBase] = useState<'snapshot' | 'current'>('snapshot')
  if (info.data === undefined) return <QueryStatus query={info} size="sm" py="md" />
  const d = info.data
  if (!d?.has_base) {
    return <Alert color="gray">Снимок сделан до версий профиля — копировать его и наследоваться от него нельзя.</Alert>
  }
  const submit = () =>
    copy.mutate(
      { id: snapshot.id, child, name: name.trim() || undefined, base },
      { onSuccess: (v) => { onClose(); navigate(`/cv/${v.id}`) } },
    )
  return (
    <Stack gap="sm">
      <TextInput label="Название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)} />
      <Text size="sm" c="dimmed">
        {child
          ? 'Наследник получит правки снимка (они не меняются никогда) и будет хранить только свои отличия.'
          : 'Копия получит правки снимка как свои.'}
      </Text>
      {d.same_version ? (
        <Text size="sm">Профиль не менялся со снимка (версия {d.version_number}) — резюме совпадёт со снимком.</Text>
      ) : (
        <Radio.Group label="На каком профиле строить" value={base} onChange={(v) => setBase(v as 'snapshot' | 'current')}>
          <Stack gap={6} mt={6}>
            <Radio value="snapshot" label={`Как в снимке — версия ${d.version_number} от ${formatDate(d.version_date)}`}
              description="Совпадёт со снимком; правки текущего профиля не попадут, пока не перенесёте на текущий профиль" />
            <Radio value="current" label={`Текущий профиль — версия ${d.current_number}`}
              description="С тем, что изменилось в профиле после снимка" />
          </Stack>
        </Radio.Group>
      )}
      {!d.same_version && base === 'current' && d.report && (
        <Stack gap={4}>
          <Text size="sm" fw={500}>Чем будет отличаться от снимка</Text>
          <DivergenceReport report={d.report} />
        </Stack>
      )}
      {copy.error && <Text size="sm" c="red">{copy.error.message}</Text>}
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={copy.isPending} onClick={submit}>{child ? 'Создать наследника' : 'Копировать'}</SubmitButton>
      </Group>
    </Stack>
  )
}

/** «Перенести на текущий профиль» with the report first (spec 017 §6). */
export function RebaseModal({ variantId, opened, onClose }: { variantId: number; opened: boolean; onClose: () => void }) {
  const info = useVariantDivergence(variantId, opened)
  const rebase = useRebaseCvVariant()
  const d = info.data
  return (
    <Modal opened={opened} onClose={onClose} size="lg" title="Перенести на текущий профиль">
      {!d ? (
        <QueryStatus query={info} size="sm" py="md" />
      ) : (
        <Stack gap="sm">
          <Text size="sm">
            Сейчас вариант построен на профиле версии {d.version_number} от {formatDate(d.version_date)}; текущая — {d.current_number}.
            Правки варианта останутся, потомки тоже перейдут на текущий профиль. Обратно закрепить нельзя.
          </Text>
          {d.report && <DivergenceReport report={d.report} />}
          <Group justify="flex-end">
            <Button variant="subtle" onClick={onClose}>Отмена</Button>
            <SubmitButton loading={rebase.isPending} onClick={() => rebase.mutate(variantId, { onSuccess: onClose })}>Перенести</SubmitButton>
          </Group>
        </Stack>
      )}
    </Modal>
  )
}
