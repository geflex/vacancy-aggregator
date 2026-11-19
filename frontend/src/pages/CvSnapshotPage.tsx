import { Alert, Anchor, Badge, Button, Card, Group, SegmentedControl, Select, Stack, Text, Textarea, TextInput, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconCamera, IconCode, IconCopy, IconDownload, IconExternalLink, IconFileText, IconFileTypography, IconGitBranch, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { useCvFile, useCvSnapshot, useDeleteCvFile, useDeleteCvSnapshot, usePatchCvFile, useRenameCvSnapshot } from '../api/hooks'
import type { CvLibraryApplication } from '../api/types'
import { CreateDocumentModal } from '../components/cv/CreateDocumentModal'
import { SnapshotCopyModal } from '../components/cv/Divergence'
import { CvPreview } from '../components/cv/Preview'
import { PageHeader } from '../components/PageHeader'
import { SplitView } from '../components/SplitView'
import { OUTCOME_COLORS, STAGE_COLORS, useLabels } from '../lib/applications'
import { LANGS } from '../lib/cv'
import { formatDate, plural } from '../lib/format'
import { QueryStatus } from '../components/QueryStatus'

function formatSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} МБ` : `${Math.max(1, Math.round(bytes / 1024))} КБ`
}

export function ApplicationsList({ applications }: { applications: CvLibraryApplication[] }) {
  const labels = useLabels()
  if (!applications.length) return <Text size="sm" c="dimmed">Откликов нет.</Text>
  return (
    <Stack gap={4}>
      {applications.map((a) => (
        <Group key={`${a.vacancy_id}-${a.applied_at}`} gap={6} wrap="nowrap">
          <Text size="xs" c="dimmed" style={{ whiteSpace: 'nowrap' }}>{formatDate(a.applied_at)}</Text>
          <Anchor component={Link} to={`/vacancies/${a.vacancy_id}`} size="sm" truncate style={{ minWidth: 0 }}>
            {a.company ? `${a.company} — ` : ''}{a.title}
          </Anchor>
          <Badge size="xs" color={STAGE_COLORS[a.stage] ?? 'gray'}>{labels.stage(a.stage)}</Badge>
          {a.outcome && <Badge size="xs" variant="outline" color={OUTCOME_COLORS[a.outcome] ?? 'gray'}>{labels.outcome(a.outcome)}</Badge>}
        </Group>
      ))}
    </Stack>
  )
}

function usedText(count: number): string {
  return count
    ? `Используется в ${count} ${plural(count, 'отклике', 'откликах', 'откликах')} — файлы в откликах останутся.`
    : 'Откликов с ним нет.'
}

/** Name input saved on blur. */
export function NameInput({ value, onSave }: { value: string; onSave: (name: string) => void }) {
  const [name, setName] = useState(value)
  const [saved, setSaved] = useState(value)
  if (saved !== value) {
    setSaved(value)
    setName(value)
  }
  return (
    <TextInput label="Название" value={name} onChange={(e) => setName(e.currentTarget.value)} style={{ flex: 1 }}
      onBlur={() => name.trim() && name !== value && onSave(name.trim())} />
  )
}

const MODES = [
  { value: 'pdf', label: 'PDF' },
  { value: 'markdown', label: 'Markdown' },
  { value: 'text', label: 'TXT' },
]

/** A snapshot: an unchangeable copy of a variant's resume made by an application (spec 016 §3). */
export function CvSnapshotPage() {
  const id = Number(useParams().id)
  const snapshot = useCvSnapshot(id)
  const rename = useRenameCvSnapshot(id)
  const remove = useDeleteCvSnapshot()
  const navigate = useNavigate()
  const [mode, setMode] = useState('pdf')
  const [copying, setCopying] = useState<'copy' | 'child' | null>(null)
  const [tex, setTex] = useState(false)
  const [pickedLang, setPickedLang] = useState<string | null>(null)
  if (snapshot.data === undefined) return <QueryStatus query={snapshot} />
  if (!snapshot.data) return <Alert color="red">Снимок не найден</Alert>
  const s = snapshot.data
  const langs = [s.lang, ...s.alternates.map((a) => a.lang)].filter((l): l is string => !!l)
  const viewLang = pickedLang && langs.includes(pickedLang) ? pickedLang : (s.lang ?? 'ru')
  const alt = s.alternates.find((a) => a.lang === viewLang)  // null — the main language
  const langQuery = alt ? `lang=${alt.lang}` : ''
  const query = (extra = '') => [extra, langQuery].filter(Boolean).join('&')
  const withQuery = (path: string, extra = '') => (query(extra) ? `${path}?${query(extra)}` : path)
  const available = MODES.filter((m) => m.value === 'pdf' || (m.value === 'markdown' ? s.has_markdown : s.has_text))
  const url = mode === 'pdf' ? withQuery(`/api/cv/snapshots/${id}/pdf`, 'download=false') : withQuery(`/api/cv/snapshots/${id}/${mode}`)
  const pdfName = alt ? alt.pdf_name : s.pdf_name
  const pdfSize = alt ? alt.pdf_size : s.pdf_size
  const confirmDelete = () =>
    modals.openConfirmModal({
      title: `Удалить снимок «${s.name}» из библиотеки?`,
      children: <Text size="sm">{usedText(s.applications.length)}</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(id, { onSuccess: () => navigate('/cv') }),
    })
  return (
    <>
      <PageHeader>{`Снимок: ${s.name}`}</PageHeader>
      <SplitView className="vacancy-split">
        <div className="vacancy-split-main" style={{ flex: 5 }}>
          <Stack gap="sm">
            <Card withBorder>
              <Stack gap="xs">
                <Group gap="xs" align="flex-end">
                  <NameInput value={s.name} onSave={(name) => rename.mutate(name)} />
                  <Button variant="subtle" color="red" leftSection={<IconTrash size={14} />} onClick={confirmDelete}>Удалить</Button>
                </Group>
                <Group gap="xs" wrap="nowrap" align="flex-start">
                  <IconCamera size={16} color="var(--mantine-color-teal-6)" style={{ flexShrink: 0, marginTop: 2 }} />
                  <Text size="sm">
                    Снимок от {formatDate(s.created_at)}{s.manual && ', сделан вручную'} — не меняется при правке профиля, варианта и шаблонов.
                    {s.manual && ' Автоматически не удаляется.'}
                  </Text>
                </Group>
                <Group gap="xs">
                  {s.lang && <Badge variant="light">{s.lang.toUpperCase()}</Badge>}
                  {s.errors > 0 && <Badge color="red">ошибок: {s.errors}</Badge>}
                  {s.document ? (
                    <>
                      <Text size="sm" c="dimmed">TeX-документ:</Text>
                      <Anchor component={Link} to={`/cv/documents/${s.document.id}`} size="sm">{s.document.name}</Anchor>
                    </>
                  ) : (
                    <>
                      <Text size="sm" c="dimmed">Вариант:</Text>
                      {s.variant ? (
                        <Anchor component={Link} to={`/cv/${s.variant.id}`} size="sm">{s.variant.name}</Anchor>
                      ) : (
                        <Text size="sm" c="dimmed">удалён</Text>
                      )}
                    </>
                  )}
                </Group>
                <Group gap="xs">
                  <Button size="xs" component="a" href={withQuery(`/api/cv/snapshots/${id}/pdf`)} leftSection={<IconDownload size={14} />}>PDF</Button>
                  <Button size="xs" variant="subtle" component="a" target="_blank" href={withQuery(`/api/cv/snapshots/${id}/pdf`, 'download=false')}
                    leftSection={<IconExternalLink size={14} />}>Открыть PDF</Button>
                  {s.source_name && (
                    <Button size="xs" variant="subtle" component="a" href={withQuery(`/api/cv/snapshots/${id}/source`)} leftSection={<IconCode size={14} />}>
                      Исходник
                    </Button>
                  )}
                  <Text size="xs" c="dimmed" ml="auto">{pdfName} · {formatSize(pdfSize)}</Text>
                </Group>
                <Group gap="xs">
                  {s.source_name?.endsWith('.tex') && (
                    <Button size="xs" variant="light" color="violet" leftSection={<IconFileTypography size={14} />} onClick={() => setTex(true)}>
                      Править как TeX
                    </Button>
                  )}
                  {!s.document && <>
                  <Tooltip label="Снимок сделан до версий профиля — у него нет основы" disabled={s.has_base}>
                    <Button size="xs" variant="light" leftSection={<IconCopy size={14} />} disabled={!s.has_base}
                      onClick={() => setCopying('copy')}>Копировать</Button>
                  </Tooltip>
                  <Tooltip label="Снимок сделан до версий профиля — у него нет основы" disabled={s.has_base}>
                    <Button size="xs" variant="light" leftSection={<IconGitBranch size={14} />} disabled={!s.has_base}
                      onClick={() => setCopying('child')}>Создать наследника</Button>
                  </Tooltip>
                  </>}
                  {s.profile_version && (
                    <Text size="xs" c="dimmed" ml="auto">
                      профиль версии {s.profile_version.number} от {formatDate(s.profile_version.created_at)}
                    </Text>
                  )}
                </Group>
              </Stack>
            </Card>
            {s.children.length > 0 && (
              <Card withBorder>
                <Text fw={500} mb="xs">Наследники</Text>
                <Stack gap={4}>
                  {s.children.map((c) => (
                    <Anchor key={c.id} component={Link} to={`/cv/${c.id}`} size="sm">{c.name}</Anchor>
                  ))}
                </Stack>
              </Card>
            )}
            <Card withBorder>
              <Text fw={500} mb="xs">Отклики</Text>
              <ApplicationsList applications={s.applications} />
            </Card>
          </Stack>
        </div>
        <div className="vacancy-split-side" style={{ flex: 6, display: 'flex', flexDirection: 'column', gap: 8 }}>
          {(available.length > 1 || langs.length > 1) && (
            <Group gap="xs" style={{ alignSelf: 'flex-start' }}>
              {available.length > 1 && (
                <SegmentedControl size="xs" value={mode} onChange={setMode} data={available} />
              )}
              {langs.length > 1 && (
                <SegmentedControl size="xs" value={viewLang} onChange={setPickedLang}
                  data={langs.map((l) => ({ value: l, label: l.toUpperCase() }))} />
              )}
            </Group>
          )}
          <CvPreview key={`${mode}-${viewLang}`} url={url} version={String(id)} text={mode !== 'pdf'} />
        </div>
      </SplitView>
      <SnapshotCopyModal snapshot={copying ? { id: s.id, name: s.name } : null} child={copying === 'child'} onClose={() => setCopying(null)} />
      <CreateDocumentModal opened={tex} source={{ origin: 'snapshot', id: s.id, name: s.name }} onClose={() => setTex(false)} />
    </>
  )
}

/** A resume file in the library (spec 016 §4). */
export function CvFilePage() {
  const id = Number(useParams().id)
  const file = useCvFile(id)
  const patch = usePatchCvFile(id)
  const remove = useDeleteCvFile()
  const navigate = useNavigate()
  if (file.data === undefined) return <QueryStatus query={file} />
  if (!file.data) return <Alert color="red">Файл не найден</Alert>
  const f = file.data
  const pdf = f.content_type === 'application/pdf' || f.filename.toLowerCase().endsWith('.pdf')
  const confirmDelete = () =>
    modals.openConfirmModal({
      title: `Удалить файл «${f.name}» из библиотеки?`,
      children: <Text size="sm">{usedText(f.applications.length)}</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(id, { onSuccess: () => navigate('/cv') }),
    })
  return (
    <>
      <PageHeader>{`Файл: ${f.name}`}</PageHeader>
      <SplitView className="vacancy-split">
        <div className="vacancy-split-main" style={{ flex: 5 }}>
          <Stack gap="sm">
            <Card withBorder>
              <Stack gap="xs">
                <Group gap="xs" align="flex-end">
                  <NameInput value={f.name} onSave={(name) => patch.mutate({ name })} />
                  <Button variant="subtle" color="red" leftSection={<IconTrash size={14} />} onClick={confirmDelete}>Удалить</Button>
                </Group>
                <Select label="Язык" placeholder="не указан" clearable data={LANGS} value={f.lang}
                  onChange={(lang) => patch.mutate({ lang })} />
                <NoteInput value={f.note} onSave={(note) => patch.mutate({ note })} />
                <Group gap="xs">
                  <IconFileText size={16} />
                  <Text size="sm">{f.filename} · {formatSize(f.size)}</Text>
                  <Text size="sm" c="dimmed">
                    {f.origin === 'upload' ? 'загружен в библиотеку' : 'загружен при отклике'} {formatDate(f.created_at)}
                  </Text>
                </Group>
                <Group gap="xs">
                  <Button size="xs" component="a" href={`/api/cv/files/${id}/download`} leftSection={<IconDownload size={14} />}>Скачать</Button>
                  {pdf && (
                    <Button size="xs" variant="subtle" component="a" target="_blank" href={`/api/cv/files/${id}/download?download=false`}
                      leftSection={<IconExternalLink size={14} />}>Открыть</Button>
                  )}
                </Group>
              </Stack>
            </Card>
            <Card withBorder>
              <Text fw={500} mb="xs">Отклики</Text>
              <ApplicationsList applications={f.applications} />
            </Card>
          </Stack>
        </div>
        <div className="vacancy-split-side" style={{ flex: 6, display: 'flex', flexDirection: 'column', gap: 8 }}>
          {pdf ? (
            <CvPreview url={`/api/cv/files/${id}/download?download=false`} version={String(id)} />
          ) : (
            <Text c="dimmed" ta="center" py="xl">Предпросмотр — только для PDF; файл можно скачать.</Text>
          )}
        </div>
      </SplitView>
    </>
  )
}

export function NoteInput({ value, onSave }: { value: string; onSave: (note: string) => void }) {
  const [note, setNote] = useState(value)
  const [saved, setSaved] = useState(value)
  if (saved !== value) {
    setSaved(value)
    setNote(value)
  }
  return (
    <Textarea label="Заметка" autosize minRows={1} value={note} onChange={(e) => setNote(e.currentTarget.value)}
      onBlur={() => note !== value && onSave(note)} />
  )
}
