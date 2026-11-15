import { ActionIcon, Badge, Button, Card, Group, SegmentedControl, Select, Stack, Text, TextInput, Title, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconArrowBackUp, IconPlus, IconStar, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'

import { useDirectionChange, useSpecializations } from '../../api/hooks'
import type { CvCategoryOverride, CvDirection, CvLevel, CvProfileDocument, CvText } from '../../api/types'
import { LEVELS, isEmptyText, moved, newId, textOf } from '../../lib/cv'
import { applyCategories, directionsOf, hasDiffs, spelling } from '../../lib/cvDirections'
import { skillKey } from '../../lib/skills'
import { ItemAccordion } from '../ItemAccordion'
import { BiText, ItemActions, SubstitutionsHint } from './fields'
import { SortableSkills } from './SortableSkills'

type Doc = CvProfileDocument
type Update = (change: (doc: Doc) => Doc) => void

const textOrNull = (t: CvText) => (isEmptyText(t) ? null : t)

/** What an additional direction changes, in short (the collapsed row). */
function diffSummary(d: CvDirection): string {
  const parts = []
  if (Object.values(d.levels ?? {}).some((l) => l?.title && !isEmptyText(l.title))) parts.push('заголовки')
  if ((d.about && !isEmptyText(d.about)) || Object.keys(d.about_by_level ?? {}).length) parts.push('«О себе»')
  const skills = Object.keys(d.skill_options ?? {}).length
  if (skills) parts.push(`навыки: ${skills}`)
  const groups = Object.keys(d.skill_categories ?? {}).length + (d.category_order?.length ? 1 : 0)
  if (groups) parts.push(`группы: ${groups}`)
  return parts.length ? `отличия — ${parts.join(', ')}` : 'без отличий от профиля'
}

/** «Направления» of the profile (spec 031 §3.1, §6.1): the first is the base one — the profile
 * itself; the others hold what differs. «Сделать основным» and deleting work on the saved
 * profile: they rewrite the variants too. */
export function DirectionsCard({ doc, update, saved, version, dirty }: {
  doc: Doc
  update: Update
  saved: Doc
  version: number
  dirty: boolean
}) {
  const registry = useSpecializations().data?.specializations ?? []
  const directions = directionsOf(doc)
  const [open, setOpen] = useState<string | null>(null)
  const [level, setLevel] = useState<CvLevel>('senior')
  const change = useDirectionChange()
  const taken = new Set(directions.map((d) => skillKey(d.specialization)))
  const known = new Set(registry.map((s) => skillKey(s.name)))
  const free = registry.filter((s) => !taken.has(skillKey(s.name))).map((s) => s.name)
  const setDirections = (next: CvDirection[]) => update((d) => ({ ...d, directions: next }))
  const setDirection = (i: number, patch: Partial<CvDirection>) =>
    setDirections(directions.map((x, j) => (j === i ? { ...x, ...patch } : x)))
  const isSaved = (id: string) => directionsOf(saved).some((d) => d.id === id)

  /** A dry run first: the confirmation lists the variants rewritten and those whose resume changes. */
  const run = (action: 'base' | 'delete', d: CvDirection) => {
    change.mutate({ action, id: d.id, version, dryRun: true }, {
      onError: (e) => notifications.show({ color: 'red', message: String(e) }),
      onSuccess: (plan) => modals.openConfirmModal({
        title: action === 'base' ? `Сделать основным «${d.specialization}»?` : `Удалить направление «${d.specialization}»?`,
        children: (
          <Stack gap="xs">
            <Text size="sm">
              {action === 'base'
                ? 'Отличия направления станут значениями профиля, прежнее основное — дополнительным направлением с обратными отличиями. Новые варианты по умолчанию будут этого направления.'
                : 'Варианты этого направления получат его отличия своими правками и перейдут на основное направление; метки у достижений снимутся.'}
            </Text>
            {plan.rewritten.length > 0 && <Text size="sm">Правки получат варианты: {plan.rewritten.join(', ')}.</Text>}
            {plan.changed.length > 0
              ? <Text size="sm" c="orange">Резюме всё же изменится у вариантов: {plan.changed.join(', ')} (например, порядок навыков в группе) — проверьте их после.</Text>
              : <Text size="sm" c="dimmed">Резюме всех вариантов останутся прежними.</Text>}
          </Stack>
        ),
        labels: { confirm: action === 'base' ? 'Сделать основным' : 'Удалить', cancel: 'Отмена' },
        confirmProps: action === 'delete' ? { color: 'red' } : undefined,
        onConfirm: () => change.mutate({ action, id: d.id, version, dryRun: false }, {
          onError: (e) => notifications.show({ color: 'red', message: String(e) }),
        }),
      }),
    })
  }
  const blocked = dirty ? 'Сначала сохраните профиль: операция меняет и варианты' : null

  return (
    <Card withBorder>
      <Title order={5}>Направления</Title>
      <Text size="sm" c="dimmed" mb="sm">
        Направление резюме — вторая ось рядом с уровнем: Backend, Fullstack, AI/ML. Основное — сам профиль; дополнительные
        хранят только отличия: заголовки, «О себе», настройки и группы навыков (вкладки «Группы навыков» и «Настройки навыков»).
        Написание подставляется вместо «{'{direction}'}». Вариант выбирает направление рядом с уровнем.
      </Text>
      <Stack gap="xs">
        <ItemAccordion items={directions} keyOf={(d) => d.id} value={open} onChange={setOpen}
          title={(d) => (
            <Group gap={6} wrap="nowrap">
              <Text span inherit c={known.has(skillKey(d.specialization)) ? undefined : 'red'}>{d.specialization}</Text>
              {d.id === directions[0]?.id && <Badge size="xs" variant="light">основное</Badge>}
            </Group>
          )}
          summary={(d) => [
            `«${spelling(d, 'ru')}» / «${spelling(d, 'en')}»`,
            d.id === directions[0]?.id ? 'значения профиля' : diffSummary(d),
          ].join(' · ')}
          actions={(d, i) => (
            <Group gap={2} wrap="nowrap">
              {i > 0 && (
                <Tooltip label={blocked ?? (isSaved(d.id) ? 'Сделать основным' : 'Сначала сохраните профиль')}>
                  <Button size="compact-xs" variant="subtle" leftSection={<IconStar size={12} />}
                    disabled={!!blocked || !isSaved(d.id)} loading={change.isPending} onClick={() => run('base', d)}>основным</Button>
                </Tooltip>
              )}
              <Tooltip label={i === 0 && directions.length > 1 ? 'Основное удаляется последним — сначала сделайте основным другое'
                : isSaved(d.id) ? (blocked ?? 'Удалить') : 'Удалить'}>
                <Button size="compact-xs" variant="subtle" color="red" px={4}
                  disabled={(i === 0 && directions.length > 1) || (isSaved(d.id) && !!blocked)}
                  onClick={() => (isSaved(d.id) ? run('delete', d) : setDirections(directions.filter((x) => x.id !== d.id)))}>
                  <IconTrash size={14} />
                </Button>
              </Tooltip>
            </Group>
          )}>
          {(d, i) => (
            <Stack gap={6}>
              <Group gap="xs" align="flex-end">
                <Select size="xs" label="Специализация (реестр)" w={240} searchable allowDeselect={false}
                  data={[d.specialization, ...free]} value={d.specialization}
                  error={!known.has(skillKey(d.specialization)) && 'нет в реестре специализаций'}
                  onChange={(specialization) => specialization && setDirection(i, { specialization })} />
              </Group>
              <BiText label={<Text size="xs">Написание — «{'{direction}'}» в текстах и имени файла</Text>} value={d.title}
                placeholder={{ ru: d.specialization, en: d.specialization }}
                onChange={(title) => setDirection(i, { title })} />
              {i > 0 && (
                <>
                  <BiText label={<Text size="xs">«О себе» — общий текст направления (пусто — из профиля)</Text>} multiline
                    value={d.about ?? {}} description={<SubstitutionsHint />}
                    placeholder={{ ru: textOf(doc.about, 'ru'), en: textOf(doc.about, 'en') }}
                    onChange={(about) => setDirection(i, { about: textOrNull(about) })} />
                  <div>
                    <Text size="sm" fw={500} mb={4}>Уровни</Text>
                    <SegmentedControl size="xs" data={LEVELS} value={level} onChange={(v) => setLevel(v as CvLevel)} mb="xs" />
                    <Stack gap={6}>
                      <BiText label={<Text size="xs">Заголовок резюме (пусто — из профиля)</Text>}
                        value={d.levels?.[level]?.title ?? {}}
                        placeholder={{ ru: textOf(doc.levels[level].title, 'ru'), en: textOf(doc.levels[level].title, 'en') }}
                        onChange={(title) => {
                          const levels = { ...(d.levels ?? {}) }
                          if (isEmptyText(title)) delete levels[level]
                          else levels[level] = { title }
                          setDirection(i, { levels })
                        }} />
                      <BiText label={<Text size="xs">«О себе» для уровня (пусто — общий текст)</Text>} multiline
                        value={d.about_by_level?.[level] ?? {}}
                        placeholder={(() => {
                          const p = d.about && !isEmptyText(d.about) ? d.about : doc.about_by_level[level] ?? doc.about
                          return { ru: textOf(p, 'ru'), en: textOf(p, 'en') }
                        })()}
                        onChange={(text) => {
                          const byLevel = { ...(d.about_by_level ?? {}) }
                          if (isEmptyText(text)) delete byLevel[level]
                          else byLevel[level] = text
                          setDirection(i, { about_by_level: byLevel })
                        }} />
                    </Stack>
                  </div>
                  {!hasDiffs(d) && <Text size="xs" c="dimmed">Пока без отличий: резюме этого направления — как у основного, кроме написания.</Text>}
                </>
              )}
            </Stack>
          )}
        </ItemAccordion>
        <Select size="xs" w={260} placeholder="+ Направление" data={free} value={null} searchable
          leftSection={<IconPlus size={14} />}
          nothingFoundMessage="Нет свободных специализаций в реестре"
          onChange={(specialization) => {
            if (!specialization) return
            const id = newId()
            setDirections([...directions, { id, specialization, title: {} }])
            setOpen(id)
          }} />
      </Stack>
    </Card>
  )
}

/** «Группы навыков» of an additional direction (spec 031 §3.2): its overrides of the profile's
 * groups, as a variant's (spec 018 §3.8) — include, name, skills added or removed, own groups,
 * the order of groups. The order of skills inside a group is the profile's. */
export function DirectionGroups({ doc, direction: d, onChange, stackSkills, registryNames, label, color }: {
  doc: Doc
  direction: CvDirection
  onChange: (patch: Partial<CvDirection>) => void
  stackSkills: string[]
  registryNames: string[]
  label: (skill: string) => string
  color: (skill: string) => string | undefined
}) {
  const own = d.skill_categories ?? {}
  const groups = applyCategories(doc.skill_categories, own, d.category_order)
  const inProfile = (id: string) => doc.skill_categories.find((c) => c.id === id)
  const setOwn = (id: string, value: CvCategoryOverride | undefined) => {
    const next = { ...own }
    if (value && Object.keys(value).length) next[id] = value
    else delete next[id]
    onChange({ skill_categories: next })
  }
  const has = (list: string[], s: string) => list.some((x) => skillKey(x) === skillKey(s))
  return (
    <Stack gap="md">
      {groups.map((g, i) => {
        const base = inProfile(g.id)
        const o = own[g.id] ?? {}
        const changes = o.skills ?? {}
        const setSkill = (s: string, on: boolean) => {
          const k = Object.keys(changes).find((x) => skillKey(x) === skillKey(s)) ?? s
          const next = { ...changes }
          // Back to the profile's state of the skill — no override.
          if (base && has(base.skills, s) === on) delete next[k]
          else next[k] = on
          setOwn(g.id, { ...o, skills: Object.keys(next).length ? next : undefined })
        }
        const name = o.name ?? {}
        const overridden = !!base && Object.keys(o).length > 0
        return (
          <div key={g.id}>
            <Group gap="xs" wrap="nowrap" mb={4} style={{ opacity: g.off_by_default ? 0.55 : undefined }}>
              <TextInput size="xs" placeholder={base?.name.ru ?? 'Группа'} value={name.ru ?? ''} style={{ flex: 1 }}
                error={!base && !name.ru?.trim()}
                onChange={(e) => setOwn(g.id, { ...o, name: { ...name, ru: e.currentTarget.value || undefined } })} />
              <TextInput size="xs" placeholder={base?.name.en ?? 'English'} value={name.en ?? ''} style={{ flex: 1 }}
                onChange={(e) => setOwn(g.id, { ...o, name: { ...name, en: e.currentTarget.value || undefined } })} />
              {!base && <Badge size="xs" variant="light" color="orange">своя группа</Badge>}
              {overridden && (
                <Tooltip label="Отличия группы в направлении — вернуть к профилю">
                  <ActionIcon size="xs" variant="subtle" color="orange" onClick={() => setOwn(g.id, undefined)}>
                    <IconArrowBackUp size={14} />
                  </ActionIcon>
                </Tooltip>
              )}
              <ItemActions index={i} count={groups.length}
                onMove={(a, b) => onChange({ category_order: moved(groups, a, b).map((x) => x.id) })}
                defaultOn={{
                  off: g.off_by_default,
                  onChange: (off) => {
                    const include = !off
                    const profileInclude = base ? !base.off_by_default : true
                    setOwn(g.id, { ...o, include: include === profileInclude ? undefined : include })
                  },
                }}
                onDelete={base ? undefined : () => setOwn(g.id, undefined)} />
            </Group>
            <SortableSkills skills={g.skills} onReorder={() => {}} label={label}
              color={(s) => (changes[Object.keys(changes).find((x) => skillKey(x) === skillKey(s)) ?? ''] ? 'orange.8' : color(s))}
              removeLabel={`Убрать из группы в направлении «${d.specialization}»`}
              onRemove={(s) => setSkill(s, false)}
              addOptions={[
                { group: 'Убранные направлением', items: Object.entries(changes).filter(([, on]) => !on).map(([s]) => s) },
                { group: 'Из стеков', items: stackSkills.filter((s) => !has(g.skills, s)) },
                { group: 'Не из стеков', items: registryNames.filter((s) => !has(stackSkills, s) && !has(g.skills, s)) },
              ]}
              onAdd={(s) => setSkill(s, true)} />
          </div>
        )
      })}
      <Group gap="xs">
        <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
          onClick={() => setOwn(newId(), { name: { ru: 'Новая группа' } })}>Своя группа</Button>
        {d.category_order?.length ? (
          <Button size="xs" variant="subtle" color="orange" leftSection={<IconArrowBackUp size={14} />}
            onClick={() => onChange({ category_order: null })}>Порядок групп — как в профиле</Button>
        ) : null}
      </Group>
      <Text size="xs" c="dimmed">Порядок навыков внутри группы — профиля; направление добавляет навык в конец группы или убирает его.</Text>
    </Stack>
  )
}

/** Which direction a profile tab edits (spec 031 §6.1): the base one — the profile itself. */
export function DirectionPicker({ doc, value, onChange }: { doc: Doc; value: string | null; onChange: (id: string) => void }) {
  const directions = directionsOf(doc)
  if (directions.length < 2) return null
  return (
    <Group gap="xs" mb="sm">
      <Select size="xs" w={240} label="Направление" allowDeselect={false}
        value={value ?? directions[0].id}
        data={directions.map((d, i) => ({ value: d.id, label: i === 0 ? `${d.specialization} (основное — профиль)` : d.specialization }))}
        onChange={(id) => id && onChange(id)} />
      {value && value !== directions[0].id && (
        <Text size="xs" c="dimmed" mt={20} maw={560}>
          Правятся отличия направления: значения профиля — приглушены, свои — отмечены оранжевым, «вернуть» снимает отличие.
        </Text>
      )}
    </Group>
  )
}
