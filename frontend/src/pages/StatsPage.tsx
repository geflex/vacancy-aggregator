import { Anchor, Box, Group, Loader, Paper, Progress, SegmentedControl, Stack, Table, Text } from '@mantine/core'
import { IconCheck } from '@tabler/icons-react'
import dayjs from 'dayjs'
import { useState } from 'react'
import { Link } from 'react-router'

import { useDailyStats, useToday } from '../api/hooks'
import type { DayStats } from '../api/types'
import { HelpLabel } from '../components/HelpLabel'
import { PageHeader } from '../components/PageHeader'
import { goalColor } from '../lib/deadline'

const PERIODS = ['7', '30', '90', '365']

/** The number and a bar against the goal; the bar fills the column, so it is the same length in every row (spec 014 §5). */
function Applications({ row }: { row: DayStats }) {
  const done = row.goal !== null && row.applications >= row.goal
  return (
    <Group gap="xs" wrap="nowrap">
      <Text size="sm" w={28} ta="right" fw={done ? 600 : undefined} c={done ? 'green' : undefined} style={{ flexShrink: 0 }}>
        {row.applications}
      </Text>
      <Box flex={1} miw={0}>
        {row.goal !== null && (
          <Progress size="sm" color={goalColor(row.applications, row.goal)} value={Math.min(100, (row.applications / row.goal) * 100)} />
        )}
      </Box>
      <Box w={14} style={{ flexShrink: 0, display: 'flex' }}>
        {done && <IconCheck size={14} color="var(--mantine-color-green-6)" />}
      </Box>
    </Group>
  )
}

/** Stats by day (spec 014 §5): applications against the goal, new, hidden and expired positions. */
export function StatsPage() {
  const [days, setDays] = useState('30')
  const today = useToday()
  const end = today.data?.day
  const start = end ? dayjs(end).subtract(Number(days) - 1, 'day').format('YYYY-MM-DD') : undefined
  const stats = useDailyStats(start, end)
  const rows = stats.data ?? []
  const total = (key: 'new' | 'applications' | 'hidden' | 'expired') => rows.reduce((sum, r) => sum + r[key], 0)
  const goalDays = rows.filter((r) => r.goal !== null && r.applications >= r.goal).length
  const withGoal = rows.filter((r) => r.goal !== null).length

  return (
    <Stack maw={1040}>
      <PageHeader>Статистика</PageHeader>
      <SegmentedControl w="fit-content" value={days} onChange={setDays}
        data={PERIODS.map((p) => ({ value: p, label: `${p} дней` }))} />
      {stats.isPending ? <Loader /> : (
        <Paper withBorder p={0} style={{ overflow: 'hidden' }}>
          <Table verticalSpacing={6} horizontalSpacing="md" highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>День</Table.Th>
                <Table.Th w={240}>Откликов</Table.Th>
                <Table.Th ta="right"><HelpLabel label="Цель" help="Цель, действовавшая в этот день; смена в настройках прошлые дни не меняет." /></Table.Th>
                <Table.Th ta="right">
                  <HelpLabel label="Собрано" help="Позиций, впервые собранных в этот день. Скрытые считаются, удалённые — нет: удалённая вакансия пропадает из статистики." />
                </Table.Th>
                <Table.Th ta="right"><HelpLabel label="Скрыто" help="Позиций, скрытых в этот день (и всё ещё скрытых)." /></Table.Th>
                <Table.Th ta="right">
                  <HelpLabel label="Итого новых" help="Собрано минус скрыто за этот день. Скрывают часто вакансии прошлых дней, поэтому значение бывает отрицательным." />
                </Table.Th>
                <Table.Th ta="right">
                  <HelpLabel label="Истекло без отклика" help="Позиций, у которых это был последний день, без отклика к его концу. Смена срока в настройках прошлые дни не меняет. Увеличили — ещё не истёкшие позиции истекут позже. Уменьшили — уже просроченные по новому сроку попадут в день изменения, в этот день будет всплеск." />
                </Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((r) => {
                const isToday = r.day === end
                return (
                  <Table.Tr key={r.day}>
                    <Table.Td>
                      <Text size="sm" fw={isToday ? 600 : undefined} tt="none">
                        {dayjs(r.day).format('dd, D MMM')}{isToday && ' (сегодня)'}
                      </Text>
                    </Table.Td>
                    <Table.Td><Applications row={r} /></Table.Td>
                    <Table.Td ta="right" c="dimmed">{r.goal ?? '—'}</Table.Td>
                    <Table.Td ta="right">{r.new}</Table.Td>
                    <Table.Td ta="right" c={r.hidden ? undefined : 'dimmed'}>{r.hidden}</Table.Td>
                    <Table.Td ta="right" fw={600}>{r.new - r.hidden}</Table.Td>
                    <Table.Td ta="right">
                      {r.expired ? (
                        <Anchor component={Link} to={`/?expired_on=${r.day}&published_from=all`} size="sm">
                          {r.expired}{isToday && ' (истекает сегодня)'}
                        </Anchor>
                      ) : <Text size="sm" c="dimmed" span>0</Text>}
                    </Table.Td>
                  </Table.Tr>
                )
              })}
            </Table.Tbody>
            <Table.Tfoot>
              <Table.Tr>
                <Table.Th>Итого</Table.Th>
                <Table.Th>
                  {total('applications')}
                  {withGoal > 0 && <Text span size="sm" c="dimmed" fw={400}> · цель выполнена {goalDays} из {withGoal} дн.</Text>}
                </Table.Th>
                <Table.Th />
                <Table.Th ta="right">{total('new')}</Table.Th>
                <Table.Th ta="right">{total('hidden')}</Table.Th>
                <Table.Th ta="right">{total('new') - total('hidden')}</Table.Th>
                <Table.Th ta="right">{total('expired')}</Table.Th>
              </Table.Tr>
            </Table.Tfoot>
          </Table>
        </Paper>
      )}
    </Stack>
  )
}
