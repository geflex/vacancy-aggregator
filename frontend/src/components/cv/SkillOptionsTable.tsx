import { ActionIcon, Badge, Checkbox, Group, Select, Switch, Table, Text, TextInput, Tooltip } from '@mantine/core'
import { IconArrowBackUp, IconX } from '@tabler/icons-react'
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'

import { SKILL_FLAGS, type CvSkillFlag, type CvSkillOptions } from '../../api/types'
import { isSet, skillKey } from '../../lib/skills'
import { mentionLines, type SkillMentions } from '../../lib/skillMentions'
import { useSkillFilter } from '../../lib/synonyms'
import { clickHint, clickSort, type ColumnSort } from '../../lib/tableSort'
import { SortHeader } from '../CountSortHeader'

type SortBy = 'name' | 'alias' | CvSkillFlag
const byName = (a: string, b: string) => a.localeCompare(b, 'ru', { sensitivity: 'base' })

const FLAG_LABELS: Record<CvSkillFlag, string> = {
  hide_in_skills: 'Скрыть в «Навыках»',
  hide_in_stacks: 'Скрыть в стеках',
  exclude: 'Исключить полностью',
}

/** A variant's own options of a skill, in words (spec 011 §4). */
const ownOptionLines = (own: CvSkillOptions) => [
  ...SKILL_FLAGS.filter((f) => own[f] !== undefined).map((f) => `${FLAG_LABELS[f]}: ${own[f] ? 'да' : 'нет'}`),
  ...(own.alias !== undefined ? [`Псевдоним: ${own.alias ? `«${own.alias}»` : 'нет'}`] : []),
]

const FLAG_HINTS: Record<CvSkillFlag, string> = {
  hide_in_skills: 'Нет в разделе «Навыки»; в мэтче остаётся',
  hide_in_stacks: 'Нет в строках «Стек» мест работы; в мэтче остаётся',
  exclude: 'Нет ни в «Навыках», ни в стеках, ни в мэтче; достижения только с этим навыком по умолчанию выключены',
}

/** «Настройки навыков»: hide in «Навыки» / stacks, exclude completely, alias; skills without a
 * mention (spec 018 §6.1, §6.2, §3.6). `own` — a variant's own options: marked and reset per row.
 * Rows are of one height (B68); a hint on the name tells where the skill is mentioned (B66); a skill
 * added without a mention is scrolled to and lit for a moment (B70).
 * A skill without a mention is hidden in «Навыки» unless that is turned off: `value` gives what is
 * set, the table shows the default. */
export function SkillOptionsTable({ skills, value, own, onChange, onReset, note, unmentioned, mentions, addOptions, onAdd, onRemove }: {
  skills: string[]
  /** The effective options of a skill. */
  value: (skill: string) => CvSkillOptions
  own?: (skill: string) => CvSkillOptions | undefined
  onChange: (skill: string, field: keyof CvSkillOptions, value: boolean | string) => void
  onReset?: (skill: string) => void
  note?: (skill: string) => ReactNode
  /** A skill without a mention: out of the stacks, in the match without years (spec 018 §3.6). */
  unmentioned?: (skill: string) => boolean
  /** Where the skill is mentioned in the resume: the hint on its name. */
  mentions?: (skill: string) => SkillMentions
  addOptions?: string[]
  onAdd?: (skill: string) => void
  onRemove?: (skill: string) => void
}) {
  const skillFilter = useSkillFilter()
  const [q, setQ] = useState('')
  const [onlySet, setOnlySet] = useState(false)
  const needle = skillKey(q)
  // The skill just added without a mention: scrolled to and lit once its row is there (B70).
  const [flash, setFlash] = useState<string | null>(null)
  const rowRefs = useRef(new Map<string, HTMLTableRowElement>())
  // One sorted column at a time, else the caller's order (spec 001 §8.0). The order is fixed at the
  // click: ticking a box in the sorted column does not move the row away; new rows go last.
  const [sorted, setSorted] = useState<{ sort: ColumnSort<SortBy>; rank: Map<string, number> } | null>(null)
  const flag = (s: string, f: CvSkillFlag) => {
    const options = value(s)
    const bare = !!unmentioned?.(s)
    // «Исключить полностью» includes both hiding flags (spec 018 §3.1); a skill without a
    // mention is in no stack, and hidden in «Навыки» by default (§3.6).
    const implied = f !== 'exclude' && (!!options.exclude || (bare && f === 'hide_in_stacks'))
    const checked = f === 'hide_in_skills' && bare ? options.hide_in_skills !== false : !!options[f]
    return { implied, checked: implied || checked }
  }
  const compare = (by: SortBy): ((a: string, b: string) => number) => {
    if (by === 'name') return byName
    if (by === 'alias') return (a, b) => byName(value(a).alias ?? '', value(b).alias ?? '')
    return (a, b) => Number(flag(a, by).checked) - Number(flag(b, by).checked)
  }
  const sortBy = (by: SortBy) => {
    const next = clickSort(sorted?.sort ?? null, by, by === 'name' || by === 'alias' ? 'asc' : 'desc', true)
    if (!next) return setSorted(null)
    const cmp = compare(next.by)
    const sign = next.dir === 'asc' ? 1 : -1
    // A skill without an alias goes last in either direction.
    const empty = (s: string) => next.by === 'alias' && !value(s).alias
    const keys = [...skills].sort((a, b) => Number(empty(a)) - Number(empty(b)) || sign * cmp(a, b))
    setSorted({ sort: next, rank: new Map(keys.map((s, i) => [skillKey(s), i])) })
  }
  const header = (by: SortBy, label: ReactNode, opts: { w?: number; hint?: ReactNode; flag?: boolean } = {}) => {
    const next = clickSort(sorted?.sort ?? null, by, opts.flag ? 'desc' : 'asc', true)
    const sortHint = clickHint(next, opts.flag ? 'flag' : 'text')
    return (
      <SortHeader label={label} w={opts.w} align={opts.flag ? 'center' : 'left'} size={opts.flag ? 'xs' : 'sm'}
        order={sorted?.sort.by === by ? sorted.sort.dir : null} onClick={() => sortBy(by)}
        hint={opts.hint ? <>{opts.hint}<br />Клик: {sortHint.toLowerCase()}</> : sortHint} />
    )
  }
  const filtered = skills.filter((s) => {
    if (needle && !skillKey(s).includes(needle) && !skillKey(value(s).alias ?? '').includes(needle)) return false
    return !onlySet || isSet(value(s)) || !!(own && own(s)) || !!unmentioned?.(s)
  })
  const rank = (s: string) => sorted?.rank.get(skillKey(s)) ?? Infinity
  const rows = sorted ? filtered.map((s, i) => ({ s, i })).sort((a, b) => rank(a.s) - rank(b.s) || a.i - b.i).map((x) => x.s) : filtered
  const flashShown = flash !== null && rows.some((s) => skillKey(s) === flash)
  useEffect(() => {
    if (!flash || !flashShown) return
    rowRefs.current.get(flash)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    const timer = setTimeout(() => setFlash(null), 2000)
    return () => clearTimeout(timer)
  }, [flash, flashShown])
  const add = (s: string) => {
    if (needle && !skillKey(s).includes(needle)) setQ('') // the search would hide the new row
    setFlash(skillKey(s))
    onAdd?.(s)
  }
  return (
    <div>
      <Group gap="sm" mb="xs">
        <TextInput size="xs" placeholder="Поиск навыка" value={q} onChange={(e) => setQ(e.currentTarget.value)} w={220} />
        <Switch size="xs" label="Только настроенные" checked={onlySet} onChange={(e) => setOnlySet(e.currentTarget.checked)} />
      </Group>
      {/* Its own scroll with a sticky header: in a long list the columns stay named (spec 018 §6.1);
          a page-level sticky header would not work inside a Card (overflow: hidden). */}
      <div style={{ maxHeight: '60vh', overflowY: 'auto', overflowX: 'auto', overscrollBehaviorY: 'contain' }}>
        <Table verticalSpacing={2} highlightOnHover stickyHeader stickyHeaderOffset={0} miw={640}>
          <Table.Thead>
            <Table.Tr>
              {header('name', 'Навык')}
              {header('alias', 'Псевдоним', { w: 170 })}
              {SKILL_FLAGS.map((f) => <Fragment key={f}>{header(f, FLAG_LABELS[f], { w: 100, hint: FLAG_HINTS[f], flag: true })}</Fragment>)}
              {(onReset || onRemove) && <Table.Th w={50} />}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((s) => {
              const options = value(s)
              const mine = own?.(s)
              const bare = !!unmentioned?.(s)
              const shown = bare && options.hide_in_skills === false && !options.exclude
              return (
                <Table.Tr key={skillKey(s)} ref={(el) => { if (el) rowRefs.current.set(skillKey(s), el); else rowRefs.current.delete(skillKey(s)) }}
                  style={{ transition: 'background-color 0.6s', backgroundColor: flash === skillKey(s) ? 'var(--mantine-color-yellow-light)' : undefined }}>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap">
                      <MentionsHint skill={s} mentions={mentions} bare={bare} />
                      {bare && (
                        // In a narrow table the badge gives way before the name; its text is in the hint (§8.0).
                        <Tooltip multiline w={280} label={shown
                          ? '«В «Навыках», не в стеках»: нет ни в одном стеке, показан в «Навыках» (если есть в группе), в мэтче — без лет'
                          : '«Без упоминания»: нет ни в одном стеке, в резюме не упоминается, в мэтче — без лет'}>
                          <Badge size="xs" variant="light" color="teal" style={{ flexShrink: 1000, minWidth: 28 }}>
                            {shown ? 'в «Навыках», не в стеках' : 'без упоминания'}
                          </Badge>
                        </Tooltip>
                      )}
                      {note?.(s)}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    <AliasInput key={options.alias ?? ''} value={options.alias ?? ''} own={mine?.alias !== undefined && own !== undefined}
                      onCommit={(alias) => onChange(s, 'alias', alias)} />
                  </Table.Td>
                  {SKILL_FLAGS.map((f) => {
                    const { implied, checked } = flag(s, f)
                    const why = options.exclude ? 'включено «Исключить полностью»' : 'навыка нет в стеках'
                    return (
                      <Table.Td key={f}>
                        <Tooltip label={implied ? `${FLAG_LABELS[f]}: ${why}` : `${FLAG_LABELS[f]}: ${s}`} openDelay={300}>
                          <Checkbox size="xs" mx="auto" w="fit-content" aria-label={FLAG_LABELS[f]}
                            checked={checked} disabled={implied}
                            color={mine?.[f] !== undefined ? 'orange' : undefined}
                            onChange={(e) => onChange(s, f, e.currentTarget.checked)} />
                        </Tooltip>
                      </Table.Td>
                    )
                  })}
                  {(onReset || onRemove) && (
                    <Table.Td>
                      <Group gap={2} wrap="nowrap" justify="end">
                        {onReset && mine && (
                          <Tooltip multiline maw={360} label={[
                            ...ownOptionLines(mine).map((line) => `Переопределено — ${line}`),
                            'Клик — вернуть унаследованное',
                          ].map((line) => <div key={line}>{line}</div>)}>
                            <ActionIcon size="xs" variant="subtle" color="orange" onClick={() => onReset(s)}>
                              <IconArrowBackUp size={14} />
                            </ActionIcon>
                          </Tooltip>
                        )}
                        {onRemove && bare && (
                          <Tooltip label="Убрать навык без упоминания">
                            <ActionIcon size="xs" variant="subtle" color="gray" onClick={() => onRemove(s)}>
                              <IconX size={14} />
                            </ActionIcon>
                          </Tooltip>
                        )}
                      </Group>
                    </Table.Td>
                  )}
                </Table.Tr>
              )
            })}
          </Table.Tbody>
        </Table>
      </div>
      {!rows.length && <Text size="sm" c="dimmed" mt="xs">Нет навыков.</Text>}
      {onAdd && addOptions && (
        <Select size="xs" mt="xs" w={260} placeholder="+ навык без упоминания" searchable filter={skillFilter} value={null}
          data={addOptions} onChange={(s) => s && add(s)}
          description="Нет в стеках, в мэтче — без лет. Снимите «Скрыть в «Навыках»», чтобы показать (Claude Code, Cursor)" />
      )}
    </div>
  )
}

/** The skill's name with a hint where it is mentioned in the resume (spec 018 §6.1, B66). */
function MentionsHint({ skill, mentions, bare }: { skill: string; mentions?: (skill: string) => SkillMentions; bare: boolean }) {
  // The name is the first line of the hint: a cut name is still readable (spec 001 §8.0).
  const name = <Text size="sm" truncate style={{ minWidth: 0 }}>{skill}</Text>
  const lines = mentions ? mentionLines(mentions(skill)) : []
  const label = [bare ? 'Нет в стеках · в мэтче без лет' : null, ...lines].filter(Boolean)
  const body = mentions ? (label.length ? label.join('\n') : 'Нигде не упоминается') : null
  return (
    <Tooltip label={<><b>{skill}</b>{body && <><br />{body}</>}</>} multiline maw={420} openDelay={300}
      style={{ whiteSpace: 'pre-line' }}>
      {name}
    </Tooltip>
  )
}

/** Saved on blur or Enter, not on every key. */
function AliasInput({ value, own, onCommit }: { value: string; own: boolean; onCommit: (alias: string) => void }) {
  const [text, setText] = useState(value) // remounted (`key`) when the value changes
  const commit = () => {
    if (text.trim() !== value.trim()) onCommit(text.trim())
  }
  return (
    <TextInput size="xs" value={text} placeholder="—" onChange={(e) => setText(e.currentTarget.value)} onBlur={commit}
      onKeyDown={(e) => e.key === 'Enter' && commit()}
      styles={own ? { input: { borderColor: 'var(--mantine-color-orange-5)' } } : undefined} />
  )
}
