import { ActionIcon, Button, Card, Center, Checkbox, Group, Loader, MultiSelect, Select, Stack, Tabs, TagsInput, Text, TextInput, Title } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { useQueryClient } from '@tanstack/react-query'
import { IconChevronDown, IconChevronRight, IconPlus } from '@tabler/icons-react'
import { useEffect, useMemo, useState } from 'react'
import { useBlocker, useParams, useNavigate } from 'react-router'

import { useCvProfile, useEditSkill, useSaveCvProfile, useSkills } from '../api/hooks'
import type { CvAchievement, CvCompany, CvContactKind, CvLevel, CvProfileDocument, CvText } from '../api/types'
import { BiText, ItemActions, SubstitutionsHint } from '../components/cv/fields'
import { SortableSkills } from '../components/cv/SortableSkills'
import { PageHeader } from '../components/PageHeader'
import { SaveErrors } from '../components/SettingsForm'
import { SubmitButton } from '../components/SubmitButton'
import { LEVELS, isEmptyText, moved, newId, textOf } from '../lib/cv'
import { skillKey } from '../lib/skills'

const TABS = [
  { value: 'header', label: 'Шапка' },
  { value: 'experience', label: 'Опыт' },
  { value: 'education', label: 'Образование и языки' },
  { value: 'catalogs', label: 'Справочники' },
]

const CONTACT_KINDS: { value: CvContactKind; label: string }[] = [
  { value: 'telegram', label: 'Telegram' },
  { value: 'email', label: 'Email' },
  { value: 'phone', label: 'Телефон' },
  { value: 'linkedin', label: 'LinkedIn' },
  { value: 'github', label: 'GitHub' },
  { value: 'site', label: 'Сайт' },
  { value: 'other', label: 'Другое' },
]

const LABEL_NAMES: Record<string, string> = {
  experience: 'Раздел «Опыт»',
  education: 'Раздел «Образование»',
  skills: 'Раздел «Навыки»',
  languages: 'Раздел «Языки»',
  project: '«Проект» (один)',
  projects: '«Проекты» (несколько)',
  achievements: '«Достижения»',
  stack: '«Стек»',
  present: '«по настоящее время»',
}

const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/

type Doc = CvProfileDocument
type Update = (change: (doc: Doc) => Doc) => void

/** The profile: everything the variants pick from (spec 009 §3, §10). */
export function CvProfilePage() {
  const { tab = 'header' } = useParams()
  const navigate = useNavigate()
  const profile = useCvProfile()
  const save = useSaveCvProfile()
  // Unsaved edits; null — the saved profile as is.
  const [edited, setDraft] = useState<Doc | null>(null)
  const saved = profile.data?.document
  const draft = edited ?? saved
  const dirty = !!edited && !!saved && JSON.stringify(edited) !== JSON.stringify(saved)
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && !nextLocation.pathname.startsWith('/cv/profile') && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    modals.openConfirmModal({
      title: 'Уйти без сохранения?',
      children: <Text size="sm">Несохранённые правки профиля пропадут.</Text>,
      labels: { confirm: 'Уйти', cancel: 'Остаться' },
      confirmProps: { color: 'red' },
      onConfirm: () => blocker.proceed(),
      onCancel: () => blocker.reset(),
    })
  }, [blocker])

  if (profile.isPending || !draft) return <Center py="xl"><Loader /></Center>
  const update: Update = (change) => setDraft((d) => change(d ?? draft))
  const submit = () => save.mutate({ document: draft, version: profile.data?.version ?? null }, { onSuccess: () => setDraft(null) })
  const reload = async () => {
    save.reset()
    await profile.refetch()
    setDraft(null)
  }

  return (
    <Stack maw={1400} pb={80} className="cv-profile">
      <PageHeader>Профиль резюме</PageHeader>
      <SaveErrors error={save.error} onReload={reload} />
      <Tabs value={tab} onChange={(t) => navigate(t === 'header' ? '/cv/profile' : `/cv/profile/${t}`)} keepMounted={false}>
        <Tabs.List mb="md">
          {TABS.map((t) => <Tabs.Tab key={t.value} value={t.value}>{t.label}</Tabs.Tab>)}
        </Tabs.List>
        <Tabs.Panel value="header"><HeaderTab doc={draft} update={update} /></Tabs.Panel>
        <Tabs.Panel value="experience"><ExperienceTab doc={draft} update={update} /></Tabs.Panel>
        <Tabs.Panel value="education"><EducationTab doc={draft} update={update} /></Tabs.Panel>
        <Tabs.Panel value="catalogs"><CatalogsTab doc={draft} update={update} /></Tabs.Panel>
      </Tabs>
      <Card withBorder shadow="md" pos="fixed" bottom={16} right={24} style={{ zIndex: 100 }} py="xs">
        <Group gap="sm">
          <Text size="sm" c={dirty ? undefined : 'dimmed'}>{dirty ? 'Есть несохранённые правки' : 'Сохранено'}</Text>
          <Button size="xs" variant="subtle" disabled={!dirty} onClick={() => setDraft(null)}>Отменить</Button>
          <SubmitButton size="xs" disabled={!dirty} loading={save.isPending} onClick={submit}>Сохранить</SubmitButton>
        </Group>
      </Card>
    </Stack>
  )
}

function useLocationOptions(doc: Doc) {
  return doc.locations.map((l) => ({ value: l.id, label: textOf(l.name) || textOf(l.name, 'en') || l.id }))
}

function HeaderTab({ doc, update }: { doc: Doc; update: Update }) {
  const locations = useLocationOptions(doc)
  const setContacts = (contacts: Doc['contacts']) => update((d) => ({ ...d, contacts }))
  return (
    <Stack>
      <Card withBorder>
        <Stack gap="sm">
          <BiText label="Имя" value={doc.name} onChange={(name) => update((d) => ({ ...d, name }))} />
          <Select label="Локация" data={locations} value={doc.location ?? null} clearable maw={360}
            onChange={(location) => update((d) => ({ ...d, location }))} description="Список локаций — во вкладке «Справочники»" />
        </Stack>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Контакты</Title>
        <Stack gap="xs">
          {doc.contacts.map((c, i) => (
            <Group key={c.id} gap="xs" wrap="nowrap">
              <Select size="xs" w={130} data={CONTACT_KINDS} value={c.kind} allowDeselect={false}
                onChange={(kind) => setContacts(doc.contacts.map((x, j) => (j === i ? { ...x, kind: kind as CvContactKind } : x)))} />
              <TextInput size="xs" placeholder="Подпись: @nick, +375 …" value={c.label} style={{ flex: 1 }}
                onChange={(e) => setContacts(doc.contacts.map((x, j) => (j === i ? { ...x, label: e.currentTarget.value } : x)))} />
              <TextInput size="xs" placeholder="Ссылка: https://t.me/…, mailto:…, tel:…" value={c.url} style={{ flex: 1 }}
                onChange={(e) => setContacts(doc.contacts.map((x, j) => (j === i ? { ...x, url: e.currentTarget.value } : x)))} />
              <ItemActions index={i} count={doc.contacts.length} onMove={(a, b) => setContacts(moved(doc.contacts, a, b))}
                onDelete={() => setContacts(doc.contacts.filter((_, j) => j !== i))} />
            </Group>
          ))}
          <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
            onClick={() => setContacts([...doc.contacts, { id: newId(), kind: 'email', label: '', url: '' }])}>Контакт</Button>
        </Stack>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Заголовок и «О себе»</Title>
        <Stack gap="sm">
          <BiText label="«О себе» — общий текст" multiline value={doc.about} description={<SubstitutionsHint />}
            onChange={(about) => update((d) => ({ ...d, about }))} />
          {LEVELS.map(({ value: level, label }) => (
            <Card key={level} withBorder padding="xs">
              <Text size="sm" fw={500} mb={4}>{label}</Text>
              <Stack gap={6}>
                <BiText label={<Text size="xs">Заголовок резюме</Text>} value={doc.levels[level].title}
                  onChange={(title) => update((d) => ({ ...d, levels: { ...d.levels, [level]: { ...d.levels[level], title } } }))} />
                <BiText label={<Text size="xs">Должность по умолчанию в компании</Text>} value={doc.levels[level].position}
                  onChange={(position) => update((d) => ({ ...d, levels: { ...d.levels, [level]: { ...d.levels[level], position } } }))} />
                <BiText label={<Text size="xs">Грейд — «{'{grade}'}» в текстах и имени файла</Text>} value={doc.levels[level].grade}
                  placeholder={{ ru: label, en: label }}
                  onChange={(grade) => update((d) => ({ ...d, levels: { ...d.levels, [level]: { ...d.levels[level], grade: isEmptyText(grade) ? null : grade } } }))} />
                <BiText label={<Text size="xs">«О себе» для уровня (пусто — общий текст)</Text>} multiline value={doc.about_by_level[level]}
                  onChange={(text) => update((d) => ({ ...d, about_by_level: { ...d.about_by_level, [level]: text } }))} />
              </Stack>
            </Card>
          ))}
        </Stack>
      </Card>
    </Stack>
  )
}

function useSkillNames() {
  return (useSkills().data?.skills ?? []).filter((s) => !s.not_skill).map((s) => s.name)
}

function ExperienceTab({ doc, update }: { doc: Doc; update: Update }) {
  const setCompanies = (companies: CvCompany[]) => update((d) => ({ ...d, companies }))
  // Companies are collapsed by default; a new one is open (spec 011 §4).
  const [open, setOpen] = useState<Set<string>>(new Set())
  const toggle = (id: string) => setOpen((o) => (o.has(id) ? new Set([...o].filter((x) => x !== id)) : new Set([...o, id])))
  const add = () => {
    const id = newId()
    setOpen((o) => new Set([...o, id]))
    setCompanies([
      { id, name: '', start: new Date().toISOString().slice(0, 7), end: null, positions: [], stack: [], projects: [], achievements: [] },
      ...doc.companies,
    ])
  }
  return (
    <Stack>
      <Group gap="xs">
        <Button size="xs" w="fit-content" leftSection={<IconPlus size={14} />} onClick={add}>Компания</Button>
        <Button size="xs" variant="subtle" onClick={() => setOpen(new Set(doc.companies.map((c) => c.id)))}>Развернуть все</Button>
        <Button size="xs" variant="subtle" onClick={() => setOpen(new Set())}>Свернуть все</Button>
      </Group>
      {doc.companies.map((c, i) => (
        <CompanyCard key={c.id} doc={doc} company={c} opened={open.has(c.id)} onToggle={() => toggle(c.id)}
          onChange={(company) => setCompanies(doc.companies.map((x, j) => (j === i ? company : x)))}
          actions={
            <ItemActions index={i} count={doc.companies.length} onMove={(a, b) => setCompanies(moved(doc.companies, a, b))}
              onDelete={() =>
                modals.openConfirmModal({
                  title: `Удалить компанию «${c.name || 'без названия'}»?`,
                  children: <Text size="sm">Переопределения вариантов для неё станут «осиротевшими» — их можно будет убрать в варианте.</Text>,
                  labels: { confirm: 'Удалить', cancel: 'Отмена' },
                  confirmProps: { color: 'red' },
                  onConfirm: () => setCompanies(doc.companies.filter((_, j) => j !== i)),
                })
              } />
          } />
      ))}
    </Stack>
  )
}

const plural = (n: number, one: string, few: string, many: string) => {
  const m10 = n % 10, m100 = n % 100
  return `${n} ${m10 === 1 && m100 !== 11 ? one : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few : many}`
}

function CompanyCard({ doc, company: c, opened, onToggle, onChange, actions }: {
  doc: Doc
  company: CvCompany
  opened: boolean
  onToggle: () => void
  onChange: (c: CvCompany) => void
  actions: React.ReactNode
}) {
  const locations = useLocationOptions(doc)
  const skills = useSkillNames()
  const set = (patch: Partial<CvCompany>) => onChange({ ...c, ...patch })
  const setAchievements = (achievements: CvAchievement[]) => set({ achievements })
  const position = (level: CvLevel) => c.positions.find((p) => p.level === level)
  const togglePosition = (level: CvLevel, on: boolean) =>
    set({
      positions: on
        ? [...c.positions, { level }].sort((a, b) => LEVELS.findIndex((l) => l.value === b.level) - LEVELS.findIndex((l) => l.value === a.level))
        : c.positions.filter((p) => p.level !== level),
    })
  const missing = c.achievements.flatMap((a) => a.skills).filter((s) => !c.stack.some((x) => skillKey(x) === skillKey(s)))
  const invalid = !c.name.trim() || !MONTH.test(c.start) || (c.end != null && !MONTH.test(c.end)) || missing.length > 0
  const chevron = (
    <ActionIcon variant="subtle" color="gray" onClick={onToggle} mt={opened ? 22 : 0} title={opened ? 'Свернуть' : 'Развернуть'}>
      {opened ? <IconChevronDown size={16} /> : <IconChevronRight size={16} />}
    </ActionIcon>
  )
  if (!opened) {
    const location = locations.find((l) => l.value === c.location)?.label
    return (
      <Card withBorder py="xs" style={invalid ? { borderColor: 'var(--mantine-color-red-6)' } : undefined}>
        <Group justify="space-between" wrap="nowrap">
          <Group gap="xs" wrap="nowrap" style={{ flex: 1, minWidth: 0, cursor: 'pointer' }} onClick={onToggle}>
            {chevron}
            <Text fw={600} c={invalid ? 'red' : undefined}>{c.name || 'Без названия'}</Text>
            <Text size="sm" c="dimmed" truncate>
              {[`${c.start} — ${c.end ?? 'по н.в.'}`, location, plural(c.projects.length, 'проект', 'проекта', 'проектов'),
                plural(c.achievements.length, 'достижение', 'достижения', 'достижений')].filter(Boolean).join(' · ')}
            </Text>
          </Group>
          {actions}
        </Group>
      </Card>
    )
  }
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between" align="flex-start">
          <Group gap="xs" align="flex-start">
            {chevron}
            <TextInput size="xs" label="Компания" value={c.name} onChange={(e) => set({ name: e.currentTarget.value })} w={220} />
            <Select size="xs" label="Локация" data={locations} value={c.location ?? null} clearable w={200} onChange={(location) => set({ location })} />
            <TextInput size="xs" label="Начало" placeholder="YYYY-MM" w={100} value={c.start}
              error={!MONTH.test(c.start) && 'YYYY-MM'} onChange={(e) => set({ start: e.currentTarget.value })} />
            <TextInput size="xs" label="Конец" placeholder="YYYY-MM" w={100} value={c.end ?? ''} disabled={c.end == null}
              error={c.end != null && !MONTH.test(c.end) && 'YYYY-MM'} onChange={(e) => set({ end: e.currentTarget.value })} />
            <Checkbox size="xs" label="по н.в." mt={28} checked={c.end == null}
              onChange={(e) => set({ end: e.currentTarget.checked ? null : new Date().toISOString().slice(0, 7) })} />
          </Group>
          {actions}
        </Group>
        <div>
          <Text size="sm" fw={500}>Должности по уровням</Text>
          <Text size="xs" c="dimmed" mb={4}>Вариант показывает максимальную, не выше своего уровня. Пустое название — по умолчанию для уровня.</Text>
          <Stack gap={4}>
            {LEVELS.map(({ value: level, label }) => {
              const p = position(level)
              return (
                <Group key={level} gap="xs" wrap="nowrap" align="flex-start">
                  <Checkbox size="xs" label={label} w={80} mt={6} checked={!!p} onChange={(e) => togglePosition(level, e.currentTarget.checked)} />
                  {p && (
                    <div style={{ flex: 1 }}>
                      <BiText value={p.title} placeholder={{ ru: textOf(doc.levels[level].position, 'ru'), en: textOf(doc.levels[level].position, 'en') }}
                        onChange={(title: CvText) => set({ positions: c.positions.map((x) => (x.level === level ? { ...x, title } : x)) })} />
                    </div>
                  )}
                </Group>
              )
            })}
          </Stack>
        </div>
        <TagsInput size="xs" label="Стек" data={skills} value={c.stack} onChange={(stack) => set({ stack })} clearable
          description="Навыки реестра; порядок — как в строке «Стек» резюме" splitChars={[',']} acceptValueOnBlur />
        <div>
          <Text size="sm" fw={500} mb={4}>Проекты</Text>
          <Stack gap={6}>
            {c.projects.map((p, i) => (
              <Group key={p.id} gap="xs" wrap="nowrap" align="flex-start">
                <div style={{ flex: 1 }}>
                  <BiText value={p.text} multiline onChange={(text) => set({ projects: c.projects.map((x, j) => (j === i ? { ...x, text } : x)) })} />
                </div>
                <ItemActions index={i} count={c.projects.length} onMove={(a, b) => set({ projects: moved(c.projects, a, b) })}
                  onDelete={() => set({
                    projects: c.projects.filter((_, j) => j !== i),
                    // Its achievements stay, without a project (spec 010 §5).
                    achievements: c.achievements.map((x) => (x.project === p.id ? { ...x, project: null } : x)),
                  })} />
              </Group>
            ))}
            <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
              onClick={() => set({ projects: [...c.projects, { id: newId(), text: {} }] })}>Проект</Button>
          </Stack>
        </div>
        <div>
          <Text size="sm" fw={500} mb={4}>Достижения</Text>
          <Stack gap="xs">
            {c.achievements.map((a, i) => (
              <Card key={a.id} withBorder padding="xs">
                <Group gap="xs" wrap="nowrap" align="flex-start">
                  <Stack gap={6} style={{ flex: 1 }}>
                    <BiText value={a.text} multiline description={i === 0 ? <SubstitutionsHint /> : undefined}
                      onChange={(text) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, text } : x)))} />
                    <Group gap="xs" grow>
                      <MultiSelect size="xs" placeholder="Уровни: все" data={LEVELS} value={a.levels}
                        onChange={(levels) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, levels: levels as CvLevel[] } : x)))} />
                      <MultiSelect size="xs" placeholder="Технологии (из стека)" data={c.stack} value={a.skills} searchable
                        onChange={(s) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, skills: s } : x)))} />
                      <Select size="xs" placeholder="Проект: нет" clearable value={a.project ?? null}
                        data={c.projects.map((p) => ({ value: p.id, label: textOf(p.text) || textOf(p.text, 'en') || 'без текста' }))}
                        title="Исключение проекта в варианте скрывает его достижения"
                        onChange={(project) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, project } : x)))} />
                    </Group>
                  </Stack>
                  <ItemActions index={i} count={c.achievements.length} onMove={(x, y) => setAchievements(moved(c.achievements, x, y))}
                    onDelete={() => setAchievements(c.achievements.filter((_, j) => j !== i))} />
                </Group>
              </Card>
            ))}
            {missing.length > 0 && <Text size="xs" c="red">Технологии достижений не в стеке: {[...new Set(missing)].join(', ')}</Text>}
            <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
              onClick={() => setAchievements([...c.achievements, { id: newId(), text: {}, levels: [], skills: [] }])}>Достижение</Button>
          </Stack>
        </div>
      </Stack>
    </Card>
  )
}

function EducationTab({ doc, update }: { doc: Doc; update: Update }) {
  const locations = useLocationOptions(doc)
  const setEducation = (education: Doc['education']) => update((d) => ({ ...d, education }))
  const setLanguages = (languages: Doc['languages']) => update((d) => ({ ...d, languages }))
  const year = (v: string) => (v.trim() ? Number(v) : null)
  return (
    <Stack>
      <Card withBorder>
        <Title order={5} mb="sm">Образование</Title>
        <Stack gap="xs">
          {doc.education.map((e, i) => (
            <Card key={e.id} withBorder padding="xs">
              <Group gap="xs" wrap="nowrap" align="flex-start">
                <Stack gap={6} style={{ flex: 1 }}>
                  <BiText value={e.name} placeholder={{ ru: 'Учреждение', en: 'Institution' }}
                    onChange={(name) => setEducation(doc.education.map((x, j) => (j === i ? { ...x, name } : x)))} />
                  <BiText value={e.qualification} placeholder={{ ru: 'Квалификация', en: 'Qualification' }}
                    onChange={(qualification) => setEducation(doc.education.map((x, j) => (j === i ? { ...x, qualification } : x)))} />
                  <Group gap="xs">
                    <Select size="xs" placeholder="Локация" data={locations} value={e.location ?? null} clearable w={200}
                      onChange={(location) => setEducation(doc.education.map((x, j) => (j === i ? { ...x, location } : x)))} />
                    <TextInput size="xs" placeholder="Начало (год)" w={110} value={e.start ?? ''}
                      onChange={(ev) => setEducation(doc.education.map((x, j) => (j === i ? { ...x, start: year(ev.currentTarget.value) } : x)))} />
                    <TextInput size="xs" placeholder="Конец (год)" w={110} value={e.end}
                      onChange={(ev) => setEducation(doc.education.map((x, j) => (j === i ? { ...x, end: year(ev.currentTarget.value) ?? 0 } : x)))} />
                  </Group>
                </Stack>
                <ItemActions index={i} count={doc.education.length} onMove={(a, b) => setEducation(moved(doc.education, a, b))}
                  onDelete={() => setEducation(doc.education.filter((_, j) => j !== i))} />
              </Group>
            </Card>
          ))}
          <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
            onClick={() => setEducation([...doc.education, { id: newId(), name: {}, qualification: {}, end: new Date().getFullYear() }])}>
            Образование
          </Button>
        </Stack>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Языки</Title>
        <Stack gap="xs">
          {doc.languages.map((l, i) => (
            <Group key={l.id} gap="xs" wrap="nowrap" align="flex-start">
              <div style={{ flex: 1 }}>
                <BiText value={l.name} placeholder={{ ru: 'Английский', en: 'English' }}
                  onChange={(name) => setLanguages(doc.languages.map((x, j) => (j === i ? { ...x, name } : x)))} />
              </div>
              <div style={{ flex: 1 }}>
                <BiText value={l.level} placeholder={{ ru: 'B1', en: 'B1' }}
                  onChange={(level) => setLanguages(doc.languages.map((x, j) => (j === i ? { ...x, level } : x)))} />
              </div>
              <ItemActions index={i} count={doc.languages.length} onMove={(a, b) => setLanguages(moved(doc.languages, a, b))}
                onDelete={() => setLanguages(doc.languages.filter((_, j) => j !== i))} />
            </Group>
          ))}
          <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
            onClick={() => setLanguages([...doc.languages, { id: newId(), name: {}, level: {} }])}>Язык</Button>
        </Stack>
      </Card>
    </Stack>
  )
}

function CatalogsTab({ doc, update }: { doc: Doc; update: Update }) {
  const registry = useSkills().data
  const setLocations = (locations: Doc['locations']) => update((d) => ({ ...d, locations }))
  // Skills of every stack, by category; the order inside is the profile's `skill_order`.
  const stackSkills = useMemo(() => {
    const seen = new Map<string, string>()
    for (const c of doc.companies) for (const s of c.stack) if (!seen.has(skillKey(s))) seen.set(skillKey(s), s)
    return [...seen.values()]
  }, [doc.companies])
  const order = (skills: string[]) => {
    const at = new Map(doc.skill_order.map((s, i) => [skillKey(s), i]))
    return [...skills].sort((a, b) => (at.get(skillKey(a)) ?? 1e9) - (at.get(skillKey(b)) ?? 1e9) || a.localeCompare(b))
  }
  const entryOf = (s: string) => registry?.skills.find((x) => skillKey(x.name) === skillKey(s))
  const categoryOf = (s: string) => entryOf(s)?.categories ?? []
  const reorder = (next: string[]) => {
    // The category's new order goes first; the rest of the global order keeps its relative order.
    const inList = new Set(next.map(skillKey))
    update((d) => ({ ...d, skill_order: [...next, ...d.skill_order.filter((s) => !inList.has(skillKey(s)))] }))
  }
  // A skill's categories are the registry's: saved at once, not with the profile (spec 011 §3.3).
  const editSkill = useEditSkill()
  const qc = useQueryClient()
  const setCategories = (name: string, categories: string[]) => {
    const entry = entryOf(name)
    const skill = { name: entry?.name ?? name, synonyms: entry?.synonyms ?? [], not_skill: entry?.not_skill ?? false, categories }
    editSkill.mutate(entry ? { op: 'update', name: entry.name, skill } : { op: 'add', skill }, {
      onSuccess: () => qc.invalidateQueries({ queryKey: ['cv'] }), // the variants' «Навыки» follow
      onError: (e) => notifications.show({ color: 'red', message: `Реестр навыков: ${e.message}` }),
    })
  }
  return (
    <Stack>
      <Card withBorder>
        <Title order={5} mb="sm">Локации</Title>
        <Stack gap="xs">
          {doc.locations.map((l, i) => (
            <Group key={l.id} gap="xs" wrap="nowrap">
              <div style={{ flex: 1 }}>
                <BiText value={l.name} placeholder={{ ru: 'Удалённо', en: 'Remote' }}
                  onChange={(name) => setLocations(doc.locations.map((x, j) => (j === i ? { ...x, name } : x)))} />
              </div>
              <ItemActions index={i} count={doc.locations.length} onMove={(a, b) => setLocations(moved(doc.locations, a, b))}
                onDelete={() => setLocations(doc.locations.filter((_, j) => j !== i))} />
            </Group>
          ))}
          <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
            onClick={() => setLocations([...doc.locations, { id: newId(), name: {} }])}>Локация</Button>
        </Stack>
      </Card>
      <Card withBorder>
        <Title order={5}>Навыки в резюме</Title>
        <Text size="sm" c="dimmed" mb="sm">
          Группы — категории реестра навыков (Настройки → Навыки), без категории навык в «Навыках» не показывается.
          Порядок внутри группы — по умолчанию для всех вариантов.
        </Text>
        <MultiSelect label="Скрытые в «Навыках» по умолчанию" description="В стеках компаний остаются" data={stackSkills}
          value={doc.hidden_skills} searchable mb="md" onChange={(hidden_skills) => update((d) => ({ ...d, hidden_skills }))} />
        <MultiSelect label="Основные навыки" searchable mb="md"
          description="Специализация (Python): учитываются в ранжировании вакансий и в «Навыках вакансии», в тексте резюме сами не появляются; опыт — по стекам, а если в стеках нет — весь стаж. Вариант может дополнить или снять"
          data={[...new Set([...(registry?.skills ?? []).filter((s) => !s.not_skill).map((s) => s.name), ...doc.core_skills])]}
          value={doc.core_skills} onChange={(core_skills) => update((d) => ({ ...d, core_skills }))} />
        <Text size="xs" c="dimmed" mb="xs">
          Перетащите навык, чтобы поменять порядок. «+ навык» и × меняют категории в реестре навыков сразу, без «Сохранить».
        </Text>
        <Stack gap="md">
          {(registry?.categories ?? []).map((cat) => {
            const inCat = (s: string) => categoryOf(s).some((c) => skillKey(c) === skillKey(cat.name))
            const list = order(stackSkills.filter(inCat))
            const others = stackSkills.filter((s) => !inCat(s))
            return (
              <div key={cat.name}>
                <div className="cv-skill-group-title">
                  {cat.name}{cat.en ? <Text span c="dimmed" fw={400} inherit>{` / ${cat.en}`}</Text> : ''}
                </div>
                <SortableSkills skills={list} onReorder={reorder}
                  color={(s) => (doc.hidden_skills.some((h) => skillKey(h) === skillKey(s)) ? 'dimmed' : undefined)}
                  removeLabel={`Убрать из «${cat.name}» (в реестре)`}
                  onRemove={(s) => setCategories(s, categoryOf(s).filter((c) => skillKey(c) !== skillKey(cat.name)))}
                  addOptions={[
                    { group: 'Без категории', items: others.filter((s) => !categoryOf(s).length) },
                    { group: 'Из других групп', items: others.filter((s) => categoryOf(s).length) },
                  ]}
                  onAdd={(s) => setCategories(s, [...categoryOf(s), cat.name])} />
              </div>
            )
          })}
        </Stack>
        {(() => {
          const none = stackSkills.filter((s) => !categoryOf(s).length)
          return none.length ? <Text size="sm" c="dimmed" mt="sm">Без категории (не показываются): {none.join(', ')}</Text> : null
        })()}
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Подписи шаблона</Title>
        <Stack gap="xs">
          {Object.keys(LABEL_NAMES).map((k) => (
            <BiText key={k} label={<Text size="xs">{LABEL_NAMES[k]}</Text>} value={doc.labels[k]}
              onChange={(text) => update((d) => ({ ...d, labels: { ...d.labels, [k]: text } }))} />
          ))}
        </Stack>
      </Card>
    </Stack>
  )
}
