import { ActionIcon, Alert, Anchor, Autocomplete, Badge, Button, Card, Group, NumberInput, Select, Stack, Text, Tooltip } from '@mantine/core'
import { getHotkeyHandler } from '@mantine/hooks'
import { modals } from '@mantine/modals'
import { IconCameraPlus, IconCode, IconCopy, IconDeviceFloppy, IconDownload, IconExternalLink, IconFileTypography, IconPlayerPlay, IconPlus, IconTrash, IconX } from '@tabler/icons-react'
import { useEffect, useState } from 'react'
import { Link, useBlocker, useNavigate, useParams } from 'react-router'

import { ApiError } from '../api/client'
import { useCreateCvDocument, useCvDocument, useCvMatches, useDeleteCvDocument, usePatchCvDocument, useSaveCvDocument, useSkills } from '../api/hooks'
import type { CvDocumentOut } from '../api/types'
import { CodeEditor } from '../components/cv/CodeEditor'
import { CvPreview } from '../components/cv/Preview'
import { TakeSnapshotModal } from '../components/cv/TakeSnapshotModal'
import { MatchBadge } from '../components/MatchBadge'
import { PageHeader } from '../components/PageHeader'
import { SplitView } from '../components/SplitView'
import { LANGS, LEVELS } from '../lib/cv'
import { matchHint } from '../lib/match'
import { formatDate, plural } from '../lib/format'
import { skillKey } from '../lib/skills'
import { ApplicationsList, NameInput, NoteInput } from './CvSnapshotPage'
import { useSkillFilter } from '../lib/synonyms'
import { QueryStatus } from '../components/QueryStatus'

/** The line LuaLaTeX stopped at, from «…, строка N» (spec 020 §4.1). */
const errorLine = (error: string | null) => Number(error?.match(/строка (\d+)/)?.[1]) || null

/** A TeX document: a hand-edited LaTeX resume, not tied to the profile (spec 020 §4). */
export function CvDocumentPage() {
  const id = Number(useParams().id)
  const document = useCvDocument(id)
  if (document.data === undefined) return <QueryStatus query={document} />
  if (!document.data || document.data.body === null) return <Alert color="red">TeX-документ не найден</Alert>
  return <DocumentEditor key={id} document={document.data} />
}

function DocumentEditor({ document: d }: { document: CvDocumentOut }) {
  const save = useSaveCvDocument(d.id)
  const patch = usePatchCvDocument(d.id)
  const copy = useCreateCvDocument()
  const remove = useDeleteCvDocument()
  const navigate = useNavigate()
  const saved = d.body ?? ''
  const [body, setBody] = useState(saved)
  const [checked, setChecked] = useState(saved)
  const [error, setError] = useState<string | null>(null)
  const dirty = body !== saved
  const [taking, setTaking] = useState(false)

  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    modals.openConfirmModal({
      title: 'Уйти без сохранения?',
      children: <Text size="sm">Несохранённые правки документа пропадут.</Text>,
      labels: { confirm: 'Уйти', cancel: 'Остаться' },
      confirmProps: { color: 'red' },
      onConfirm: () => blocker.proceed(),
      onCancel: () => blocker.reset(),
    })
  }, [blocker])
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const doSave = () => {
    if (!dirty) return
    setError(null)
    setChecked(body)
    save.mutate({ body, version: d.version }, {
      onError: (exc) => setError(exc instanceof ApiError ? exc.message : String(exc)),
    })
  }
  const doCopy = () =>
    copy.mutate({ origin: 'document', source_id: d.id }, { onSuccess: (made) => navigate(`/cv/documents/${made.id}`) })
  const confirmDelete = () =>
    modals.openConfirmModal({
      title: `Удалить TeX-документ «${d.name}»?`,
      children: (
        <Text size="sm">
          {d.snapshots.length
            ? `Его ${plural(d.snapshots.length, 'снимок', 'снимка', 'снимков')} и отклики останутся.`
            : 'Откликов с ним нет.'}
        </Text>
      ),
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(d.id, { onSuccess: () => navigate('/cv') }),
    })

  return (
    <>
      <PageHeader>{`TeX-документ: ${d.name}`}</PageHeader>
      <SplitView className="vacancy-split">
        <div className="vacancy-split-main" style={{ flex: 5, minWidth: 0 }}>
          <Stack gap="sm">
            <Card withBorder>
              <Stack gap="xs">
                <Group gap="xs" align="flex-end">
                  <NameInput value={d.name} onSave={(name) => patch.mutate({ name })} />
                  <Button variant="default" leftSection={<IconCopy size={14} />} loading={copy.isPending} onClick={doCopy}>Копировать</Button>
                  <Tooltip label={dirty ? 'Сначала сохраните документ' : 'Без отклика — например, версия, размещённая на площадке'}>
                    <Button variant="default" leftSection={<IconCameraPlus size={14} />} disabled={dirty} onClick={() => setTaking(true)}>Сделать снимок</Button>
                  </Tooltip>
                  <TakeSnapshotModal source={taking ? { kind: 'document', id: d.id, name: d.name } : null} onClose={() => setTaking(false)} />
                  <Tooltip label="Удалить документ">
                    <ActionIcon size="lg" variant="subtle" color="red" onClick={confirmDelete}><IconTrash size={16} /></ActionIcon>
                  </Tooltip>
                </Group>
                <Group grow>
                  <Select label="Язык" placeholder="не указан" clearable data={LANGS} value={d.lang} onChange={(lang) => patch.mutate({ lang })} />
                  <Select label="Уровень" placeholder="не указан" clearable data={LEVELS} value={d.level} onChange={(level) => patch.mutate({ level })} />
                </Group>
                <NoteInput value={d.note ?? ''} onSave={(note) => patch.mutate({ note })} />
                <Group gap="xs">
                  <IconFileTypography size={16} color="var(--mantine-color-teal-6)" />
                  <Text size="sm" c="dimmed">Основа:</Text>
                  {d.source_variant ? (
                    <Anchor component={Link} to={`/cv/${d.source_variant.id}`} size="sm">вариант «{d.source_variant.name}»</Anchor>
                  ) : d.source_snapshot ? (
                    <Anchor component={Link} to={`/cv/snapshots/${d.source_snapshot.id}`} size="sm">снимок «{d.source_snapshot.name}»</Anchor>
                  ) : (
                    <Text size="sm" c="dimmed">нет</Text>
                  )}
                  <Text size="sm" c="dimmed">· создан {formatDate(d.created_at)} · правка профиля его не меняет</Text>
                </Group>
                <Group gap="xs">
                  <Text size="sm" c="dimmed">Вакансия:</Text>
                  {d.vacancy ? (
                    <>
                      <Anchor component={Link} to={`/vacancies/${d.vacancy.id}`} size="sm">
                        {d.vacancy.company ? `${d.vacancy.company} — ` : ''}{d.vacancy.title}
                      </Anchor>
                      <Tooltip label="Отвязать от вакансии">
                        <ActionIcon size="sm" variant="subtle" color="gray" onClick={() => patch.mutate({ vacancy_id: null })}><IconX size={14} /></ActionIcon>
                      </Tooltip>
                    </>
                  ) : (
                    <Text size="sm" c="dimmed">не привязан</Text>
                  )}
                </Group>
                <Group gap="xs">
                  <Button size="xs" component="a" href={`/api/cv/documents/${d.id}/pdf`} leftSection={<IconDownload size={14} />} disabled={dirty}>PDF</Button>
                  <Button size="xs" variant="subtle" component="a" target="_blank" href={`/api/cv/documents/${d.id}/pdf?download=false`}
                    leftSection={<IconExternalLink size={14} />} disabled={dirty}>Открыть PDF</Button>
                  <Button size="xs" variant="subtle" component="a" href={`/api/cv/documents/${d.id}/source`} leftSection={<IconCode size={14} />} disabled={dirty}>.tex</Button>
                  <BuildStatus document={d} />
                </Group>
              </Stack>
            </Card>

            <Card withBorder>
              <Stack gap="xs">
                <Group gap="xs">
                  <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={save.isPending} onClick={doSave}>Сохранить</Button>
                  <Button variant="light" leftSection={<IconPlayerPlay size={16} />} disabled={body === checked} onClick={() => setChecked(body)}>Проверить</Button>
                  <Text size="xs" c="dimmed">Ctrl+S — сохранить, Ctrl+Enter — проверить без сохранения</Text>
                </Group>
                {error && <Alert py="xs" color="red" title="Документ не сохранён">{error}</Alert>}
                <CodeEditor value={body} readOnly={false} onChange={setBody} marked={dirty ? null : errorLine(d.build_error)}
                  onKeyDown={getHotkeyHandler([['mod+S', doSave], ['mod+Enter', () => setChecked(body)]])} />
                <Text size="xs" c="dimmed">
                  Готовый LaTeX, без шаблона: собирается LuaLaTeX, шрифты — Tinos и стандартные TeX Live; свои файлы не подключаются.
                </Text>
              </Stack>
            </Card>

            <SkillsCard document={d} />
            {d.vacancy && <VacancySkillsCard document={d} vacancyId={d.vacancy.id} />}

            <Card withBorder>
              <Text fw={500} mb="xs">Отклики</Text>
              <ApplicationsList applications={d.applications} />
              {d.snapshots.length > 0 && (
                <Group gap={6} mt="xs">
                  <Text size="sm" c="dimmed">Снимки:</Text>
                  {d.snapshots.map((s) => (
                    <Anchor key={s.id} component={Link} to={`/cv/snapshots/${s.id}`} size="sm">{s.name} #{s.id}</Anchor>
                  ))}
                </Group>
              )}
            </Card>
          </Stack>
        </div>
        <CvPreview url="/api/cv/documents/preview" body={{ body: checked }} version="" />
      </SplitView>
    </>
  )
}

function BuildStatus({ document: d }: { document: CvDocumentOut }) {
  if (d.build_ok === null) return null
  return d.build_ok ? (
    <Text size="xs" c="dimmed" ml="auto">собирается · {d.build_pages ?? '?'} {plural(d.build_pages ?? 0, 'страница', 'страницы', 'страниц')}</Text>
  ) : (
    <Tooltip label={d.build_error} multiline maw={400}>
      <Badge color="red" ml="auto">не собирается</Badge>
    </Tooltip>
  )
}

/** «My skills» of the document for the match (spec 020 §5.1): skill → years, edited by hand. */
function SkillsCard({ document: d }: { document: CvDocumentOut }) {
  const skillFilter = useSkillFilter()
  const patch = usePatchCvDocument(d.id)
  const registry = useSkills().data
  const [adding, setAdding] = useState('')
  const skills = Object.entries(d.skills).sort(([a], [b]) => a.localeCompare(b))
  const set = (next: Record<string, number | null>) => patch.mutate({ skills: next })
  const add = (name: string) => {
    const clean = name.trim()
    if (!clean || skills.some(([s]) => skillKey(s) === skillKey(clean))) return
    set({ ...d.skills, [clean]: null })
    setAdding('')
  }
  const names = (registry?.skills ?? []).filter((s) => !s.not_skill && !skills.some(([n]) => skillKey(n) === skillKey(s.name))).map((s) => s.name)
  return (
    <Card withBorder>
      <Text fw={500}>Навыки</Text>
      <Text size="xs" c="dimmed" mb="xs">
        Для мэтча с вакансиями: текст LaTeX не разбирается — убрали навык из текста, уберите и здесь. Пусто — без лет: навык засчитан, а если вакансия требует лет — наполовину.
      </Text>
      <Stack gap={4}>
        {skills.map(([name, years]) => (
          <Group key={name} gap="xs" wrap="nowrap">
            <Text size="sm" style={{ flex: 1 }}>{name}</Text>
            <NumberInput size="xs" w={90} min={0} step={0.5} decimalScale={1} value={years ?? ''} suffix=" г." placeholder="без лет"
              onBlur={(e) => {
                const raw = e.currentTarget.value.replace(/[^\d,.]/g, '').replace(',', '.')
                const value = raw ? Number.parseFloat(raw) : null
                if ((value === null || (!Number.isNaN(value) && value >= 0)) && value !== years) set({ ...d.skills, [name]: value })
              }} />
            <ActionIcon variant="subtle" color="gray" onClick={() => set(Object.fromEntries(skills.filter(([n]) => n !== name)))}>
              <IconX size={14} />
            </ActionIcon>
          </Group>
        ))}
        {!skills.length && <Text size="sm" c="dimmed">Навыков нет — мэтча не будет.</Text>}
        <Group gap="xs" mt={4}>
          <Autocomplete size="xs" placeholder="Добавить навык" data={names} filter={skillFilter} value={adding} onChange={setAdding} limit={20}
            onOptionSubmit={add} onKeyDown={(e) => e.key === 'Enter' && add(adding)} style={{ flex: 1 }} />
          <ActionIcon variant="light" onClick={() => add(adding)} disabled={!adding.trim()}><IconPlus size={14} /></ActionIcon>
        </Group>
      </Stack>
    </Card>
  )
}

/** The match with the bound vacancy (spec 020 §4.1, as 011 §6.6 for a variant). */
function VacancySkillsCard({ document: d, vacancyId }: { document: CvDocumentOut; vacancyId: number }) {
  const matches = useCvMatches(vacancyId)
  const patch = usePatchCvDocument(d.id)
  const match = matches.data?.documents.find((m) => m.document_id === d.id)?.match ?? null
  return (
    <Card withBorder>
      <Group gap="xs" mb="xs">
        <Text fw={500}>Навыки вакансии</Text>
        <MatchBadge match={match} tooltip={false} />
      </Group>
      {matches.data === undefined ? (
        <QueryStatus query={matches} size="xs" py="xs" />
      ) : !match ? (
        <Text size="sm" c="dimmed">{Object.keys(d.skills).length ? 'У вакансии нет навыков.' : 'Добавьте навыки документа — появится оценка.'}</Text>
      ) : (
        <Stack gap={4}>
          <Text size="sm" style={{ whiteSpace: 'pre-line' }}>{matchHint(match)}</Text>
          {match.missing.length > 0 && (
            <Group gap={4}>
              {match.missing.map((name) => (
                <Button key={name} size="compact-xs" variant="light" leftSection={<IconPlus size={12} />}
                  onClick={() => patch.mutate({ skills: { ...d.skills, [name]: null } })}>{name}</Button>
              ))}
            </Group>
          )}
        </Stack>
      )}
    </Card>
  )
}
