import {
  ActionIcon,
  Button,
  Card,
  Group,
  Select,
  Stack,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core'
import {
  IconDeviceFloppy,
  IconExternalLink,
  IconPlus,
  IconTrash,
  IconAlertTriangle,
} from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'
import { useCreateExternalCv, useCvSnapshots, useCvVariants, useDeleteExternalCv, useExternalCvs, usePatchExternalCv } from '../api/hooks'
import type { CvSnapshotOut, CvVariantOut, ExternalCvOut } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { ItemAccordion } from '../components/ItemAccordion'
import { QueryStatus } from '../components/QueryStatus'
import type { UseQueryResult } from '@tanstack/react-query'
import { PLATFORM_LABELS } from '../lib/format'
import { itemPath } from '../components/cv/library/query'
import { modals } from '@mantine/modals'

const PLATFORMS = Object.entries(PLATFORM_LABELS).map(([value, label]) => ({ value, label }))

export function ExternalCvPage() {
  const items = useExternalCvs({})
  
  const [value, setValue] = useState<string | null>(null)
  
  const nextTempId = useRef(-1)
  const [drafts, setDrafts] = useState<ExternalCvOut[]>([])

  const handleAdd = () => {
    const tempId = nextTempId.current--
    const now = new Date().toISOString()
    const newItem: ExternalCvOut = {
      id: tempId,
      platform: PLATFORMS[0].value,
      name: '',
      link: '',
      variant_id: null,
      snapshot_id: null,
      created_at: now,
      updated_at: now,
    }
    setDrafts((prev) => [...prev, newItem])
    setValue(String(tempId))
    return tempId
  }
  const deleteCv = useDeleteExternalCv()

  const handleDelete = (id: number) => {
    const maybeSetNull = () => {
      if (value === String(id)) setValue(null)
    }
  
    if (id < 0) {
      setDrafts((prev) => prev.filter((d) => d.id !== id))
      maybeSetNull()
    } else {
      modals.openConfirmModal({
        title: `Удалить внешнее резюме?`,
        children: (
          <Text size="sm">
            Связанные вариант и снимок затронуты не будут
          </Text>
        ),
        labels: { confirm: 'Удалить', cancel: 'Отмена' },
        confirmProps: { color: 'red' },
        onConfirm: () => {
          deleteCv.mutate(id)
          maybeSetNull()
        },
      })
    }
  }

  const handleCreated = (draftId: number, created: ExternalCvOut) => {
    setDrafts((prev) => prev.filter((d) => d.id !== draftId))
    setValue(String(created.id))
  }

  const itemsSorted = [...(items.data ?? []), ...drafts].sort((a, b) =>
    a.platform.localeCompare(b.platform),
  )

  const variants = useCvVariants()
  const snapshots = useCvSnapshots()

  const variantsMap = (variants.data ?? []).reduce<Record<string, string[]>>((acc, item) => {
    (acc[item.id] ??= []).push(item.name);
    return acc;
  }, {});
  const snapshotsMap = (snapshots.data ?? []).reduce<Record<string, string[]>>((acc, item) => {
    (acc[item.id] ??= []).push(item.name);
    return acc;
  }, {});

  return (
    <Stack maw={1200}>
      <PageHeader>Внешние резюме</PageHeader>
      <Button w={150} leftSection={<IconPlus size={16} />} onClick={handleAdd}>
        Создать
      </Button>
      <Card withBorder p={0}>
        {items.data === undefined ? (
          <QueryStatus query={items} />
        ) : !itemsSorted.length ? (
          <Text c="dimmed" ta="center" py="xl">
            Внешних резюме пока нет.
          </Text>
        ) : (
          <ItemAccordion
            items={itemsSorted}
            keyOf={(item) => String(item.id)}
            title={(item) => `${PLATFORM_LABELS[item.platform]}: ${item.name}`}
            summary={(item) =>
              `вариант: ${item.variant_id ? variantsMap[item.variant_id] : 'нет'} · снимок: ${item.snapshot_id ? snapshotsMap[item.snapshot_id] : 'нет'}`
            }
            value={value}
            actions={(_a, _b) => null}
            onChange={setValue}
          >
            {(item) => (
              <Card p="md">
                <ItemEditor
                  item={item}
                  variants={variants}
                  snapshots={snapshots}
                  onDelete={handleDelete}
                  onCreated={handleCreated}
                />
              </Card>
            )}
          </ItemAccordion>
        )}
      </Card>
    </Stack>
  )
}

function ItemEditor({
  item, variants, snapshots, onDelete, onCreated,
}: {
  item: ExternalCvOut
  variants: UseQueryResult<CvVariantOut[], Error>,
  snapshots: UseQueryResult<CvSnapshotOut[], Error>,
  onDelete: (id: number) => void
  onCreated: (draftId: number, created: ExternalCvOut) => void
}) {
  const [draft, setDraft] = useState<ExternalCvOut>(item)
  const isNew = item.id < 0

  const updateCv = usePatchExternalCv(item.id) // для негативного id просто не вызываем
  const createCv = useCreateExternalCv()

  useEffect(() => { setDraft(item) }, [item])

  // для нового — всегда можно сохранить (создать)
  const dirty = isNew
    ? true
    : draft.platform !== item.platform ||
      draft.name !== item.name ||
      draft.link !== item.link ||
      draft.variant_id !== item.variant_id ||
      draft.snapshot_id !== item.snapshot_id

  const isSaving = isNew ? createCv.isPending : updateCv.isPending

  const currentSnapshot = (snapshots.data || []).find((s) => draft.snapshot_id === s.id)

  const variantsMapped = (variants.data ?? []).map((v) => ({
    value: v.id,
    label: v.name,
    ofVariant: v.id === currentSnapshot?.variant?.id,
  }))
  const variantOfSnapshot = variantsMapped.find((v) => v.ofVariant)
  const variantsOther = variantsMapped.filter((v) => v.value !== variantOfSnapshot?.value)
  const variantOptions = [
    {group: "Вариант-родитель снимка", items: variantOfSnapshot ? [variantOfSnapshot] : []},
    {group: "Другие варианты", items: variantsOther},
  ]

  const snapshotsMapped = (snapshots.data ?? []).map((s) => ({
    value: s.id,
    label: s.name,
    ofVariant: draft.variant_id === s.variant?.id
  }))
  const snapshotsOfVariant = snapshotsMapped.filter((s) => s.ofVariant)
  const snapshotsOther = snapshotsMapped.filter((s) => !s.ofVariant)
  const snapshotsOptions = [
    {group: "Снимки выбранного варианта", items: snapshotsOfVariant},
    {group: "Другие снимки", items: snapshotsOther},
  ]
  
  const handleSave = async () => {
    if (isNew) {
      const created = await createCv.mutateAsync({
        platform: draft.platform,
        name: draft.name,
        link: draft.link,
        variant_id: draft.variant_id,
        snapshot_id: draft.snapshot_id,
      })
      onCreated(item.id, created)
    } else {
      // platform НЕ передаём
      updateCv.mutate({
        name: draft.name,
        link: draft.link,
        variant_id: draft.variant_id,
        snapshot_id: draft.snapshot_id,
      })
    }
  }

  return (
    <Stack gap="sm">
      <Select
        label="Платформа"
        data={[...PLATFORMS]}
        value={draft.platform}
        onChange={(v) => setDraft({ ...draft, platform: v ?? '' })}
        searchable
        disabled={!isNew}
        description={isNew ? undefined : 'Платформу нельзя изменить после создания'}
      />
      <TextInput
        label="Название"
        placeholder="Название резюме"
        value={draft.name}
        onChange={(e) => setDraft({ ...draft, name: e.currentTarget.value })}
      />
      <Group align='center'>
        <TextInput
          style={{ flex: 1 }}
          label="Ссылка"
          placeholder="Ссылка на это резюме на площадке"
          value={draft.link}
          onChange={(e) => setDraft({ ...draft, link: e.currentTarget.value })}
          rightSection={
            draft.link?.startsWith("https://") && (<Tooltip label="Открыть на площадке">
              <ActionIcon
                component="a"
                href={draft.link}
                target="_blank"
                rel="noopener noreferrer"
                size="sm"
                variant="subtle"
                color="gray"
                aria-label="Открыть на площадке"
              >
                <IconExternalLink size={16} />
              </ActionIcon>
            </Tooltip>)
          }
          rightSectionPointerEvents="all"
        />
      </Group>
      <Group grow align='flex-start'>
        <Select
          label="Вариант"
          placeholder="Выберите вариант"
          data={variantOptions}
          value={draft.variant_id}
          onChange={(v) => setDraft({ ...draft, variant_id: v })}
          searchable
          clearable
          disabled={variants.isLoading}
          rightSection={
            draft.variant_id && (<Tooltip label="Открыть вариант">
              <ActionIcon
                component="a"
                href={itemPath({kind: "variant", id: draft.variant_id})}
                target="_blank"
                rel="noopener noreferrer"
                size="sm"
                variant="subtle"
                color="gray"
                aria-label="Открыть вариант"
                disabled={!draft.variant_id}
              >
                <IconExternalLink size={16} />
              </ActionIcon>
            </Tooltip>)
          }
          rightSectionPointerEvents="all"
        />
        <Select
          label="Снимок"
          placeholder="Выберите снимок"
          data={snapshotsOptions}
          value={draft.snapshot_id}
          onChange={(v) => setDraft({ ...draft, snapshot_id: v })}
          searchable
          clearable
          disabled={snapshots.isLoading}
          description={
            draft.variant_id && currentSnapshot && currentSnapshot.variant?.id !== draft.variant_id && (
              <Group component="span" gap={6}>
                <IconAlertTriangle size={16} />
                <Text span size="xs">Снимок привязан к другому варианту</Text>
              </Group>
            )
          }
          rightSection={
            draft.snapshot_id && (<Tooltip label="Открыть снимок">
              <ActionIcon
                component="a"
                href={itemPath({kind: "snapshot", id: draft.snapshot_id})}
                target="_blank"
                rel="noopener noreferrer"
                size="sm"
                variant="subtle"
                color="gray"
                aria-label="Открыть снимок"
              >
                <IconExternalLink size={16} />
              </ActionIcon>
            </Tooltip>)
          }
          rightSectionPointerEvents="all"
        />
      </Group>
      <Group justify="flex-end">
        <Button
          color="red"
          variant="light"
          leftSection={<IconTrash size={14} />}
          onClick={() => onDelete(item.id)}
        >
          Удалить
        </Button>
        <Button
          leftSection={<IconDeviceFloppy size={14} />}
          disabled={!dirty}
          loading={isSaving}
          onClick={handleSave}
        >
          Сохранить
        </Button>
      </Group>
    </Stack>
  )
}
