import { Button, Group, Modal, Stack, Text, Textarea, TextInput } from '@mantine/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useCreateVacancy } from '../api/hooks'
import { SubmitButton } from './SubmitButton'

const EMPTY = { title: '', url: '', company: '', description: '' }

/** A vacancy created by hand goes to the "manual" source (spec §5.5). */
export function CreateVacancyModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const [form, setForm] = useState(EMPTY)
  const create = useCreateVacancy()
  const navigate = useNavigate()
  const set = (key: keyof typeof EMPTY) => (e: { currentTarget: { value: string } }) =>
    setForm({ ...form, [key]: e.currentTarget.value })
  const submit = () =>
    create.mutate(
      {
        title: form.title.trim(),
        url: form.url.trim() || null,
        description_text: form.description.trim() || null,
        metadata: form.company.trim() ? { company: form.company.trim() } : {},
      },
      {
        onSuccess: (v) => {
          setForm(EMPTY)
          onClose()
          navigate(`/vacancies/${v.id}`)
        },
      },
    )
  return (
    <Modal opened={opened} onClose={onClose} title="Новая вакансия" size="lg">
      <Stack gap="sm">
        <TextInput label="Заголовок" required value={form.title} onChange={set('title')} data-autofocus />
        <TextInput label="Ссылка" placeholder="https://…" value={form.url} onChange={set('url')} />
        <TextInput label="Компания" value={form.company} onChange={set('company')} />
        <Textarea label="Описание" autosize minRows={6} maxRows={20} value={form.description} onChange={set('description')} />
        <Text size="xs" c="dimmed">
          Контакты, зарплата, формат и другие поля извлекутся из описания автоматически; остальное можно заполнить в
          карточке после создания.
        </Text>
        <Group justify="flex-end">
          <Button variant="subtle" onClick={onClose}>Отмена</Button>
          <SubmitButton disabled={!form.title.trim()} loading={create.isPending} onClick={submit}>Создать</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}
