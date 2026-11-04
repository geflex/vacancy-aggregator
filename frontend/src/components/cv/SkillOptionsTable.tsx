import { ActionIcon, Checkbox, Group, Switch, Table, Text, TextInput, Tooltip } from '@mantine/core'
import { IconArrowBackUp } from '@tabler/icons-react'
import { useState, type ReactNode } from 'react'

import { SKILL_FLAGS, type CvSkillFlag, type CvSkillOptions } from '../../api/types'
import { isSet, skillKey } from '../../lib/skills'

const FLAG_LABELS: Record<CvSkillFlag, string> = {
  hide_in_skills: 'Скрыть в «Навыках»',
  hide_in_stacks: 'Скрыть в стеках',
  hide_achievements: 'Скрыть достижения',
  exclude_from_match: 'Исключить из мэтча',
}

const FLAG_HINTS: Record<CvSkillFlag, string> = {
  hide_in_skills: 'Нет в разделе «Навыки»; навык без опыта показывается всё равно',
  hide_in_stacks: 'Нет в строках «Стек» мест работы',
  hide_achievements: 'Достижения, все технологии которых скрыты так, по умолчанию не включаются',
  exclude_from_match: 'Не учитывается в опыте, мэтче с вакансиями и ранжировании, даже если показан',
}

/** «Настройки навыков»: hide in «Навыки» / stacks / achievements, alias (spec 018 §6.1, §6.2).
 * `own` — a variant's own options: they are marked and reset per row. */
export function SkillOptionsTable({ skills, value, own, onChange, onReset, note }: {
  skills: string[]
  /** The effective options of a skill. */
  value: (skill: string) => CvSkillOptions
  own?: (skill: string) => CvSkillOptions | undefined
  onChange: (skill: string, field: keyof CvSkillOptions, value: boolean | string) => void
  onReset?: (skill: string) => void
  note?: (skill: string) => ReactNode
}) {
  const [q, setQ] = useState('')
  const [onlySet, setOnlySet] = useState(false)
  const needle = skillKey(q)
  const rows = skills.filter((s) => {
    if (needle && !skillKey(s).includes(needle) && !skillKey(value(s).alias ?? '').includes(needle)) return false
    return !onlySet || isSet(value(s)) || !!(own && own(s))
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
            <Table.Th w={180}>Псевдоним</Table.Th>
            {SKILL_FLAGS.map((f) => (
              <Table.Th key={f} w={100} ta="center">
                <Tooltip label={FLAG_HINTS[f]} multiline w={240}><Text size="xs" fw={600}>{FLAG_LABELS[f]}</Text></Tooltip>
              </Table.Th>
            ))}
            {onReset && <Table.Th w={30} />}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((s) => {
            const options = value(s)
            const mine = own?.(s)
            return (
              <Table.Tr key={skillKey(s)}>
                <Table.Td>
                  <Group gap={6} wrap="nowrap">
                    <Text size="sm">{s}</Text>
                    {note?.(s)}
                  </Group>
                </Table.Td>
                <Table.Td>
                  <AliasInput key={options.alias ?? ''} value={options.alias ?? ''} own={mine?.alias !== undefined && own !== undefined}
                    onCommit={(alias) => onChange(s, 'alias', alias)} />
                </Table.Td>
                {SKILL_FLAGS.map((f) => (
                  <Table.Td key={f}>
                    <Tooltip label={`${FLAG_LABELS[f]}: ${s}`} openDelay={300}>
                      <Checkbox size="xs" mx="auto" w="fit-content" checked={!!options[f]} aria-label={FLAG_LABELS[f]}
                        color={mine?.[f] !== undefined ? 'orange' : undefined}
                        onChange={(e) => onChange(s, f, e.currentTarget.checked)} />
                    </Tooltip>
                  </Table.Td>
                ))}
                {onReset && (
                  <Table.Td>
                    {mine && (
                      <Tooltip label="Переопределено — вернуть унаследованное">
                        <ActionIcon size="xs" variant="subtle" color="orange" onClick={() => onReset(s)}>
                          <IconArrowBackUp size={14} />
                        </ActionIcon>
                      </Tooltip>
                    )}
                  </Table.Td>
                )}
              </Table.Tr>
            )
          })}
        </Table.Tbody>
      </Table>
      </div>
      {!rows.length && <Text size="sm" c="dimmed" mt="xs">Нет навыков.</Text>}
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
