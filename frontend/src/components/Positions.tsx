import { Checkbox, Stack, Text } from '@mantine/core'
import { modals } from '@mantine/modals'

import { api } from '../api/client'
import type { Metadata, VacancyDetail } from '../api/types'
import { formatSalary, formatValue } from '../lib/format'

export const SALARY_KEYS = ['salary_from', 'salary_to', 'salary_currency', 'salary_period', 'salary_gross']

/** The merged field a metadata key belongs to: the salary fields are one (spec 006 §3.2 p.5). */
export function positionKey(name: string): string {
  return SALARY_KEYS.includes(name) ? 'salary' : name
}

function valueOf(md: Metadata, key: string): unknown {
  if (key !== 'salary') return md[key]
  const salary = Object.fromEntries(SALARY_KEYS.filter((k) => md[k] != null).map((k) => [k, md[k]]))
  return Object.keys(salary).length ? salary : undefined
}

function isEmpty(value: unknown): boolean {
  return value == null || value === '' || (Array.isArray(value) && !value.length)
}

function normalized(value: unknown): string {
  if (typeof value === 'string') return value.split(/\s+/).filter(Boolean).join(' ').toLowerCase()
  if (Array.isArray(value)) return JSON.stringify(value.map(normalized).sort())
  if (value && typeof value === 'object') return JSON.stringify(Object.entries(value).sort())
  return JSON.stringify(value)
}

/** Values differ the way the merge compares them: case, spaces and list order aside. */
export function differs(a: unknown, b: unknown): boolean {
  if (isEmpty(a) || isEmpty(b)) return isEmpty(a) !== isEmpty(b)
  return normalized(a) !== normalized(b)
}

/** The vacancy's value of the key differs from the position's (spec 006 §3.4). */
export function positionDiffers(vacancy: VacancyDetail, name: string): boolean {
  const key = positionKey(name)
  return vacancy.group_size > 1 && differs(valueOf(vacancy.metadata, key), valueOf(vacancy.position_metadata, key))
}

export function formatPositionValue(md: Metadata, name: string): string {
  const key = positionKey(name)
  return key === 'salary' ? formatSalary(md) ?? '—' : formatValue(key, md[key])
}

/** After a field of a linked vacancy is edited: offer to take it for the position (006 §3.4). */
export function offerApplyToPosition(vacancy: VacancyDetail, name: string, onDone: () => void) {
  if (name === 'title' || name === 'description_text' || !positionDiffers(vacancy, name)) return
  const key = positionKey(name)
  modals.openConfirmModal({
    title: 'Применить к позиции?',
    children: (
      <Text size="sm">
        У позиции сейчас: <b>{formatPositionValue(vacancy.position_metadata, name)}</b>. Брать значение этой вакансии
        (и дальше следовать за ним)?
      </Text>
    ),
    labels: { confirm: 'Применить', cancel: 'Не надо' },
    onConfirm: () =>
      api(`/groups/${vacancy.group_id}/resolutions/${key}`, { method: 'PUT', json: { from: vacancy.id } }).then(onDone),
  })
}

/** Unlink with «Сохранить значения позиции» (spec 006 §2.1). */
export function confirmUnlink(onConfirm: (keepValues: boolean) => void) {
  let keep = false
  modals.openConfirmModal({
    title: 'Отлинковать вакансию?',
    children: (
      <Stack gap="xs">
        <Text size="sm">Вакансия уйдёт в отдельную позицию с копией приоритета, заметок и «скрыта».</Text>
        <Checkbox
          label="Сохранить значения позиции"
          description="Разрешённые у позиции поля, которые отличаются от значений вакансии, станут её ручными правками"
          onChange={(e) => (keep = e.currentTarget.checked)}
        />
      </Stack>
    ),
    labels: { confirm: 'Отлинковать', cancel: 'Отмена' },
    onConfirm: () => onConfirm(keep),
  })
}
