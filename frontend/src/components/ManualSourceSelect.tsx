import { Button, Group, Modal, Select, Stack, Text } from '@mantine/core'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api/client'
import { useInvalidateVacancies, useSources } from '../api/hooks'
import type { SourceOut, VacancyItem } from '../api/types'
import { PLATFORM_LABELS } from '../lib/format'

export function ManualSourceSelect({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const sources = useSources(true)
  const groups = new Map<string, SourceOut[]>()
  for (const s of sources.data ?? []) {
    if (s.has_connector && !s.in_config && s.id !== value) continue
    const group = s.has_connector ? PLATFORM_LABELS[s.platform] ?? s.platform : 'Вручную'
    groups.set(group, [...(groups.get(group) ?? []), s])
  }
  return <Select label="Источник" placeholder="Выберите источник" required searchable allowDeselect={false}
    data={Array.from(groups, ([group, items]) => ({
      group, items: items.map(s => ({ value: s.id, label: s.name, disabled: s.has_connector && !s.in_config })),
    }))}
    error={sources.error?.message} value={value || null} onChange={id => id && onChange(id)} />
}

export function MoveVacancy({ vacancy }: { vacancy: Pick<VacancyItem, 'id' | 'source_id'> }) {
  const [opened, setOpened] = useState(false)
  const [source, setSource] = useState(vacancy.source_id)
  const invalidate = useInvalidateVacancies()
  const move = useMutation({
    mutationFn: () => api(`/vacancies/${vacancy.id}/source`, { method: 'PATCH', json: { source_id: source } }),
    onSuccess: async () => { await invalidate(); setOpened(false) },
  })
  return <>
    <Button size="xs" variant="default" onClick={() => {
      setSource(vacancy.source_id)
      move.reset()
      setOpened(true)
    }}>Изменить источник</Button>
    <Modal opened={opened} onClose={() => setOpened(false)} title="Изменить источник">
      <Stack>
        <ManualSourceSelect value={source} onChange={setSource} />
        {move.error && <Text c="red">{move.error.message}</Text>}
        <Group justify="end">
          <Button variant="subtle" onClick={() => setOpened(false)}>Отмена</Button>
          <Button disabled={source === vacancy.source_id} loading={move.isPending} onClick={() => move.mutate()}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  </>
}
