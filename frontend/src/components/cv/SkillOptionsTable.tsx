import { ActionIcon, Badge, Checkbox, Group, Select, Switch, Table, Text, TextInput, Tooltip } from '@mantine/core'
import { IconArrowBackUp, IconX } from '@tabler/icons-react'
import { useState, type ReactNode } from 'react'

import { SKILL_FLAGS, type CvSkillFlag, type CvSkillOptions } from '../../api/types'
import { isSet, skillKey } from '../../lib/skills'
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
 * mention (spec 018 §6.1, §6.2, §3.6). `own` — a variant's own options: marked and reset per row. */
export function SkillOptionsTable({ skills, value, own, onChange, onReset, note, unmentioned, addOptions, onAdd, onRemove }: {
  skills: string[]
  /** The effective options of a skill. */
  value: (skill: string) => CvSkillOptions
  own?: (skill: string) => CvSkillOptions | undefined
  onChange: (skill: string, field: keyof CvSkillOptions, value: boolean | string) => void
  onReset?: (skill: string) => void
  note?: (skill: string) => ReactNode
  /** A skill without a mention: in the match only (the former core skills). */
  unmentioned?: (skill: string) => boolean
  addOptions?: string[]
  onAdd?: (skill: string) => void
  onRemove?: (skill: string) => void
}) {
  const skillFilter = useSkillFilter()
  const [q, setQ] = useState('')
  const [onlySet, setOnlySet] = useState(false)
  const needle = skillKey(q)
  const rows = skills.filter((s) => {
    if (needle && !skillKey(s).includes(needle) && !skillKey(value(s).alias ?? '').includes(needle)) return false
    return !onlySet || isSet(value(s)) || !!(own && own(s)) || !!unmentioned?.(s)
  })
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
              return (
                <Table.Tr key={skillKey(s)}>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap">
                      <Text size="sm">{s}</Text>
                      {bare && (
                        <Tooltip label="Нет ни в одном стеке: в резюме не упоминается, в мэтче — с опытом за весь стаж">
                          <Badge size="xs" variant="light" color="teal">без упоминания</Badge>
                        </Tooltip>
                      )}
                      {note?.(s)}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    {!bare && (
                      <AliasInput key={options.alias ?? ''} value={options.alias ?? ''} own={mine?.alias !== undefined && own !== undefined}
                        onCommit={(alias) => onChange(s, 'alias', alias)} />
                    )}
                  </Table.Td>
                  {SKILL_FLAGS.map((f) => {
                    // «Исключить полностью» includes both hiding flags (spec 018 §3.1); a skill without a
                    // mention is shown nowhere anyway — only the exclusion matters.
                    const implied = f !== 'exclude' && (!!options.exclude || bare)
                    const why = options.exclude ? 'включено «Исключить полностью»' : 'навык без упоминания'
                    return (
                      <Table.Td key={f}>
                        <Tooltip label={implied ? `${FLAG_LABELS[f]}: ${why}` : `${FLAG_LABELS[f]}: ${s}`} openDelay={300}>
                          <Checkbox size="xs" mx="auto" w="fit-content" aria-label={FLAG_LABELS[f]}
                            checked={implied || !!options[f]} disabled={implied}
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
          data={addOptions} onChange={(s) => s && onAdd(s)}
          description="В резюме не упоминается, в мэтче — с опытом за весь стаж (Python, SQL)" />
      )}
    </div>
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
