import { ActionIcon, Checkbox, Group, Text, TextInput, Textarea, Tooltip } from '@mantine/core'
import { IconArrowDown, IconArrowUp, IconLanguage, IconTrash } from '@tabler/icons-react'
import type { ReactNode } from 'react'

import type { CvText } from '../../api/types'

type BiTextProps = {
  label?: ReactNode
  value: CvText | null | undefined
  onChange: (value: CvText) => void
  multiline?: boolean
  description?: ReactNode
  placeholder?: { ru?: string; en?: string }
}

type Lang = 'ru' | 'en'

/** The browser sizes a textarea by its text (B62): `autosize` measures every field with a hidden
 * copy on mounting — a resume company with its achievements opened ~50 ms slower. */
const FIELD_SIZING = typeof CSS !== 'undefined' && CSS.supports('field-sizing', 'content')

/** Yandex Translator with the other language's text (spec 010 §7.3). */
function translateUrl(from: Lang, to: Lang, text: string): string {
  const query = new URLSearchParams({ source_lang: from, target_lang: to, text })
  return `https://translate.yandex.ru/?${query}`
}

function TranslateLink({ from, to, text }: { from: Lang; to: Lang; text: string }) {
  const label = text ? `Перевести ${from.toUpperCase()} → ${to.toUpperCase()} в Яндекс Переводчике` : `Нет текста ${from.toUpperCase()} для перевода`
  return (
    <Tooltip label={label}>
      <ActionIcon size="xs" variant="subtle" color="gray" component="a" target="_blank" rel="noreferrer"
        href={text ? translateUrl(from, to, text) : undefined} disabled={!text} tabIndex={-1}>
        <IconLanguage size={14} />
      </ActionIcon>
    </Tooltip>
  )
}

/** A bilingual text: RU and EN side by side (spec 009 §10), each with a link to translate the
 * other one. */
export function BiText({ label, value, onChange, multiline, description, placeholder }: BiTextProps) {
  const field = (lang: Lang) => {
    const other: Lang = lang === 'ru' ? 'en' : 'ru'
    const source = value?.[other]?.trim() || placeholder?.[other]?.trim() || ''
    const props = {
      size: 'xs' as const,
      value: value?.[lang] ?? '',
      placeholder: placeholder?.[lang] ?? lang.toUpperCase(),
      onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
        onChange({ ...value, [lang]: e.currentTarget.value || null }),
      leftSection: <Text size="xs" c="dimmed">{lang.toUpperCase()}</Text>,
      leftSectionWidth: 30,
      rightSection: <TranslateLink from={other} to={lang} text={source} />,
      rightSectionPointerEvents: 'all' as const,
      style: { flex: 1 },
    }
    if (!multiline) return <TextInput {...props} />
    return FIELD_SIZING
      ? <Textarea {...props} rows={1} styles={{ input: { fieldSizing: 'content' } as React.CSSProperties }} />
      : <Textarea {...props} autosize minRows={1} />
  }
  return (
    <div>
      {label && <Text size="sm" fw={500} mb={2}>{label}</Text>}
      <Group gap="xs" align="flex-start" wrap="nowrap">
        {field('ru')}
        {field('en')}
      </Group>
      {description && <Text size="xs" c="dimmed" mt={2}>{description}</Text>}
    </div>
  )
}

/** Up, down, delete for an item of a list. */
export function ItemActions({ index, count, onMove, onDelete, defaultOn }: {
  index: number
  count: number
  onMove: (from: number, to: number) => void
  onDelete?: () => void
  /** «Включён по умолчанию» of a profile item a variant includes (spec 009 §3.1). */
  defaultOn?: { off: boolean | undefined; onChange: (off: boolean | undefined) => void }
}) {
  return (
    <Group gap={2} wrap="nowrap">
      {defaultOn && <DefaultOn {...defaultOn} />}
      <ActionIcon size="sm" variant="subtle" disabled={index === 0} onClick={() => onMove(index, index - 1)}>
        <IconArrowUp size={14} />
      </ActionIcon>
      <ActionIcon size="sm" variant="subtle" disabled={index === count - 1} onClick={() => onMove(index, index + 1)}>
        <IconArrowDown size={14} />
      </ActionIcon>
      {onDelete && (
        <Tooltip label="Удалить">
          <ActionIcon size="sm" variant="subtle" color="red" onClick={onDelete}><IconTrash size={14} /></ActionIcon>
        </Tooltip>
      )}
    </Group>
  )
}

/** A bare checkbox (spec 009 §3.1): off — the item is in a variant only where it includes it. */
export function DefaultOn({ off, onChange }: { off: boolean | undefined; onChange: (off: boolean | undefined) => void }) {
  return (
    <Tooltip label="Включён в резюме по умолчанию; без отметки — только где вариант включит его сам">
      <Checkbox size="xs" mr={4} checked={!off} onChange={(e) => onChange(e.currentTarget.checked ? undefined : true)} />
    </Tooltip>
  )
}

const YEARS = '«{years}» — общий стаж в полных годах по датам компаний резюме, округление вниз: 5 лет 11 мес. → 5'
const GRADE = '«{grade}» — грейд уровня варианта (Junior, Middle, Senior, Lead; задаётся в «Справочниках»)'

/** Substitutions in texts (spec 009 §3.1, spec 010 §7.1). */
export function SubstitutionsHint() {
  return <>{YEARS}; {GRADE}; «{'{{'}» и «{'}}'}» — фигурные скобки.</>
}

export function FilenameHint() {
  return (
    <>
      «{'{name}'}» — имя (EN), «{'{grade}'}» — грейд, «{'{title}'}» — заголовок, «{'{lang}'}» — язык;
      кириллица транслитерируется. Исходник — то же имя с .tex / .html
    </>
  )
}
