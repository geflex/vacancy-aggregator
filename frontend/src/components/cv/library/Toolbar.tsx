import {
  Button,
  Checkbox,
  FileButton,
  FileInput,
  Group,
  Menu,
  Modal,
  Popover,
  Select,
  Stack,
  Text,
  TextInput,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import {
  IconChevronDown,
  IconDownload,
  IconFileText,
  IconFileTypography,
  IconPlus,
  IconUpload,
} from '@tabler/icons-react'
import { type ChangeEvent, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { api } from '../../../api/client'
import {
  useCreateCvDocument,
  useImportCv,
  useImportCvArchive,
  useUploadCvDocument,
  useUploadCvFile,
} from '../../../api/hooks'
import { LANGS, LEVELS } from '../../../lib/cv'
import { useDirectionNames } from '../../../lib/cvDirections'

/** «TeX-документ»: an empty one or an uploaded `.tex` (spec 020 §3.2). */
export function NewDocumentMenu() {
  const create = useCreateCvDocument()
  const upload = useUploadCvDocument()
  const navigate = useNavigate()
  const open = (made: { id: number }) => navigate(`/cv/documents/${made.id}`)
  // Outside the menu: a FileButton inside a Menu.Item unmounts with the closing menu and loses
  // the chosen file.
  const input = useRef<HTMLInputElement>(null)
  const pick = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.currentTarget.files?.[0]
    e.currentTarget.value = '' // the same file again → a new change
    if (file) upload.mutate(file, { onSuccess: open })
  }
  return (
    <>
    <input ref={input} type="file" accept=".tex" hidden onChange={pick} />
    <Menu position="bottom-start" withinPortal>
      <Menu.Target>
        <Button variant="light" color="violet" leftSection={<IconFileTypography size={16} />} rightSection={<IconChevronDown size={14} />}
          loading={create.isPending || upload.isPending}>TeX-документ</Button>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Item leftSection={<IconPlus size={14} />} onClick={() => create.mutate({ origin: 'empty' }, { onSuccess: open })}>Пустой</Menu.Item>
        <Menu.Item leftSection={<IconUpload size={14} />} onClick={() => input.current?.click()}>Загрузить .tex</Menu.Item>
        <Menu.Label>Из варианта или снимка — «Править как TeX» в его меню</Menu.Label>
      </Menu.Dropdown>
    </Menu>
    </>
  )
}

// --- upload, export, import ----------------------------------------------------------------------

export function UploadFileModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const upload = useUploadCvFile()
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [lang, setLang] = useState<string | null>(null)
  const [level, setLevel] = useState<string | null>(null)
  const [direction, setDirection] = useState<string | null>(null)
  const directionNames = useDirectionNames()
  const close = () => {
    setFile(null)
    setName('')
    setLang(null)
    setLevel(null)
    setDirection(null)
    onClose()
  }
  const submit = () => {
    if (!file) return
    const body = new FormData()
    body.append('file', file)
    if (name.trim()) body.append('name', name.trim())
    if (lang) body.append('lang', lang)
    if (level) body.append('level', level)
    if (direction) body.append('direction', direction)
    upload.mutate(body, { onSuccess: close })
  }
  return (
    <Modal opened={opened} onClose={close} title="Загрузить файл резюме">
      <Stack gap="sm">
        <FileInput label="Файл" required placeholder="PDF, DOC, DOCX, ODT, RTF, TXT, MD — до 10 МБ" clearable
          accept=".pdf,.doc,.docx,.odt,.rtf,.txt,.md" leftSection={<IconFileText size={16} />} value={file} onChange={setFile} />
        <TextInput label="Название" placeholder={file ? file.name.replace(/\.[^.]+$/, '') : 'по имени файла'} value={name}
          onChange={(e) => setName(e.currentTarget.value)} />
        <Group grow>
          <Select label="Язык" placeholder="не указан" clearable data={LANGS} value={lang} onChange={setLang} />
          <Select label="Уровень" placeholder="не указан" clearable data={LEVELS} value={level} onChange={setLevel} />
          {directionNames.length > 0 && (
            <Select label="Направление" placeholder="не указано" clearable data={directionNames} value={direction} onChange={setDirection} />
          )}
        </Group>
        {upload.error && <Text size="sm" c="red">{upload.error.message}</Text>}
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <Button loading={upload.isPending} disabled={!file} onClick={submit}>Загрузить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}

/** JSON as before, or with the checkbox a zip with snapshots and files (spec 016 §10). */
export function ExportButton() {
  const [withFiles, setWithFiles] = useState(false)
  const exportJson = async () => {
    const data = await api<unknown>('/cv/export')
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `cv-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(url)
  }
  const run = () => {
    if (!withFiles) return void exportJson()
    const a = document.createElement('a')
    a.href = '/api/cv/export?files=true'
    a.click()
  }
  return (
    <Popover position="bottom-end" withArrow shadow="md">
      <Popover.Target>
        <Button variant="subtle" leftSection={<IconDownload size={16} />}>Экспорт</Button>
      </Popover.Target>
      <Popover.Dropdown>
        <Stack gap="xs">
          <Checkbox label="со снимками и файлами (zip)" checked={withFiles} onChange={(e) => setWithFiles(e.currentTarget.checked)} />
          <Text size="xs" c="dimmed" maw={260}>
            {withFiles ? 'Профиль, варианты, шаблоны, снимки и файлы библиотеки вместе с самими файлами.' : 'Профиль, варианты и шаблоны (JSON).'}
          </Text>
          <Button size="xs" onClick={run} leftSection={<IconDownload size={14} />}>Скачать</Button>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  )
}

export function ImportButton() {
  const importCv = useImportCv()
  const importArchive = useImportCvArchive()
  const importFile = (file: File | null) => {
    if (!file) return
    const zip = file.name.toLowerCase().endsWith('.zip')
    modals.openConfirmModal({
      title: 'Импортировать резюме?',
      children: (
        <Text size="sm">
          Профиль, все варианты и свои шаблоны будут заменены содержимым файла «{file.name}».
          {zip ? ' Снимки и файлы из архива добавятся к библиотеке (уже имеющиеся — пропускаются).' : ''} Снимки в откликах останутся.
        </Text>
      ),
      labels: { confirm: 'Заменить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: async () => (zip ? importArchive.mutate(file) : importCv.mutate(JSON.parse(await file.text()))),
    })
  }
  return (
    <FileButton onChange={importFile} accept="application/json,application/zip,.zip">
      {(props) => <Button variant="subtle" leftSection={<IconUpload size={16} />} loading={importArchive.isPending} {...props}>Импорт</Button>}
    </FileButton>
  )
}
