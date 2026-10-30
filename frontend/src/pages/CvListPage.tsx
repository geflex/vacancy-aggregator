import { ActionIcon, Badge, Button, Card, Center, FileButton, Group, Loader, Stack, Text, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconAlertTriangle, IconDownload, IconPlus, IconTemplate, IconTrash, IconUpload, IconUser } from '@tabler/icons-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { api } from '../api/client'
import { useCvVariants, useDeleteCvVariant, useImportCv } from '../api/hooks'
import type { CvVariantOut } from '../api/types'
import { CreateVariantModal } from '../components/cv/CreateVariantModal'
import { PageHeader } from '../components/PageHeader'
import { levelLabel } from '../lib/cv'
import { formatDate } from '../lib/format'

/** «Резюме»: the variants as an inheritance tree, the profile, export/import (spec 009 §10). */
export function CvListPage() {
  const variants = useCvVariants()
  const remove = useDeleteCvVariant()
  const importCv = useImportCv()
  const [creating, setCreating] = useState(false)

  const exportAll = async () => {
    const data = await api<unknown>('/cv/export')
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `cv-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(url)
  }
  const importFile = (file: File | null) => {
    if (!file) return
    modals.openConfirmModal({
      title: 'Импортировать резюме?',
      children: <Text size="sm">Профиль и все варианты будут заменены содержимым файла «{file.name}». Снимки в откликах останутся.</Text>,
      labels: { confirm: 'Заменить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: async () => importCv.mutate(JSON.parse(await file.text())),
    })
  }
  const confirmDelete = (v: CvVariantOut, children: number) =>
    modals.openConfirmModal({
      title: `Удалить вариант «${v.name}»?`,
      children: (
        <Text size="sm">
          {children > 0
            ? `У него ${children} наследник(ов): унаследованное от него станет их собственным, резюме наследников не изменятся.`
            : 'Снимки резюме в откликах останутся.'}
        </Text>
      ),
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(v.id),
    })

  const all = variants.data ?? []
  const childrenOf = (id: number | null) => all.filter((v) => v.parent_id === id)
  const row = (v: CvVariantOut, depth: number): React.ReactNode => (
    <div key={v.id}>
      <Group justify="space-between" py={6} pl={depth * 24} wrap="nowrap" style={{ borderBottom: '1px solid var(--mantine-color-default-border)' }}>
        <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
          <Text component={Link} to={`/cv/${v.id}`} fw={500} truncate>{v.name}</Text>
          <Badge size="sm" variant="light">{v.lang.toUpperCase()}</Badge>
          <Badge size="sm" variant="light" color="grape">{levelLabel(v.level)}</Badge>
          {v.vacancy && (
            <Text component={Link} to={`/vacancies/${v.vacancy.id}`} size="sm" c="dimmed" truncate>
              → {v.vacancy.company ? `${v.vacancy.company} — ` : ''}{v.vacancy.title}
            </Text>
          )}
        </Group>
        <Group gap="xs" wrap="nowrap">
          {v.errors > 0 && <Badge size="sm" color="red">ошибок: {v.errors}</Badge>}
          {v.has_extra_skills && (
            <Tooltip label="В «Навыках» есть навыки без опыта">
              <Badge size="sm" color="yellow" leftSection={<IconAlertTriangle size={12} />}>без опыта</Badge>
            </Tooltip>
          )}
          <Text size="xs" c="dimmed" w={90} ta="right">{formatDate(v.updated_at)}</Text>
          <ActionIcon size="sm" variant="subtle" color="red" onClick={() => confirmDelete(v, childrenOf(v.id).length)}>
            <IconTrash size={14} />
          </ActionIcon>
        </Group>
      </Group>
      {childrenOf(v.id).map((c) => row(c, depth + 1))}
    </div>
  )

  return (
    <Stack maw={1100}>
      <PageHeader>Резюме</PageHeader>
      <Group justify="space-between">
        <Group>
          <Button component={Link} to="/cv/profile" variant="default" leftSection={<IconUser size={16} />}>Профиль</Button>
          <Button component={Link} to="/cv/templates" variant="default" leftSection={<IconTemplate size={16} />}>Шаблоны</Button>
          <Button leftSection={<IconPlus size={16} />} onClick={() => setCreating(true)}>Новый вариант</Button>
        </Group>
        <Group>
          <Button variant="subtle" leftSection={<IconDownload size={16} />} onClick={exportAll}>Экспорт</Button>
          <FileButton onChange={importFile} accept="application/json">
            {(props) => <Button variant="subtle" leftSection={<IconUpload size={16} />} {...props}>Импорт</Button>}
          </FileButton>
        </Group>
      </Group>
      <Card withBorder>
        {variants.isPending ? (
          <Center py="xl"><Loader /></Center>
        ) : all.length ? (
          childrenOf(null).map((v) => row(v, 0))
        ) : (
          <Text c="dimmed" ta="center" py="xl">
            Вариантов пока нет. Заполните профиль и создайте первый вариант.
          </Text>
        )}
      </Card>
      <CreateVariantModal opened={creating} onClose={() => setCreating(false)} />
    </Stack>
  )
}
