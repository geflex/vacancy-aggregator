import { Accordion, ActionIcon, Checkbox, Group, Text, Tooltip } from '@mantine/core'
import { IconArrowBackUp } from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'
import type { CvText } from '../../../api/types'
import { BiText } from '../fields'
import { isEmptyText, merge, textOf } from '../../../lib/cv'
import { useInclude } from './context'
import type { Ctx } from './context'
import { overrideHint } from './overrides'

export function Section({ value, title, children }: { value: string; title: string; children: ReactNode }) {
  return (
    <Accordion.Item value={value}>
      <Accordion.Control><Text fw={500}>{title}</Text></Accordion.Control>
      <Accordion.Panel>{children}</Accordion.Panel>
    </Accordion.Item>
  )
}

/** «Переопределено» + «Вернуть к основе» for a path of the variant's own overrides; the hint tells
 * what is overridden and with what (spec 011 §4). */
export function Reset({ ctx, path }: { ctx: Ctx; path: string[] }) {
  if (ctx.own(path) === undefined) return null
  return (
    <Tooltip multiline maw={420} label={overrideHint(ctx, path).map((line) => <div key={line}>{line}</div>)}>
      <ActionIcon size="xs" variant="subtle" color="orange" onClick={() => ctx.set(path, undefined)}>
        <IconArrowBackUp size={14} />
      </ActionIcon>
    </Tooltip>
  )
}

/** A text override: the base value as the placeholder, saved on leaving the field. */
export function TextOverride({ ctx, path, base, label, multiline, description, unsets = [] }: {
  ctx: Ctx
  path: string[]
  base: CvText | null | undefined
  label: ReactNode
  multiline?: boolean
  description?: ReactNode
  /** Sibling keys of the same choice, taken back when a text is saved (spec 031 §4.2–§4.3). */
  unsets?: string[]
}) {
  const stored = (ctx.own(path) as CvText | undefined) ?? {}
  const [value, setValue] = useState<CvText>(stored)
  const storedJson = JSON.stringify(stored)
  const [seen, setSeen] = useState(storedJson)
  // Not while typing: an answer to an earlier save would take back what is typed since.
  const [focused, setFocused] = useState(false)
  if (!focused && seen !== storedJson) {
    setSeen(storedJson)
    setValue(stored)
  }
  const inherited = ctx.inheritedAt(path) as CvText | undefined
  const placeholder = merge(base ?? {}, inherited ?? {})
  return (
    <div>
      <Group gap={4} mb={2}>
        <Text size="sm" fw={500}>{label}</Text>
        <Reset ctx={ctx} path={path} />
      </Group>
      <div
        onFocus={() => setFocused(true)}
        onBlur={(e) => {
          if (e.currentTarget.contains(e.relatedTarget as Node)) return
          setFocused(false)
          if (JSON.stringify(value) === storedJson) return
          const text = isEmptyText(value) ? undefined : value
          const siblings = text === undefined ? [] : unsets.map((k): [string[], unknown] => [[...path.slice(0, -1), k], undefined])
          ctx.setMany([[path, text], ...siblings])
        }}>
        <BiText value={value} onChange={setValue} multiline={multiline} description={description}
          placeholder={{ ru: textOf(placeholder, 'ru'), en: textOf(placeholder, 'en') }} />
      </div>
    </div>
  )
}

export function IncludeCheckbox({ ctx, path, element, mt }: { ctx: Ctx; path: string[]; element: string; mt?: number }) {
  const { included, manual, flip } = useInclude(ctx, path, element)
  return (
    <Checkbox size="xs" mt={mt} checked={included} onChange={flip}
      color={manual ? 'orange' : undefined}
      title={manual ? (included ? 'Включено вручную' : 'Исключено вручную') : 'Автоматически'} />
  )
}

export function Include({ ctx, path, element, label }: { ctx: Ctx; path: string[]; element: string; label: ReactNode }) {
  const { included } = useInclude(ctx, path, element)
  return (
    <Group gap={4} wrap="nowrap" align="flex-start" style={{ flex: 1, minWidth: 0 }}>
      <IncludeCheckbox ctx={ctx} path={path} element={element} mt={3} />
      <div style={{ flex: 1, minWidth: 0, opacity: included ? 1 : 0.5 }}>{label}</div>
      <Reset ctx={ctx} path={[...path, 'include']} />
    </Group>
  )
}
