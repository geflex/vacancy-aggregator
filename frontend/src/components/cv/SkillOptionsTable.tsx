import { ActionIcon, Badge, Checkbox, Group, Select, Switch, Table, Text, TextInput, Tooltip } from '@mantine/core'
import { IconArrowBackUp, IconX } from '@tabler/icons-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { SKILL_FLAGS, type CvSkillFlag, type CvSkillOptions } from '../../api/types'
import { isSet, skillKey } from '../../lib/skills'
import { mentionLines, type SkillMentions } from '../../lib/skillMentions'
import { useSkillFilter } from '../../lib/synonyms'

const FLAG_LABELS: Record<CvSkillFlag, string> = {
  hide_in_skills: 'Скрыть в «Навыках»',
  hide_in_stacks: 'Скрыть в стеках',
  exclude: 'Исключить полностью',
}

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
  const rows = skills.filter((s) => {
    if (needle && !skillKey(s).includes(needle) && !skillKey(value(s).alias ?? '').includes(needle)) return false
    return !onlySet || isSet(value(s)) || !!(own && own(s)) || !!unmentioned?.(s)
  })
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
      <div style={{ maxHeight: '60vh', overflowY: 'auto', overscrollBehavior: 'contain' }}>
        <Table verticalSpacing={2} highlightOnHover stickyHeader stickyHeaderOffset={0}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Навык</Table.Th>
              <Table.Th w={170}>Псевдоним</Table.Th>
              {SKILL_FLAGS.map((f) => (
                <Table.Th key={f} w={100} ta="center">
                  <Tooltip label={FLAG_HINTS[f]} multiline w={240}><Text size="xs" fw={600}>{FLAG_LABELS[f]}</Text></Tooltip>
                </Table.Th>
              ))}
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
                        <Tooltip multiline w={280} label={shown
                          ? 'Нет ни в одном стеке: показан в «Навыках» (если есть в группе), в мэтче — без лет'
                          : 'Нет ни в одном стеке: в резюме не упоминается, в мэтче — без лет'}>
                          <Badge size="xs" variant="light" color="teal" style={{ flexShrink: 0 }}>{shown ? 'в «Навыках», не в стеках' : 'без упоминания'}</Badge>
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
                    // «Исключить полностью» includes both hiding flags (spec 018 §3.1); a skill without a
                    // mention is in no stack, and hidden in «Навыки» by default (§3.6).
                    const implied = f !== 'exclude' && (!!options.exclude || (bare && f === 'hide_in_stacks'))
                    const why = options.exclude ? 'включено «Исключить полностью»' : 'навыка нет в стеках'
                    const checked = f === 'hide_in_skills' && bare ? options.hide_in_skills !== false : !!options[f]
                    return (
                      <Table.Td key={f}>
                        <Tooltip label={implied ? `${FLAG_LABELS[f]}: ${why}` : `${FLAG_LABELS[f]}: ${s}`} openDelay={300}>
                          <Checkbox size="xs" mx="auto" w="fit-content" aria-label={FLAG_LABELS[f]}
                            checked={implied || checked} disabled={implied}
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
                          <Tooltip label="Переопределено — вернуть унаследованное">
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
  const name = <Text size="sm" truncate style={{ minWidth: 0 }}>{skill}</Text>
  if (!mentions) return name
  const lines = mentionLines(mentions(skill))
  const label = [bare ? 'Нет в стеках · в мэтче без лет' : null, ...lines].filter(Boolean)
  return (
    <Tooltip label={label.length ? label.join('\n') : 'Нигде не упоминается'} multiline maw={420} openDelay={300}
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
