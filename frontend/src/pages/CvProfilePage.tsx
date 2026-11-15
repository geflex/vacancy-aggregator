import { ActionIcon, Button, Card, Checkbox, Group, MultiSelect, SegmentedControl, Select, Stack, Tabs, Text, TextInput, Title } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconChevronDown, IconChevronRight, IconPlus } from '@tabler/icons-react'
import { useEffect, useMemo, useState } from 'react'
import { useBlocker, useParams, useNavigate } from 'react-router'

import { useCvProfile, useSaveCvProfile, useSkills } from '../api/hooks'
import type { CvAchievement, CvCompany, CvContactKind, CvLevel, CvProfileDocument, CvSkillCategory, CvSkillOptions, CvText } from '../api/types'
import { ContactIcon } from '../components/cv/ContactIcon'
import { BiText, ItemActions, SubstitutionsHint } from '../components/cv/fields'
import { ItemAccordion } from '../components/ItemAccordion'
import { SkillOptionsTable } from '../components/cv/SkillOptionsTable'
import { DirectionGroups, DirectionPicker, DirectionsCard } from '../components/cv/ProfileDirections'
import { directionsOf } from '../lib/cvDirections'
import { SortableSkills } from '../components/cv/SortableSkills'
import { PageHeader } from '../components/PageHeader'
import { SaveErrors, Sticky } from '../components/SettingsForm'
import { ProfileHistory } from '../components/cv/ProfileHistory'
import { SubmitButton } from '../components/SubmitButton'
import { CONTACT_KINDS } from '../lib/contacts'
import { LEVELS, isEmptyText, moved, newId, textOf } from '../lib/cv'
import { plural } from '../lib/format'
import { optionKey, shownName, skillKey, skillOptions } from '../lib/skills'
import { profileCompanies, skillMentions } from '../lib/skillMentions'
import { useSkillFilter } from '../lib/synonyms'
import { QueryStatus } from '../components/QueryStatus'

// «История» stands apart, at the right end of the tab row (spec 009 §10).
const TABS = [
  { value: 'general', label: 'Общее' },
  { value: 'experience', label: 'Опыт' },
  { value: 'skill-groups', label: 'Группы навыков' },
  { value: 'skill-options', label: 'Настройки навыков' },
]
const TAB_VALUES = new Set([...TABS.map((t) => t.value), 'history'])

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

/** Russian text, else English (a summary row of a list item). */
const anyText = (t: CvText | null | undefined) => textOf(t) || textOf(t, 'en')

type Doc = CvProfileDocument
type Update = (change: (doc: Doc) => Doc) => void

/** The profile: everything the variants pick from (spec 009 §3, §10). */
export function CvProfilePage() {
  const { tab: param } = useParams()
  // Old tab addresses (education, catalogs, …) open «Общее».
  const tab = param && TAB_VALUES.has(param) ? param : 'general'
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

  if (profile.data === undefined || !draft) return <QueryStatus query={profile} />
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
      <Tabs value={tab} onChange={(t) => navigate(t === 'general' ? '/cv/profile' : `/cv/profile/${t}`)} keepMounted={false}>
        {/* The tabs stay in view while a long tab scrolls (spec 009 §6). */}
        <Sticky mb="md">
          <Tabs.List>
            {TABS.map((t) => <Tabs.Tab key={t.value} value={t.value}>{t.label}</Tabs.Tab>)}
            <Tabs.Tab value="history" ml="auto">История</Tabs.Tab>
          </Tabs.List>
        </Sticky>
        <Tabs.Panel value="general">
          <GeneralTab doc={draft} update={update} saved={saved!} version={profile.data.version} dirty={dirty} />
        </Tabs.Panel>
        <Tabs.Panel value="experience"><ExperienceTab doc={draft} update={update} /></Tabs.Panel>
        <Tabs.Panel value="skill-groups"><SkillGroupsTab doc={draft} update={update} /></Tabs.Panel>
        <Tabs.Panel value="skill-options"><SkillOptionsTab doc={draft} update={update} /></Tabs.Panel>
        <Tabs.Panel value="history"><ProfileHistory dirty={dirty} profileVersion={profile.data?.version ?? null} /></Tabs.Panel>
      </Tabs>
      {tab !== 'history' && (
        <Card withBorder shadow="md" pos="fixed" bottom={16} right={24} style={{ zIndex: 100 }} py="xs">
          <Group gap="sm">
            <Text size="sm" c={dirty ? undefined : 'dimmed'}>{dirty ? 'Есть несохранённые правки' : 'Сохранено'}</Text>
            <Button size="xs" variant="subtle" disabled={!dirty} onClick={() => setDraft(null)}>Отменить</Button>
            <SubmitButton size="xs" disabled={!dirty} loading={save.isPending} onClick={submit}>Сохранить</SubmitButton>
          </Group>
        </Card>
      )}
    </Stack>
  )
}

function useLocationOptions(doc: Doc) {
  return doc.locations.map((l) => ({ value: l.id, label: textOf(l.name) || textOf(l.name, 'en') || l.id }))
}

/** «Общее»: the header, directions, education and languages, locations, template labels
 * (spec 009 §10, 031 §6.1). */
function GeneralTab({ doc, update, saved, version, dirty }: { doc: Doc; update: Update; saved: Doc; version: number; dirty: boolean }) {
  return (
    <Stack>
      <HeaderSections doc={doc} update={update} />
      <DirectionsCard doc={doc} update={update} saved={saved} version={version} dirty={dirty} />
      <EducationSections doc={doc} update={update} />
      <LocationsCard doc={doc} update={update} />
      <LabelsCard doc={doc} update={update} />
    </Stack>
  )
}

function HeaderSections({ doc, update }: { doc: Doc; update: Update }) {
  const locations = useLocationOptions(doc)
  const setContacts = (contacts: Doc['contacts']) => update((d) => ({ ...d, contacts }))
  // Levels are a switch over one editor (spec 001 §8.0).
  const [level, setLevel] = useState<CvLevel>('junior')
  const levelLabel = LEVELS.find((l) => l.value === level)?.label ?? level
  return (
    <Stack>
      <Card withBorder>
        <Stack gap="sm">
          <BiText label="Имя" value={doc.name} onChange={(name) => update((d) => ({ ...d, name }))} />
          {/* Same size as the bilingual fields around it (spec 001 §8.0). */}
          <Select size="xs" label={<Text span size="sm" fw={500}>Локация</Text>} data={locations} value={doc.location ?? null} clearable maw={360}
            onChange={(location) => update((d) => ({ ...d, location }))} description="Список локаций — ниже, в «Локациях»" />
        </Stack>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Контакты</Title>
        <Stack gap="xs">
          {doc.contacts.map((c, i) => (
            <Group key={c.id} gap="xs" wrap="nowrap" style={{ opacity: c.off_by_default ? 0.55 : undefined }}>
              <Select size="xs" w={140} data={CONTACT_KINDS} value={c.kind} allowDeselect={false}
                leftSection={<ContactIcon kind={c.kind} />}
                renderOption={({ option }) => (
                  <Group gap={6} wrap="nowrap"><ContactIcon kind={option.value as CvContactKind} />{option.label}</Group>
                )}
                onChange={(kind) => setContacts(doc.contacts.map((x, j) => (j === i ? { ...x, kind: kind as CvContactKind } : x)))} />
              <TextInput size="xs" placeholder="Подпись: @nick, +375 …" value={c.label} style={{ flex: 1 }}
                onChange={(e) => setContacts(doc.contacts.map((x, j) => (j === i ? { ...x, label: e.currentTarget.value } : x)))} />
              <TextInput size="xs" placeholder="Ссылка: https://t.me/…, mailto:…, tel:…" value={c.url} style={{ flex: 1 }}
                onChange={(e) => setContacts(doc.contacts.map((x, j) => (j === i ? { ...x, url: e.currentTarget.value } : x)))} />
              <ItemActions index={i} count={doc.contacts.length} onMove={(a, b) => setContacts(moved(doc.contacts, a, b))}
                defaultOn={{ off: c.off_by_default, onChange: (off) => setContacts(doc.contacts.map((x, j) => (j === i ? { ...x, off_by_default: off } : x))) }}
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
          <div>
            <Text size="sm" fw={500} mb={4}>Уровни</Text>
            <SegmentedControl size="xs" data={LEVELS} value={level} onChange={(v) => setLevel(v as CvLevel)} mb="xs" />
            <Stack gap={6}>
              <BiText label={<Text size="xs">Заголовок резюме</Text>} value={doc.levels[level].title}
                onChange={(title) => update((d) => ({ ...d, levels: { ...d.levels, [level]: { ...d.levels[level], title } } }))} />
              <BiText label={<Text size="xs">Должность по умолчанию в компании</Text>} value={doc.levels[level].position}
                onChange={(position) => update((d) => ({ ...d, levels: { ...d.levels, [level]: { ...d.levels[level], position } } }))} />
              <BiText label={<Text size="xs">Грейд — «{'{grade}'}» в текстах и имени файла</Text>} value={doc.levels[level].grade}
                placeholder={{ ru: levelLabel, en: levelLabel }}
                onChange={(grade) => update((d) => ({ ...d, levels: { ...d.levels, [level]: { ...d.levels[level], grade: isEmptyText(grade) ? null : grade } } }))} />
              <BiText label={<Text size="xs">«О себе» для уровня (пусто — общий текст)</Text>} multiline value={doc.about_by_level[level]}
                onChange={(text) => update((d) => ({ ...d, about_by_level: { ...d.about_by_level, [level]: text } }))} />
            </Stack>
          </div>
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
              defaultOn={{ off: c.off_by_default, onChange: (off) => setCompanies(doc.companies.map((x, j) => (j === i ? { ...x, off_by_default: off } : x))) }}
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

function CompanyCard({ doc, company: c, opened, onToggle, onChange, actions }: {
  doc: Doc
  company: CvCompany
  opened: boolean
  onToggle: () => void
  onChange: (c: CvCompany) => void
  actions: React.ReactNode
}) {
  const skillFilter = useSkillFilter()
  const locations = useLocationOptions(doc)
  const skills = useSkillNames()
  const set = (patch: Partial<CvCompany>) => onChange({ ...c, ...patch })
  const setAchievements = (achievements: CvAchievement[]) => set({ achievements })
  // One achievement at a time is open; a new one is open at once (spec 001 §8.0).
  const [openAchievement, setOpenAchievement] = useState<string | null>(null)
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
    <ActionIcon variant="subtle" color="gray" onClick={(e) => { e.stopPropagation(); onToggle() }} mt={opened ? 22 : 0} title={opened ? 'Свернуть' : 'Развернуть'}>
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
            <Text fw={600} c={invalid ? 'red' : c.off_by_default ? 'dimmed' : undefined}>{c.name || 'Без названия'}</Text>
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
                    <Stack gap={4} style={{ flex: 1 }}>
                      <BiText value={p.title} placeholder={{ ru: textOf(doc.levels[level].position, 'ru'), en: textOf(doc.levels[level].position, 'en') }}
                        onChange={(title: CvText) => set({ positions: c.positions.map((x) => (x.level === level ? { ...x, title } : x)) })} />
                      {/* Its text in additional directions (spec 031 §3.3); empty — the level's. */}
                      {directionsOf(doc).slice(1).map((d) => {
                        const fallback = p.title && !isEmptyText(p.title) ? p.title : doc.levels[level].position
                        return (
                          <BiText key={d.id} label={<Text size="xs" c="dimmed">В направлении {d.specialization}</Text>}
                            value={p.by_direction?.[d.id] ?? {}}
                            placeholder={{ ru: textOf(fallback, 'ru'), en: textOf(fallback, 'en') }}
                            onChange={(title: CvText) => set({
                              positions: c.positions.map((x) => {
                                if (x.level !== level) return x
                                const byDirection = { ...(x.by_direction ?? {}) }
                                if (isEmptyText(title)) delete byDirection[d.id]
                                else byDirection[d.id] = title
                                return { ...x, by_direction: byDirection }
                              }),
                            })} />
                        )
                      })}
                    </Stack>
                  )}
                </Group>
              )
            })}
          </Stack>
        </div>
        <div>
          <Text size="sm" fw={500}>Стек</Text>
          <Text size="xs" c="dimmed" mb={4}>Навыки реестра; порядок — как в строке «Стек» резюме, перетащите навык, чтобы поменять</Text>
          <SortableSkills skills={c.stack} onReorder={(stack) => set({ stack })} removeLabel="Убрать из стека"
            label={(s) => {
              // As in the variant, by the profile's skill options (spec 018 §6.3).
              const o = skillOptions(s, doc.skill_options)
              return `${shownName(s, o)}${o.exclude ? ' (исключён)' : o.hide_in_stacks ? ' (скрыт в стеках)' : ''}`
            }}
            color={(s) => {
              const o = skillOptions(s, doc.skill_options)
              return o.exclude || o.hide_in_stacks ? 'dimmed' : undefined
            }}
            onRemove={(s) => set({ stack: c.stack.filter((x) => x !== s) })}
            addOptions={[{ group: 'Навыки реестра', items: skills.filter((s) => !c.stack.some((x) => skillKey(x) === skillKey(s))) }]}
            onAdd={(s) => set({ stack: [...c.stack, s] })} />
        </div>
        <div>
          <Text size="sm" fw={500} mb={4}>Проекты</Text>
          <Stack gap={6}>
            {c.projects.map((p, i) => (
              <Group key={p.id} gap="xs" wrap="nowrap" align="flex-start" style={{ opacity: p.off_by_default ? 0.55 : undefined }}>
                <div style={{ flex: 1 }}>
                  <BiText value={p.text} multiline onChange={(text) => set({ projects: c.projects.map((x, j) => (j === i ? { ...x, text } : x)) })} />
                </div>
                <ItemActions index={i} count={c.projects.length} onMove={(a, b) => set({ projects: moved(c.projects, a, b) })}
                  defaultOn={{ off: p.off_by_default, onChange: (off) => set({ projects: c.projects.map((x, j) => (j === i ? { ...x, off_by_default: off } : x)) }) }}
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
            <ItemAccordion items={c.achievements} keyOf={(a) => a.id} value={openAchievement} onChange={setOpenAchievement}
              title={(a) => <Text span inherit c={a.off_by_default ? 'dimmed' : undefined}>{anyText(a.text) || <Text span inherit c="dimmed">Новое достижение</Text>}</Text>}
              summary={(a) => [
                a.levels.length ? LEVELS.filter((l) => a.levels.includes(l.value)).map((l) => l.label).join(', ') : 'все уровни',
                (a.directions ?? []).length > 0 && directionsOf(doc).filter((d) => a.directions!.includes(d.id)).map((d) => d.specialization).join(', '),
                a.skills.join(', '),
                a.project && `проект: ${anyText(c.projects.find((p) => p.id === a.project)?.text) || 'без текста'}`,
              ].filter(Boolean).join(' · ')}
              actions={(a, i) => (
                <ItemActions index={i} count={c.achievements.length} onMove={(x, y) => setAchievements(moved(c.achievements, x, y))}
                  defaultOn={{ off: a.off_by_default, onChange: (off) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, off_by_default: off } : x))) }}
                  onDelete={() => setAchievements(c.achievements.filter((_, j) => j !== i))} />
              )}>
              {(a, i) => (
                <Stack gap={6}>
                  <BiText value={a.text} multiline description={i === 0 ? <SubstitutionsHint /> : undefined}
                    onChange={(text) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, text } : x)))} />
                  <Group gap="xs" grow>
                    <MultiSelect size="xs" placeholder="Уровни: все" data={LEVELS} value={a.levels}
                      onChange={(levels) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, levels: levels as CvLevel[] } : x)))} />
                    {directionsOf(doc).length > 1 && (
                      <MultiSelect size="xs" placeholder="Направления: все" value={a.directions ?? []}
                        data={directionsOf(doc).map((d) => ({ value: d.id, label: d.specialization }))}
                        title="Для каких направлений показывать (пусто — для всех)"
                        onChange={(directions) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, directions } : x)))} />
                    )}
                    <MultiSelect size="xs" placeholder="Технологии (из стека)" data={c.stack} value={a.skills} searchable filter={skillFilter}
                      onChange={(s) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, skills: s } : x)))} />
                    <Select size="xs" placeholder="Проект: нет" clearable value={a.project ?? null}
                      data={c.projects.map((p) => ({ value: p.id, label: anyText(p.text) || 'без текста' }))}
                      title="Исключение проекта в варианте скрывает его достижения"
                      onChange={(project) => setAchievements(c.achievements.map((x, j) => (j === i ? { ...x, project } : x)))} />
                  </Group>
                </Stack>
              )}
            </ItemAccordion>
            {missing.length > 0 && <Text size="xs" c="red">Технологии достижений не в стеке: {[...new Set(missing)].join(', ')}</Text>}
            <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
              onClick={() => {
                const id = newId()
                setAchievements([...c.achievements, { id, text: {}, levels: [], skills: [] }])
                setOpenAchievement(id)
              }}>Достижение</Button>
          </Stack>
        </div>
      </Stack>
    </Card>
  )
}

function EducationSections({ doc, update }: { doc: Doc; update: Update }) {
  const locations = useLocationOptions(doc)
  const setEducation = (education: Doc['education']) => update((d) => ({ ...d, education }))
  const setLanguages = (languages: Doc['languages']) => update((d) => ({ ...d, languages }))
  const year = (v: string) => (v.trim() ? Number(v) : null)
  const [openEducation, setOpenEducation] = useState<string | null>(null)
  return (
    <Stack>
      <Card withBorder>
        <Title order={5} mb="sm">Образование</Title>
        <Stack gap="xs">
          <ItemAccordion items={doc.education} keyOf={(e) => e.id} value={openEducation} onChange={setOpenEducation}
            title={(e) => <Text span inherit c={e.off_by_default ? 'dimmed' : undefined}>{anyText(e.name) || <Text span inherit c="dimmed">Новое образование</Text>}</Text>}
            summary={(e) => [anyText(e.qualification), [e.start, e.end].filter((y) => y != null).join(' — ')].filter(Boolean).join(' · ')}
            actions={(e, i) => (
              <ItemActions index={i} count={doc.education.length} onMove={(a, b) => setEducation(moved(doc.education, a, b))}
                defaultOn={{ off: e.off_by_default, onChange: (off) => setEducation(doc.education.map((x, j) => (j === i ? { ...x, off_by_default: off } : x))) }}
                onDelete={() => setEducation(doc.education.filter((_, j) => j !== i))} />
            )}>
            {(e, i) => (
              <Stack gap={6}>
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
            )}
          </ItemAccordion>
          <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
            onClick={() => {
              const id = newId()
              setEducation([...doc.education, { id, name: {}, qualification: {}, end: new Date().getFullYear() }])
              setOpenEducation(id)
            }}>
            Образование
          </Button>
        </Stack>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Языки</Title>
        <Stack gap="xs">
          {doc.languages.map((l, i) => (
            <Group key={l.id} gap="xs" wrap="nowrap" align="flex-start" style={{ opacity: l.off_by_default ? 0.55 : undefined }}>
              <div style={{ flex: 1 }}>
                <BiText value={l.name} placeholder={{ ru: 'Английский', en: 'English' }}
                  onChange={(name) => setLanguages(doc.languages.map((x, j) => (j === i ? { ...x, name } : x)))} />
              </div>
              <div style={{ flex: 1 }}>
                <BiText value={l.level} placeholder={{ ru: 'B1', en: 'B1' }}
                  onChange={(level) => setLanguages(doc.languages.map((x, j) => (j === i ? { ...x, level } : x)))} />
              </div>
              <ItemActions index={i} count={doc.languages.length} onMove={(a, b) => setLanguages(moved(doc.languages, a, b))}
                defaultOn={{ off: l.off_by_default, onChange: (off) => setLanguages(doc.languages.map((x, j) => (j === i ? { ...x, off_by_default: off } : x))) }}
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

/** What «Группы навыков» and «Настройки навыков» both need (spec 018). */
function useSkillCatalog(doc: Doc, update: Update) {
  const registry = useSkills().data
  // Skills of every stack, in the order of the companies.
  const stackSkills = useMemo(() => {
    const seen = new Map<string, string>()
    for (const c of doc.companies) for (const s of c.stack) if (!seen.has(skillKey(s))) seen.set(skillKey(s), s)
    return [...seen.values()]
  }, [doc.companies])
  const inStacks = new Set(stackSkills.map(skillKey))
  const registryNames = (registry?.skills ?? []).filter((s) => !s.not_skill).map((s) => s.name)
  // «Навыки» groups and the order inside them are the profile's (spec 018 §3.5).
  const categories = doc.skill_categories
  const setCategories = (skill_categories: CvSkillCategory[]) => update((d) => ({ ...d, skill_categories }))
  const setCategory = (i: number, patch: Partial<CvSkillCategory>) =>
    setCategories(categories.map((c, j) => (j === i ? { ...c, ...patch } : c)))
  const has = (list: string[], s: string) => list.some((x) => skillKey(x) === skillKey(s))
  const inCategory = (s: string) => categories.some((c) => has(c.skills, s))
  // Skill options: only what differs from the default is stored (spec 018 §4) — off is the
  // default, but «скрыть в навыках» is on for a skill without a mention (§3.6).
  const optionsOf = (s: string) => skillOptions(s, doc.skill_options)
  const unmentioned = (s: string) => !inStacks.has(skillKey(s)) && has(doc.core_skills, s)
  const setOption = (skill: string, field: keyof CvSkillOptions, value: boolean | string) =>
    update((d) => {
      const map = { ...d.skill_options }
      const k = optionKey(map, skill) ?? skill
      const bareDefault = field === 'hide_in_skills' && unmentioned(skill)
      const stored = bareDefault ? (value ? undefined : false) : value || undefined
      const own: CvSkillOptions = { ...map[k], [field]: stored }
      for (const f of Object.keys(own) as (keyof CvSkillOptions)[]) if (own[f] === undefined) delete own[f]
      if (Object.keys(own).length) map[k] = own
      else delete map[k]
      return { ...d, skill_options: map }
    })
  const optionRows = [...new Map(
    [...stackSkills, ...doc.core_skills, ...Object.keys(doc.skill_options)].map((s) => [skillKey(s), s]),
  ).values()]
  // Where a skill is mentioned: the hint in the options table (spec 018 §6.1, B66).
  const mentionCompanies = useMemo(() => profileCompanies(doc.companies), [doc.companies])
  // Skills without a mention (the former core skills, spec 018 §3.6).
  const setCore = (core_skills: string[]) => update((d) => ({ ...d, core_skills }))
  return { stackSkills, inStacks, registryNames, categories, setCategories, setCategory, has, inCategory, optionsOf, unmentioned, setOption, optionRows, mentionCompanies, setCore }
}

function LocationsCard({ doc, update }: { doc: Doc; update: Update }) {
  const setLocations = (locations: Doc['locations']) => update((d) => ({ ...d, locations }))
  return (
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
  )
}

function LabelsCard({ doc, update }: { doc: Doc; update: Update }) {
  return (
    <Card withBorder>
      <Title order={5} mb="sm">Подписи шаблона</Title>
      <Stack gap="xs">
        {Object.keys(LABEL_NAMES).map((k) => (
          <BiText key={k} label={<Text size="xs">{LABEL_NAMES[k]}</Text>} value={doc.labels[k]}
            onChange={(text) => update((d) => ({ ...d, labels: { ...d.labels, [k]: text } }))} />
        ))}
      </Stack>
    </Card>
  )
}

/** The additional direction a tab edits; undefined — the base one, the profile itself (spec 031 §6.1). */
function useEditedDirection(doc: Doc) {
  const [id, setId] = useState<string | null>(null)
  const directions = directionsOf(doc)
  const index = directions.findIndex((d) => d.id === id)
  const direction = index > 0 ? directions[index] : undefined
  return { id, setId, direction, index }
}

function SkillGroupsTab({ doc, update }: { doc: Doc; update: Update }) {
  const { stackSkills, inStacks, registryNames, categories, setCategories, setCategory, has, inCategory, optionsOf, unmentioned } = useSkillCatalog(doc, update)
  const edited = useEditedDirection(doc)
  if (edited.direction) {
    const d = edited.direction
    const dOptions = (s: string) => skillOptions(s, doc.skill_options, d.skill_options)
    return (
      <Card withBorder>
        <Title order={5}>Навыки в резюме</Title>
        <DirectionPicker doc={doc} value={edited.id} onChange={edited.setId} />
        <DirectionGroups doc={doc} direction={d} stackSkills={stackSkills} registryNames={registryNames}
          onChange={(patch) => update((x) => ({ ...x, directions: directionsOf(x).map((y) => (y.id === d.id ? { ...y, ...patch } : y)) }))}
          label={(s) => (dOptions(s).alias?.trim() ? `${s} → ${dOptions(s).alias!.trim()}` : s)}
          color={(s) => {
            const o = dOptions(s)
            const shown = inStacks.has(skillKey(s)) ? !o.hide_in_skills : unmentioned(s) && o.hide_in_skills === false
            return shown && !o.exclude ? undefined : 'dimmed'
          }} />
      </Card>
    )
  }
  return (
    <Card withBorder>
      <Title order={5}>Навыки в резюме</Title>
      <DirectionPicker doc={doc} value={edited.id} onChange={edited.setId} />
      <Text size="sm" c="dimmed" mb="sm">
        Группы раздела «Навыки» и порядок навыков в них — для всех вариантов (вариант может переименовать, скрыть,
        поменять состав и порядок, добавить свои). Навык не из группы в «Навыках» не показывается. Серым — скрытые в «Навыках»; навык не из стеков
        показывается, если это навык без упоминания со снятой «Скрыть в «Навыках»» (вкладка «Настройки навыков»).
      </Text>
      <Text size="xs" c="dimmed" mb="xs">Перетащите навык, чтобы поменять порядок.</Text>
      <Stack gap="md">
        {categories.map((cat, i) => {
          const others = stackSkills.filter((s) => !has(cat.skills, s))
          return (
            <div key={cat.id}>
              <Group gap="xs" wrap="nowrap" mb={4} style={{ opacity: cat.off_by_default ? 0.55 : undefined }}>
                <TextInput size="xs" placeholder="Группа" value={cat.name.ru ?? ''} style={{ flex: 1 }}
                  error={!cat.name.ru?.trim()} onChange={(e) => setCategory(i, { name: { ...cat.name, ru: e.currentTarget.value } })} />
                <TextInput size="xs" placeholder="English" value={cat.name.en ?? ''} style={{ flex: 1 }}
                  onChange={(e) => setCategory(i, { name: { ...cat.name, en: e.currentTarget.value } })} />
                <ItemActions index={i} count={categories.length} onMove={(a, b) => setCategories(moved(categories, a, b))}
                  defaultOn={{ off: cat.off_by_default, onChange: (off) => setCategory(i, { off_by_default: off }) }}
                  onDelete={() => setCategories(categories.filter((_, j) => j !== i))} />
              </Group>
              <SortableSkills skills={cat.skills} onReorder={(skills) => setCategory(i, { skills })}
                label={(s) => (optionsOf(s).alias?.trim() ? `${s} → ${optionsOf(s).alias!.trim()}` : s)}
                color={(s) => {
                  const o = optionsOf(s)
                  const shown = inStacks.has(skillKey(s)) ? !o.hide_in_skills : unmentioned(s) && o.hide_in_skills === false
                  return shown && !o.exclude ? undefined : 'dimmed'
                }}
                removeLabel={`Убрать из группы «${cat.name.ru ?? ''}»`}
                onRemove={(s) => setCategory(i, { skills: cat.skills.filter((x) => x !== s) })}
                addOptions={[
                  { group: 'Без группы', items: others.filter((s) => !inCategory(s)) },
                  { group: 'Из других групп', items: others.filter(inCategory) },
                  { group: 'Не из стеков (для навыков без упоминания)', items: registryNames.filter((s) => !inStacks.has(skillKey(s)) && !has(cat.skills, s)) },
                ]}
                onAdd={(s) => setCategory(i, { skills: [...cat.skills, s] })} />
            </div>
          )
        })}
      </Stack>
      <Button size="xs" variant="subtle" w="fit-content" mt="xs" leftSection={<IconPlus size={14} />}
        onClick={() => setCategories([...categories, { id: newId(), name: { ru: '', en: '' }, skills: [] }])}>Группа</Button>
      {(() => {
        const none = stackSkills.filter((s) => !inCategory(s))
        return none.length ? <Text size="sm" c="dimmed" mt="sm">Без группы (не показываются): {none.join(', ')}</Text> : null
      })()}
    </Card>
  )
}

function SkillOptionsTab({ doc, update }: { doc: Doc; update: Update }) {
  const { inStacks, registryNames, categories, has, optionsOf, unmentioned, setOption, optionRows, mentionCompanies, setCore } = useSkillCatalog(doc, update)
  const edited = useEditedDirection(doc)
  if (edited.direction) {
    // An additional direction's options over the profile's, as a variant's (spec 031 §3.2, 009 §1).
    const d = edited.direction
    const setOwn = (skill: string, value: CvSkillOptions | undefined) =>
      update((x) => ({
        ...x,
        directions: directionsOf(x).map((y) => {
          if (y.id !== d.id) return y
          const map = { ...(y.skill_options ?? {}) }
          const k = optionKey(map, skill) ?? skill
          if (value && Object.keys(value).length) map[k] = value
          else delete map[k]
          return { ...y, skill_options: map }
        }),
      }))
    const ownOf = (s: string) => d.skill_options?.[optionKey(d.skill_options, s) ?? '']
    const setDirectionOption = (skill: string, field: keyof CvSkillOptions, value: boolean | string) => {
      const was = optionsOf(skill)[field] ?? (field === 'hide_in_skills' && unmentioned(skill))
      const same = field === 'alias' ? ((was as string | undefined) ?? '').trim() === value : !!was === value
      const own: CvSkillOptions = { ...(ownOf(skill) ?? {}) }
      if (same) delete own[field]
      else Object.assign(own, { [field]: value })
      setOwn(skill, own)
    }
    return (
      <Card withBorder>
        <Title order={5}>Настройки навыков</Title>
        <DirectionPicker doc={doc} value={edited.id} onChange={edited.setId} />
        <SkillOptionsTable skills={optionRows} value={(s) => skillOptions(s, doc.skill_options, d.skill_options)}
          own={ownOf} onChange={setDirectionOption} onReset={(s) => setOwn(s, undefined)}
          mentions={(s) => skillMentions(s, mentionCompanies, categories)}
          unmentioned={unmentioned} />
      </Card>
    )
  }
  return (
    <Card withBorder>
      <Title order={5}>Настройки навыков</Title>
      <DirectionPicker doc={doc} value={edited.id} onChange={edited.setId} />
      <Text size="sm" c="dimmed" mb="sm">По умолчанию для всех вариантов; вариант может переопределить каждую настройку.</Text>
      <SkillOptionsTable skills={optionRows} value={optionsOf} onChange={setOption}
        mentions={(s) => skillMentions(s, mentionCompanies, categories)}
        unmentioned={unmentioned}
        addOptions={registryNames.filter((s) => !inStacks.has(skillKey(s)) && !has(doc.core_skills, s))}
        onAdd={(s) => setCore([...doc.core_skills, s])}
        onRemove={(s) => setCore(doc.core_skills.filter((x) => skillKey(x) !== skillKey(s)))} />
    </Card>
  )
}
