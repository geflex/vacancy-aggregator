import { ActionIcon, Alert, Badge, Button, Card, Center, Group, Loader, Menu, Progress, Select, Stack, Table, Text, TextInput, Title, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconCategory, IconDots, IconPencil, IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'

import { useEditSkill, useInvalidateVacancies, useSkills, useUnknownSkills } from '../api/hooks'
import type { SkillEntry } from '../api/types'
import { SaveErrors } from './SettingsForm'
import { skillEntry, skillKey } from '../lib/skills'
import { CategoriesModal, SkillModal, SynonymModal } from './SkillDialogs'

const NO_CATEGORY = '\0none'

const UNKNOWN_SHOWN = 50

/** Settings → «Навыки»: the registry and the platforms' names it does not know (spec 007 §4). */
export function SkillsTab() {
  const skills = useSkills()
  const unknown = useUnknownSkills()
  const edit = useEditSkill()
  const invalidate = useInvalidateVacancies()
  const [q, setQ] = useState('')
  const [category, setCategory] = useState<string | null>(null)
  const [categoriesOpen, setCategoriesOpen] = useState(false)
  const [unknownLimit, setUnknownLimit] = useState(UNKNOWN_SHOWN)
  const [dialog, setDialog] = useState<
    { kind: 'skill'; editing?: SkillEntry; initial?: Partial<SkillEntry> } | { kind: 'synonym'; synonym: string } | null
  >(null)

  // The feed and the facets follow once the background re-extraction is done.
  const stale = skills.data?.stale ?? 0
  const wasStale = useRef(false)
  useEffect(() => {
    if (wasStale.current && stale === 0) invalidate()
    wasStale.current = stale > 0
  }, [stale, invalidate])

  if (skills.isPending) return <Center py="xl"><Loader /></Center>
  if (!skills.data) return <SaveErrors error={skills.error} />
  const data = skills.data
  const needle = skillKey(q)
  const inCategory = (s: SkillEntry) =>
    !category ||
    (category === NO_CATEGORY ? !s.categories?.length : !!s.categories?.some((c) => skillKey(c) === skillKey(category)))
  const shown = data.skills.filter(
    (s) => inCategory(s) && (!needle || [s.name, ...s.synonyms].some((x) => skillKey(x).includes(needle))),
  )
  const remove = (s: SkillEntry) =>
    modals.openConfirmModal({
      title: `Удалить навык «${s.name}» из реестра?`,
      children: <Text size="sm">Его синонимы больше не будут находиться в тексте, у навыков площадок вернутся исходные названия.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => edit.mutate({ op: 'delete', name: s.name }),
    })
  const reload = async () => {
    edit.reset()
    await skills.refetch()
  }

  return (
    <Stack>
      <Text size="sm" c="dimmed">
        Реестр — {data.path}. Каждое изменение сохраняется в файл сразу; навыки вакансий переизвлекаются в фоне.
      </Text>
      {data.errors.length > 0 && (
        <Alert color="red" title="skills.yaml с ошибками — используется прежний реестр, правки из UI недоступны">
          {data.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      <SaveErrors error={edit.error} onReload={reload} />
      {stale > 0 && (
        <Stack gap={4}>
          <Text size="sm">Переизвлечение навыков: {data.total - stale} из {data.total}</Text>
          <Progress value={(100 * (data.total - stale)) / Math.max(data.total, 1)} animated />
        </Stack>
      )}
      <Card withBorder>
        <Group justify="space-between" mb="sm">
          <Title order={5}>Навыки ({data.skills.length})</Title>
          <Group gap="xs">
            <TextInput size="xs" placeholder="Поиск по названию и синонимам" value={q} onChange={(e) => setQ(e.currentTarget.value)} w={260} />
            <Select size="xs" placeholder="Категория" clearable w={180} value={category} onChange={setCategory}
              data={[...data.categories.map((c) => c.name), { value: NO_CATEGORY, label: 'Без категории' }]} />
            <Button size="xs" variant="default" leftSection={<IconCategory size={14} />} onClick={() => setCategoriesOpen(true)}>
              Категории ({data.categories.length})
            </Button>
            <Button size="xs" leftSection={<IconPlus size={14} />} onClick={() => setDialog({ kind: 'skill' })}>Навык</Button>
          </Group>
        </Group>
        <Table verticalSpacing={4} highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={220}>Название</Table.Th>
              <Table.Th>Синонимы</Table.Th>
              <Table.Th w={200}>Категории</Table.Th>
              <Table.Th w={90} ta="right">Вакансий</Table.Th>
              <Table.Th w={70} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {shown.map((s) => (
              <Table.Tr key={s.name}>
                <Table.Td>
                  <Group gap={6}>
                    <Text size="sm" c={s.not_skill ? 'dimmed' : undefined} td={s.not_skill ? 'line-through' : undefined}>{s.name}</Text>
                    {s.not_skill && <Badge size="xs" color="gray" variant="light">не навык</Badge>}
                  </Group>
                </Table.Td>
                <Table.Td>
                  <Group gap={4}>
                    {s.synonyms.map((x) => (
                      <Badge key={x} size="sm" variant="light" color={x.startsWith('/') ? 'grape' : 'blue'} tt="none">{x}</Badge>
                    ))}
                  </Group>
                </Table.Td>
                <Table.Td>
                  <Group gap={4}>
                    {(s.categories ?? []).map((c) => <Badge key={c} size="sm" variant="outline" color="teal" tt="none">{c}</Badge>)}
                  </Group>
                </Table.Td>
                <Table.Td ta="right"><Text size="sm">{s.not_skill ? '—' : s.vacancies}</Text></Table.Td>
                <Table.Td>
                  <Group gap={2} justify="end" wrap="nowrap">
                    <Tooltip label="Изменить"><ActionIcon size="sm" variant="subtle" onClick={() => setDialog({ kind: 'skill', editing: skillEntry(s) })}><IconPencil size={14} /></ActionIcon></Tooltip>
                    <Tooltip label="Удалить"><ActionIcon size="sm" variant="subtle" color="red" onClick={() => remove(s)}><IconTrash size={14} /></ActionIcon></Tooltip>
                  </Group>
                </Table.Td>
              </Table.Tr>
            ))}
            {!shown.length && (
              <Table.Tr><Table.Td colSpan={5}><Text size="sm" c="dimmed" ta="center" py="md">Ничего не найдено</Text></Table.Td></Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Card>
      <Card withBorder>
        <Title order={5}>Неизвестные навыки ({unknown.data?.length ?? '…'})</Title>
        <Text size="sm" c="dimmed" mb="sm">Названия навыков с площадок, которых нет в реестре, — по числу вакансий.</Text>
        <Table verticalSpacing={4} highlightOnHover>
          <Table.Tbody>
            {(unknown.data ?? []).slice(0, unknownLimit).map((u) => (
              <Table.Tr key={u.name}>
                <Table.Td><Text size="sm">{u.name}</Text></Table.Td>
                <Table.Td w={90} ta="right"><Text size="sm">{u.vacancies}</Text></Table.Td>
                <Table.Td w={50}>
                  <Menu position="bottom-end">
                    <Menu.Target><ActionIcon size="sm" variant="subtle"><IconDots size={14} /></ActionIcon></Menu.Target>
                    <Menu.Dropdown>
                      <Menu.Item onClick={() => setDialog({ kind: 'skill', initial: { name: u.name } })}>Добавить как навык</Menu.Item>
                      <Menu.Item onClick={() => setDialog({ kind: 'synonym', synonym: u.name })}>Синонимом к …</Menu.Item>
                      <Menu.Item onClick={() => edit.mutate({ op: 'add', skill: { name: u.name, synonyms: [], not_skill: true } })}>
                        Не навык
                      </Menu.Item>
                    </Menu.Dropdown>
                  </Menu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {(unknown.data?.length ?? 0) > unknownLimit && (
          <Button size="xs" variant="subtle" mt="xs" onClick={() => setUnknownLimit((n) => n + UNKNOWN_SHOWN)}>Показать ещё</Button>
        )}
      </Card>
      <SkillModal opened={dialog?.kind === 'skill'} onClose={() => setDialog(null)}
        editing={dialog?.kind === 'skill' ? dialog.editing : undefined} initial={dialog?.kind === 'skill' ? dialog.initial : undefined} />
      <CategoriesModal opened={categoriesOpen} onClose={() => setCategoriesOpen(false)} />
      <SynonymModal opened={dialog?.kind === 'synonym'} onClose={() => setDialog(null)} synonym={dialog?.kind === 'synonym' ? dialog.synonym : ''} />
    </Stack>
  )
}
