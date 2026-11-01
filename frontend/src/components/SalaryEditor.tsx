import { ActionIcon, Autocomplete, Group, NumberInput, Select, Stack, Text, Tooltip } from '@mantine/core'
import { IconArrowBackUp } from '@tabler/icons-react'
import { useState } from 'react'

import type { Mention, Metadata } from '../api/types'
import { valueLabel } from '../lib/format'
import { valueSpans } from '../lib/pick'
import { parseNumber } from '../lib/textmap'
import { EDITOR_ROOT, EditorButtons, selectEnter, useEditorKeys, usePickMode, useSelectOnMount } from './EditorParts'
import { extractText, usePicker } from './Picker'
import { SALARY_KEYS } from './Positions'

// «не задано» clears the field (spec 008 §2.1).
const UNSET = { value: '', label: 'не задано' }
const PERIODS = [UNSET, ...['month', 'year', 'hour', 'unit'].map((p) => ({ value: p, label: valueLabel('salary_period', p) }))]
const TAXES = [UNSET, { value: 'false', label: 'net' }, { value: 'true', label: 'gross' }]

/** Where the salary is in the text: the amounts and the currency (spec 008 §2.1). */
export function salarySpans(md: Metadata, text: string, mentions: Mention[]) {
  return ['salary_from', 'salary_to', 'salary_currency'].flatMap((k) => valueSpans(k, md[k], text, mentions))
}

/**
 * The salary fields, placeholders instead of labels, wrapped when they do not fit (spec 008
 * §2.1). Saves the changed fields only (`null` — cleared) and drops the overrides reverted to
 * the platform's values.
 */
export function SalaryEditor({ initial, platform, overridden, currencies, onSave, onCancel }: {
  initial: Metadata
  /** The platform's values and the overridden fields: for «Вернуть значения с площадки». */
  platform: Metadata
  overridden: string[]
  currencies: string[]
  onSave: (set: Metadata, reset: string[]) => void
  onCancel: () => void
}) {
  const picker = usePicker()
  const [v, setV] = useState<Metadata>(() => Object.fromEntries(SALARY_KEYS.map((k) => [k, initial[k] ?? null])))
  // A single number picked goes to the amount focused last.
  const [amount, setAmount] = useState<'salary_from' | 'salary_to'>('salary_from')
  const [hint, setHint] = useState<string | null>(null)
  const set = (k: string, value: unknown) => setV((old) => ({ ...old, [k]: value === '' || value === undefined ? null : value }))

  // Fields reverted to the platform's values: reset, unless edited again.
  const [reverted, setReverted] = useState<string[]>([])
  const revert = () => {
    setV((old) => ({ ...old, ...Object.fromEntries(overridden.map((k) => [k, platform[k] ?? null])) }))
    setReverted(overridden)
  }
  const save = () => {
    const reset = reverted.filter((k) => v[k] === (platform[k] ?? null))
    const changed = SALARY_KEYS.filter((k) => !reset.includes(k) && v[k] !== (initial[k] ?? null))
    onSave(Object.fromEntries(changed.map((k) => [k, v[k]])), reset)
  }
  const saveSoon = useEditorKeys(save, onCancel)
  const from = useSelectOnMount()

  usePickMode('salary', async (pick) => {
    const { metadata } = await extractText(pick.text)
    const found = Object.fromEntries(SALARY_KEYS.filter((k) => metadata[k] != null).map((k) => [k, metadata[k]]))
    // A lone amount (the extractor gives it as both "from" and "to") goes to the amount focused last.
    if (found.salary_from != null && found.salary_from === found.salary_to) {
      const value = found.salary_from
      delete found.salary_from
      delete found.salary_to
      found[amount] = value
    }
    // "month" is the extractor's default, not something the fragment says.
    if (found.salary_period === 'month' && v.salary_period) delete found.salary_period
    if (!Object.keys(found).length) {
      const number = parseNumber(pick.text)
      const currency = currencies.find((c) => c.toLowerCase() === pick.text.trim().toLowerCase())
      if (number !== null) found[amount] = number
      else if (currency) found.salary_currency = currency
    }
    setHint(Object.keys(found).length ? null : `не распознано: ${pick.text}`)
    setV((old) => ({ ...old, ...found }))
  }, picker?.map ? salarySpans(v, picker.map.text, picker.mentions) : [])

  return (
    <Stack gap={2} {...EDITOR_ROOT}>
      <Group gap={4} wrap="wrap">
        <NumberInput ref={from} size="xs" flex="1 1 100px" miw={100} placeholder="от" thousandSeparator=" " hideControls value={(v.salary_from as number) ?? ''}
          onFocus={() => setAmount('salary_from')} onChange={(x) => set('salary_from', x)} />
        <NumberInput size="xs" flex="1 1 100px" miw={100} placeholder="до" thousandSeparator=" " hideControls value={(v.salary_to as number) ?? ''}
          onFocus={() => setAmount('salary_to')} onChange={(x) => set('salary_to', x)} />
        <Autocomplete size="xs" flex="0 0 72px" placeholder="валюта" data={currencies} onOptionSubmit={saveSoon} value={(v.salary_currency as string) ?? ''}
          onChange={(x) => set('salary_currency', x.trim().toUpperCase())} />
        <Select size="xs" allowDeselect={false} flex="1 1 110px" miw={110} placeholder="период" data={PERIODS} onOptionSubmit={saveSoon} onKeyDownCapture={selectEnter(save)} comboboxProps={{ width: 'max-content' }}
          value={(v.salary_period as string) ?? null} onChange={(x) => set('salary_period', x)} />
        <Select size="xs" allowDeselect={false} flex="1 1 90px" miw={90} placeholder="налоги" data={TAXES} onOptionSubmit={saveSoon} onKeyDownCapture={selectEnter(save)}
          value={v.salary_gross == null ? null : String(v.salary_gross)} onChange={(x) => set('salary_gross', x ? x === 'true' : null)} />
        <Group gap={4} wrap="nowrap" ml="auto">
          {overridden.length > 0 && (
            <Tooltip label="Вернуть значения с площадки">
              <ActionIcon color="orange" variant="subtle" onClick={revert}><IconArrowBackUp size={14} /></ActionIcon>
            </Tooltip>
          )}
          <EditorButtons onSave={save} onCancel={onCancel} />
        </Group>
      </Group>
      {hint && <Text size="xs" c="orange.7">{hint}</Text>}
    </Stack>
  )
}
