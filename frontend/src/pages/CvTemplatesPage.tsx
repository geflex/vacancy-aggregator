import { Accordion, ActionIcon, Alert, Badge, Button, Card, Center, Code, Group, Loader, NavLink, Select, Stack, Text, TextInput, Tooltip } from '@mantine/core'
import { getHotkeyHandler } from '@mantine/hooks'
import { modals } from '@mantine/modals'
import { IconCopy, IconDeviceFloppy, IconPlayerPlay, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useNavigate, useParams } from 'react-router'

import { ApiError } from '../api/client'
import { useCreateCvTemplate, useCvTemplates, useCvVariants, useDeleteCvTemplate, useSaveCvTemplate } from '../api/hooks'
import type { CvTemplate } from '../api/types'
import { CvPreview } from '../components/cv/Preview'
import { PageHeader } from '../components/PageHeader'
import { SplitView } from '../components/SplitView'

const ENGINE = { latex: 'LaTeX', html: 'HTML', markdown: 'Markdown', text: 'TXT' } as const
const ENGINE_COLOR = { latex: 'teal', html: 'blue', markdown: 'grape', text: 'gray' } as const

/** Resume templates: built-in ones to read and copy, own ones to edit (spec 010 §3). */
export function CvTemplatesPage() {
  const templates = useCvTemplates()
  const navigate = useNavigate()
  const { id } = useParams()
  const create = useCreateCvTemplate()
  if (templates.isPending) return <Center py="xl"><Loader /></Center>
  const list = templates.data ?? []
  const current = list.find((t) => t.id === id) ?? list[0]
  const copy = (t: CvTemplate) =>
    create.mutate({ name: `${t.name} — копия`, copy_from: t.id }, { onSuccess: (made) => navigate(`/cv/templates/${made.id}`) })
  return (
    <>
      <PageHeader>Шаблоны резюме</PageHeader>
      <Group align="flex-start" wrap="nowrap" gap="md">
        <Card withBorder padding={4} w={240} style={{ flexShrink: 0 }}>
          {list.map((t) => (
            <NavLink key={t.id} active={t.id === current?.id} onClick={() => navigate(`/cv/templates/${t.id}`)}
              label={t.name} rightSection={<Badge size="xs" variant="light" color={ENGINE_COLOR[t.engine]}>{ENGINE[t.engine]}</Badge>}
              description={t.builtin ? 'встроенный' : undefined} />
          ))}
        </Card>
        {current && <TemplateEditor key={current.id} template={current} onCopy={() => copy(current)} />}
      </Group>
    </>
  )
}

function TemplateEditor({ template, onCopy }: { template: CvTemplate; onCopy: () => void }) {
  const save = useSaveCvTemplate()
  const remove = useDeleteCvTemplate()
  const navigate = useNavigate()
  const variants = useCvVariants().data ?? []
  const [name, setName] = useState(template.name)
  const [body, setBody] = useState(template.body)
  const [checked, setChecked] = useState(template.body)
  const [variantId, setVariantId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const variant = variantId ?? (variants[0] ? String(variants[0].id) : null)
  const dirty = body !== template.body || name !== template.name

  const doSave = () => {
    if (template.builtin || !dirty) return
    setError(null)
    save.mutate({ id: template.id, name, body }, {
      onSuccess: () => setChecked(body),
      onError: (exc) => setError(exc instanceof ApiError ? exc.message : String(exc)),
    })
  }
  const doDelete = () =>
    modals.openConfirmModal({
      title: `Удалить шаблон «${template.name}»?`,
      children: <Text size="sm">Варианты с этим шаблоном перейдут на встроенный шаблон того же движка.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(template.id, { onSuccess: () => navigate('/cv/templates') }),
    })

  return (
    <div style={{ flex: 1, minWidth: 0 }}>
    <SplitView className="vacancy-split">
      <div className="vacancy-split-main" style={{ flex: 5, minWidth: 0 }}>
        <Stack gap="sm">
          <Group gap="xs" align="flex-end">
            <TextInput label="Название" value={name} readOnly={template.builtin} style={{ flex: 1 }}
              onChange={(e) => setName(e.currentTarget.value)} />
            <Badge variant="light" size="lg" color={ENGINE_COLOR[template.engine]}>{ENGINE[template.engine]}</Badge>
            <Button variant="default" leftSection={<IconCopy size={16} />} onClick={onCopy}>Копировать</Button>
            {!template.builtin && (
              <>
                <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={save.isPending} onClick={doSave}>Сохранить</Button>
                <Tooltip label="Удалить шаблон">
                  <ActionIcon size="lg" variant="subtle" color="red" onClick={doDelete}><IconTrash size={16} /></ActionIcon>
                </Tooltip>
              </>
            )}
          </Group>
          {template.builtin && (
            <Alert py="xs" color="gray">Встроенный шаблон — только для чтения. Чтобы изменить, сделайте копию.</Alert>
          )}
          {error && <Alert py="xs" color="red" title="Шаблон не сохранён">{error}</Alert>}
          <Group gap="xs" align="flex-end">
            <Select label="Предпросмотр на варианте" w={300} value={variant} allowDeselect={false}
              data={variants.map((v) => ({ value: String(v.id), label: v.name }))} onChange={setVariantId} />
            <Button variant="light" leftSection={<IconPlayerPlay size={16} />} disabled={body === checked}
              onClick={() => setChecked(body)}>Проверить</Button>
            <Text size="xs" c="dimmed">Ctrl+S — сохранить, Ctrl+Enter — проверить без сохранения</Text>
          </Group>
          <CodeEditor value={body} readOnly={template.builtin} onChange={setBody}
            onKeyDown={getHotkeyHandler([['mod+S', doSave], ['mod+Enter', () => setChecked(body)]])} />
          <ContextHelp engine={template.engine} />
        </Stack>
      </div>
      {variant ? (
        <CvPreview url={`/api/cv/templates/${template.id}/check`} body={{ body: checked, variant_id: Number(variant) }} version=""
          text={template.engine === 'markdown' || template.engine === 'text'} />
      ) : (
        <Text c="dimmed" style={{ flex: 6 }}>Нет вариантов для предпросмотра.</Text>
      )}
    </SplitView>
    </div>
  )
}

/** A monospace text with line numbers; lines do not wrap, so the numbers stay in step. */
function CodeEditor({ value, readOnly, onChange, onKeyDown }: {
  value: string
  readOnly: boolean
  onChange: (value: string) => void
  onKeyDown: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void
}) {
  const lines = value.split('\n').length
  const font: React.CSSProperties = { fontFamily: 'var(--mantine-font-family-monospace)', fontSize: 12, lineHeight: '18px' }
  return (
    // `flex-start`: a stretched textarea would take the box's (capped) height instead of its lines'.
    <div style={{ display: 'flex', alignItems: 'flex-start', border: '1px solid var(--mantine-color-default-border)', borderRadius: 4, overflow: 'auto', maxHeight: '70vh' }}>
      <pre style={{ ...font, margin: 0, padding: '8px 6px', textAlign: 'right', color: 'var(--mantine-color-dimmed)', userSelect: 'none', background: 'var(--mantine-color-default-hover)' }}>
        {Array.from({ length: lines }, (_, i) => i + 1).join('\n')}
      </pre>
      <textarea value={value} readOnly={readOnly} spellCheck={false} wrap="off" rows={lines}
        onChange={(e) => onChange(e.currentTarget.value)} onKeyDown={onKeyDown}
        style={{ ...font, flex: 1, height: lines * 18 + 16, boxSizing: 'border-box', border: 0, outline: 'none', resize: 'none', padding: 8, background: 'transparent', color: 'inherit', overflow: 'hidden', whiteSpace: 'pre' }} />
    </div>
  )
}

const CONTEXT: [string, string][] = [
  ['cv.lang, cv.level, cv.grade', 'язык (ru/en), уровень (junior…lead), грейд (Senior)'],
  ['cv.name, cv.title, cv.location, cv.about', 'шапка и «О себе» — уже на языке варианта'],
  ['cv.contacts[]', 'id, kind (telegram, email, phone, linkedin, github, site, other), label, url'],
  ['icons[kind], icons.location', 'иконка контакта под движок: <svg> или \\cvicon{…} (TikZ); в Markdown и TXT — пустая строка'],
  ['cv.companies[]', 'id, name, location, position, dates, stack[] (показываемые: с псевдонимами, без скрытых в стеках), page_break'],
  ['company.projects[], company.achievements[]', 'плоские списки: id, text (у достижения — project)'],
  ['company.groups[], company.ungrouped[]', 'по проектам: {project, achievements[]}; достижения без показанного проекта'],
  ['cv.education[]', 'name, qualification, location, dates'],
  ['cv.skills[]', 'группы навыков профиля: name, skills[] (с псевдонимами), names[] (исходные названия)'],
  ['cv.languages[]', 'name, level'],
  ['cv.labels.*', 'подписи разделов: experience, education, skills, languages, project, projects, achievements, stack, present'],
  ['cv.layout.*', 'justify, date_format, section_breaks{experience…}, filename, group_by_project (группировать по проектам)'],
  ['cv.core_skills[], cv.extra_skills[]', 'навыки без упоминания (только для мэтча); навыки без опыта'],
]

function ContextHelp({ engine }: { engine: CvTemplate['engine'] }) {
  return (
    <Accordion variant="contained">
      <Accordion.Item value="help">
        <Accordion.Control><Text size="sm" fw={500}>Справка: контекст шаблона</Text></Accordion.Control>
        <Accordion.Panel>
          <Stack gap={4}>
            {engine === 'latex' ? (
              <Text size="sm">
                Jinja с разделителями под LaTeX: <Code>{'<< выражение >>'}</Code>, <Code>{'<% блок %>'}</Code>,{' '}
                <Code>{'<# комментарий #>'}</Code>. Выражения экранируются (<Code>{'% & $ # _ { } ~ ^ \\'}</Code>);
                без экранирования — <Code>{'| raw'}</Code>, ссылка для <Code>\href</Code> — <Code>{'| texurl'}</Code>.
                Шрифты — Tinos и стандартные TeX Live; свои файлы не подключаются.
              </Text>
            ) : engine === 'html' ? (
              <Text size="sm">
                Jinja: <Code>{'{{ выражение }}'}</Code>, <Code>{'{% блок %}'}</Code>; выражения экранируются как HTML,
                без экранирования — <Code>{'| raw'}</Code>. Страница — A4; внешние ресурсы не подключайте.
              </Text>
            ) : engine === 'markdown' ? (
              <Text size="sm">
                Jinja: <Code>{'{{ выражение }}'}</Code>, <Code>{'{% блок %}'}</Code>; выражения экранируются под Markdown
                (<Code>{'* _ [ ] < >'}</Code>, <Code>#</Code> и <Code>-</Code> в начале строки), без экранирования —{' '}
                <Code>{'| raw'}</Code> (и для вывода макроса), ссылка — <Code>{'| mdurl'}</Code>. Пробелы в конце строк
                убираются, подряд идущие пустые строки схлопываются в одну.
              </Text>
            ) : (
              <Text size="sm">
                Jinja: <Code>{'{{ выражение }}'}</Code>, <Code>{'{% блок %}'}</Code>; простой текст, без экранирования.
                Пробелы в конце строк убираются, подряд идущие пустые строки схлопываются в одну.
              </Text>
            )}
            <Text size="sm">Шаблон работает в песочнице: доступен только контекст ниже.</Text>
            {CONTEXT.map(([field, what]) => (
              <Group key={field} gap="xs" wrap="nowrap" align="flex-start">
                <Code style={{ flexShrink: 0 }}>{field}</Code>
                <Text size="sm">{what}</Text>
              </Group>
            ))}
          </Stack>
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  )
}
