import { Anchor, Button, Card, Group, Modal, Stack, Text, TextInput, Title } from '@mantine/core'
import { modals } from '@mantine/modals'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { api } from '../api/client'
import { useInvalidateVacancies } from '../api/hooks'
import { useDiscardGuard } from '../lib/unsaved'
import type { SourceOut } from '../api/types'

type SourceRef = Pick<SourceOut, 'id' | 'name' | 'platform'>

export function ManualSourceEditor({ source }: { source?: SourceOut }) {
  const [name, setName] = useState(source?.name ?? '')
  const [opened, setOpened] = useState(false)
  const close = useDiscardGuard(opened && name !== '', () => setOpened(false))
  const navigate = useNavigate()
  const qc = useQueryClient()
  const invalidate = useInvalidateVacancies()
  const mutation = useMutation({
    mutationFn: (action: 'save' | 'delete') => {
      const path = '/sources/manual'
      if (action === 'delete' && source) return api<SourceRef | undefined>(path + '/' + source.id, { method: 'DELETE' })
      return api<SourceRef>(source ? path + '/' + source.id : path, {
        method: source ? 'PATCH' : 'POST', json: { name },
      })
    },
    onSuccess: async (saved) => {
      await Promise.all([invalidate(), qc.invalidateQueries({ queryKey: ['platforms'] })])
      setOpened(false)
      navigate(saved ? '/sources/' + saved.id : '/sources')
    },
  })

  const form = (
    <form onSubmit={(e) => { e.preventDefault(); mutation.mutate('save') }}>
      <Stack>
        <TextInput label="Название" placeholder="LinkedIn" required value={name}
          onChange={e => setName(e.currentTarget.value)} error={mutation.error?.message} />
        <Group>
          <Button type="submit" loading={mutation.isPending} disabled={!name.trim() || name.trim() === source?.name}>
            {source ? 'Сохранить' : 'Создать'}
          </Button>
          {source && <Button color="red" variant="subtle" disabled={mutation.isPending}
            onClick={() => modals.openConfirmModal({
              title: 'Удалить источник «' + source.name + '»?',
              children: <Text>Площадка также исчезнет из списка для внешних резюме.</Text>,
              labels: { confirm: 'Удалить', cancel: 'Отмена' }, confirmProps: { color: 'red' },
              onConfirm: () => mutation.mutate('delete'),
            })}>Удалить</Button>}
        </Group>
      </Stack>
    </form>
  )
  if (!source) return <>
    <Button variant="light" onClick={() => { mutation.reset(); setName(''); setOpened(true) }}>
      Источник без коннектора
    </Button>
    <Modal opened={opened} onClose={close} title="Источник без коннектора">
      <Stack>
        <Text size="sm">Название появится и в списке площадок для внешних резюме.</Text>
        {form}
      </Stack>
    </Modal>
  </>
  return <Card withBorder>
    <Stack>
      <Title order={4}>{source.name}</Title>
      <Anchor component={Link} to={'/feed/' + source.id}>Открыть ленту · {source.total}</Anchor>
      {form}
    </Stack>
  </Card>
}
