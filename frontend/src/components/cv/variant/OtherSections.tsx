import {
  Anchor,
  Group,
  MultiSelect,
  NumberInput,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
} from '@mantine/core'
import { useState } from 'react'
import { Link } from 'react-router'
import { useCvTemplates } from '../../../api/hooks'
import type { CvEngine } from '../../../api/types'
import { FilenameHint, SubstitutionsHint } from '../fields'
import { ContactIcon } from '../ContactIcon'
import { contactKindLabel } from '../../../lib/contacts'
import { isEmptyText, textOf } from '../../../lib/cv'
import { ProjectSwitches } from './ExperienceSection'
import { Include, Reset, TextOverride } from './common'
import { companiesInOrder } from './context'
import type { Ctx } from './context'

export function HeadSection({ ctx }: { ctx: Ctx }) {
  const level = ctx.effective.level ?? 'senior'
  const p = ctx.profile
  const about = isEmptyText(p.about_by_level[level]) ? p.about : p.about_by_level[level]
  return (
    <Stack gap="sm">
      <TextOverride ctx={ctx} path={['title']} base={p.levels[level].title} label="Заголовок" description={<SubstitutionsHint />} />
      <TextOverride ctx={ctx} path={['about']} base={about} label="«О себе»" multiline description={<SubstitutionsHint />} />
    </Stack>
  )
}

export function OtherSection({ ctx }: { ctx: Ctx }) {
  const lang = ctx.effective.lang ?? 'ru'
  const p = ctx.profile
  return (
    <Stack gap="xs">
      <Text size="sm" fw={500}>Образование</Text>
      {p.education.map((e) => (
        <Include key={e.id} ctx={ctx} path={['education', e.id]} element={`education.${e.id}`}
          label={<Text size="sm">{textOf(e.name, lang)} {e.start ? `${e.start}–` : ''}{e.end}</Text>} />
      ))}
      <Text size="sm" fw={500} mt="xs">Языки</Text>
      {p.languages.map((l) => (
        <Stack key={l.id} gap={2}>
          <Include ctx={ctx} path={['languages', l.id]} element={`languages.${l.id}`}
            label={<Text size="sm">{textOf(l.name, lang)} – {textOf(l.level, lang)}</Text>} />
          <div style={{ paddingLeft: 24 }}>
            <TextOverride ctx={ctx} path={['languages', l.id, 'level']} base={l.level} label={<Text size="xs">Уровень в этом варианте</Text>} />
          </div>
        </Stack>
      ))}
      <Text size="sm" fw={500} mt="xs">Контакты</Text>
      {p.contacts.map((c) => (
        <Include key={c.id} ctx={ctx} path={['contacts', c.id]} element={`contacts.${c.id}`} label={
          <Group gap={6} wrap="nowrap">
            <ContactIcon kind={c.kind} />
            <Text size="sm">{c.label}</Text>
            <Text size="xs" c="dimmed">{contactKindLabel(c.kind)}</Text>
            {c.off_by_default && <Text size="xs" c="dimmed">· в профиле выключен по умолчанию</Text>}
          </Group>
        } />
      ))}
    </Stack>
  )
}

export function LayoutSection({ ctx }: { ctx: Ctx }) {
  const layout = ctx.effective.layout ?? {}
  const [filename, setFilename] = useState(layout.filename ?? '')
  const [seen, setSeen] = useState(layout.filename)
  const [editingFilename, setEditingFilename] = useState(false)
  if (!editingFilename && seen !== layout.filename) {
    setSeen(layout.filename)
    setFilename(layout.filename ?? '')
  }
  const templates = useCvTemplates().data ?? []
  const resolved = ctx.variant.resolution.cv.layout
  const template = resolved.template
  const options = (engine: CvEngine) => templates.filter((t) => t.engine === engine).map((t) => ({ value: t.id, label: t.name }))
  const sections = [
    { value: 'experience', label: 'Опыт' },
    { value: 'education', label: 'Образование' },
    { value: 'skills', label: 'Навыки' },
    { value: 'languages', label: 'Языки' },
  ] as const
  // Breaks before companies (also the checkbox in a company's card) and before sections (spec 010 §7.2).
  const companies = companiesInOrder(ctx).filter((c) => ctx.variant.resolution.cv.companies.some((r) => r.id === c.id))
  const breaks = [
    ...companies.filter((c) => ctx.effective.companies?.[c.id]?.page_break === true).map((c) => `company:${c.id}`),
    ...sections.filter((s) => layout.section_breaks?.[s.value] === true).map((s) => `section:${s.value}`),
  ]
  const setBreaks = (next: string[]) => {
    const value = (path: string[], on: boolean) => (on ? true : ctx.inheritedAt(path) === true ? false : undefined)
    ctx.setMany([
      ...companies.map((c): [string[], unknown] => {
        const path = ['companies', c.id, 'page_break']
        return [path, value(path, next.includes(`company:${c.id}`))]
      }),
      ...sections.map((s): [string[], unknown] => {
        const path = ['layout', 'section_breaks', s.value]
        return [path, value(path, next.includes(`section:${s.value}`))]
      }),
    ])
  }
  return (
    <Stack gap="sm">
      <Group gap={4} align="flex-end">
        <Select size="xs" label="Шаблон PDF" w={320} allowDeselect={false} value={template}
          description={<>Движок — LaTeX или HTML; свои шаблоны — в <Anchor component={Link} to="/cv/templates" size="xs">«Шаблонах»</Anchor></>}
          data={[{ group: 'LaTeX', items: options('latex') }, { group: 'HTML', items: options('html') }]}
          onChange={(t) => ctx.set(['layout', 'template'], t)} />
        <Reset ctx={ctx} path={['layout', 'template']} />
      </Group>
      <Group gap="md" align="flex-end">
        <Group gap={4} align="flex-end">
          <Select size="xs" label="Шаблон Markdown" w={250} allowDeselect={false} value={resolved.markdown_template}
            data={options('markdown')} onChange={(t) => ctx.set(['layout', 'markdown_template'], t)} />
          <Reset ctx={ctx} path={['layout', 'markdown_template']} />
        </Group>
        <Group gap={4} align="flex-end">
          <Select size="xs" label="Шаблон TXT" w={250} allowDeselect={false} value={resolved.text_template}
            data={options('text')} onChange={(t) => ctx.set(['layout', 'text_template'], t)} />
          <Reset ctx={ctx} path={['layout', 'text_template']} />
        </Group>
      </Group>
      <Group gap="md"><ProjectSwitches ctx={ctx} /></Group>
      <MultiSelect size="xs" label="Разрыв страницы перед" placeholder="—" clearable value={breaks} onChange={setBreaks}
        description="Перед компанией (как чекбокс в её карточке) или перед разделом"
        data={[
          { group: 'Компании', items: companies.map((c) => ({ value: `company:${c.id}`, label: c.name })) },
          { group: 'Разделы', items: sections.map((s) => ({ value: `section:${s.value}`, label: s.label })) },
        ]} />
      <Group gap={4}>
        <Switch size="xs" label="Выравнивание по ширине" checked={layout.justify !== false}
          onChange={(e) => ctx.set(['layout', 'justify'], e.currentTarget.checked)} />
        <Reset ctx={ctx} path={['layout', 'justify']} />
      </Group>
      <Group gap={4} align="flex-end">
        <Select size="xs" label="Формат дат" w={200} allowDeselect={false} value={layout.date_format ?? 'YYYY.MM'}
          data={[{ value: 'YYYY.MM', label: '2025.07' }, { value: 'MM.YYYY', label: '07.2025' }, { value: 'month', label: 'июль 2025' }]}
          onChange={(v) => ctx.set(['layout', 'date_format'], v)} />
        <Reset ctx={ctx} path={['layout', 'date_format']} />
      </Group>
      <Group gap={4} align="flex-end">
        <TextInput size="xs" label="Имя файла" w={360} placeholder="{name}_{grade}_Python" value={filename}
          description={<FilenameHint />}
          onChange={(e) => setFilename(e.currentTarget.value)}
          onFocus={() => setEditingFilename(true)}
          onBlur={() => {
            setEditingFilename(false)
            if (filename !== (layout.filename ?? '')) ctx.set(['layout', 'filename'], filename.trim() || undefined)
          }} />
        <Reset ctx={ctx} path={['layout', 'filename']} />
      </Group>
      <Group gap={4} align="flex-end">
        <NumberInput size="xs" label="Не больше страниц" w={160} min={1} value={layout.max_pages ?? ''}
          description="Предупреждение при экспорте"
          onChange={(v) => ctx.set(['layout', 'max_pages'], typeof v === 'number' ? v : undefined)} />
        <Reset ctx={ctx} path={['layout', 'max_pages']} />
      </Group>
    </Stack>
  )
}
