import { Anchor, Box, Group, Paper, Progress, SegmentedControl, Stack, Table, Text } from '@mantine/core'
import { IconCheck, IconX } from '@tabler/icons-react'
import dayjs from 'dayjs'
import { useState } from 'react'
import { Link } from 'react-router'

import { useDailyStats, useToday } from '../api/hooks'
import { HelpLabel } from '../components/HelpLabel'
import { PageHeader } from '../components/PageHeader'
import { goalColor, goalColorVar } from '../lib/deadline'
import { groupStats, type StatsGrouping, type StatsRow } from '../lib/statsGroups'
import { QueryStatus } from '../components/QueryStatus'

const PERIODS = ['7', '30', '90', '365']
const GROUPINGS: { value: StatsGrouping; label: string }[] = [
  { value: 'day', label: 'По дням' },
  { value: 'week', label: 'По неделям' },
  { value: 'month', label: 'По месяцам' },
]

const GROUPING_TITLES: Record<StatsGrouping, string> = { day: 'День', week: 'Неделя', month: 'Месяц' }

/** Two cells: the number, as wide as the longest one, and the bar, so bars line up in every row (spec 014 §5). */
function Applications({ row }: { row: StatsRow }) {
  const done = row.goal !== null && row.applications >= row.goal
  const color = row.goal !== null ? goalColorVar(row.applications, row.goal) : undefined
  // The bar and the cross show a shortfall; the number stays neutral then (spec 014 §4).
  const numberColor = row.goal !== null && goalColor(row.applications, row.goal) === 'red' ? undefined : color
  return (
    <>
      <Table.Td pl={0} py={0} pr="xs" w={1} style={{ whiteSpace: 'nowrap' }}>
        <Text span size="sm" fw={done ? 600 : undefined} c={numberColor}>{row.applications}</Text>
      </Table.Td>
      <Table.Td p={0} w={210}>
        <Group gap="xs" wrap="nowrap">
          <Box flex={1} miw={0}>
            {row.goal !== null && (
              <Progress size="sm" color={goalColor(row.applications, row.goal)} value={Math.min(100, (row.applications / row.goal) * 100)} />
            )}
          </Box>
          <Box w={14} style={{ flexShrink: 0, display: 'flex' }}>
            {row.goal !== null && (done
              ? <IconCheck size={14} color={color} aria-label="Цель выполнена" />
              : <IconX size={14} color="var(--mantine-color-red-filled)" aria-label="Цель не выполнена" />)}
          </Box>
        </Group>
      </Table.Td>
    </>
  )
}

/** Stats by day, week or month (spec 014 §5): applications against the goal, new, hidden and expired positions. */
export function StatsPage() {
  const [days, setDays] = useState('30')
  const today = useToday()
  const end = today.data?.day
  const start = end ? dayjs(end).subtract(Number(days) - 1, 'day').format('YYYY-MM-DD') : undefined
  const [grouping, setGrouping] = useState<StatsGrouping>('day')
  // A grouped first row is a whole week or month.
  const from = start && grouping !== 'day' ? dayjs(start).startOf(grouping).format('YYYY-MM-DD') : start
  const stats = useDailyStats(from, end)
  const dayRows = stats.data ?? []
  const rows = groupStats(dayRows, grouping, end)
  const total = (key: 'new' | 'applications' | 'hidden' | 'expired' | 'edited') => rows.reduce((sum, r) => sum + r[key], 0)
  const goalDays = dayRows.filter((r) => r.goal !== null && r.applications >= r.goal).length
  const withGoal = dayRows.filter((r) => r.goal !== null).length

  return (
    <Stack maw={1040}>
      <PageHeader>Статистика</PageHeader>
      <Group gap="sm">
        <SegmentedControl w="fit-content" value={days} onChange={setDays}
          data={PERIODS.map((p) => ({ value: p, label: `${p} дней` }))} />
        <SegmentedControl w="fit-content" value={grouping} onChange={(v) => setGrouping(v as StatsGrouping)} data={GROUPINGS} />
      </Group>
      {stats.data === undefined ? <QueryStatus query={stats} /> : (
        <Paper withBorder p={0} style={{ overflow: 'hidden' }}>
          <Table.ScrollContainer minWidth={900}>
            <Table verticalSpacing={6} horizontalSpacing="md" highlightOnHover>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{GROUPING_TITLES[grouping]}</Table.Th>
                  <Table.Th colSpan={2} p={0}>
                    <HelpLabel label="Откликов" help="Откликов, отправленных в этот день. Отменённый отклик удаляется и пропадает из счёта, в том числе за прошлые дни: цель того дня может стать невыполненной, а позиция снова попадёт в «Истекло без отклика», если её срок прошёл." />
                  </Table.Th>
                  <Table.Th ta="right"><HelpLabel label="Цель" help="Цель, действовавшая в этот день; смена в настройках прошлые дни не меняет." /></Table.Th>
                  <Table.Th ta="right">
                    <HelpLabel label="Собрано" help="Позиций, впервые собранных в этот день. Скрытые считаются, удалённые — нет: удалённая вакансия пропадает из статистики." />
                  </Table.Th>
                  <Table.Th ta="right"><HelpLabel label="Скрыто" help="Позиций, скрытых в этот день (и всё ещё скрытых)." /></Table.Th>
                  <Table.Th ta="right">
                    <HelpLabel label="Итого новых" help="Собрано минус скрыто за этот день. Скрывают часто вакансии прошлых дней, поэтому значение бывает отрицательным." />
                  </Table.Th>
                  <Table.Th ta="right">
                    <HelpLabel label="Изменено" help="Позиций, которые работодатель отредактировал в этот день: текст, зарплата, условия. Закрытие и поднятие не считаются." />
                  </Table.Th>
                  <Table.Th ta="right">
                    <HelpLabel label="Истекло без отклика" help="Позиций, у которых это был последний день, без отклика к его концу. Смена срока в настройках прошлые дни не меняет (если не отметить «Пересчитать прошлые дни»). Увеличили — ещё не истёкшие позиции истекут позже. Уменьшили — уже просроченные по новому сроку попадут в день изменения, в этот день будет всплеск." />
                  </Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {rows.map((r) => {
                  return (
                    <Table.Tr key={r.key}>
                      <Table.Td>
                        <Text size="sm" fw={r.current ? 600 : undefined} tt="none">{r.label}</Text>
                      </Table.Td>
                      <Applications row={r} />
                      <Table.Td ta="right" c="dimmed">{r.goal ?? '—'}</Table.Td>
                      <Table.Td ta="right">{r.new}</Table.Td>
                      <Table.Td ta="right" c={r.hidden ? undefined : 'dimmed'}>{r.hidden}</Table.Td>
                      <Table.Td ta="right" fw={600}>{r.new - r.hidden}</Table.Td>
                      <Table.Td ta="right" c={r.edited ? undefined : 'dimmed'}>{r.edited}</Table.Td>
                      <Table.Td ta="right">
                        {!r.expired ? <Text size="sm" c="dimmed" span>0</Text> : r.day ? (
                          <Anchor component={Link} to={`/?expired_on=${r.day}&published_from=all`} size="sm">
                            {r.expired}{r.current && ' (истекает сегодня)'}
                          </Anchor>
                        ) : r.expired}
                      </Table.Td>
                    </Table.Tr>
                  )
                })}
              </Table.Tbody>
              <Table.Tfoot>
                <Table.Tr>
                  <Table.Th>Итого</Table.Th>
                  <Table.Th colSpan={2} p={0}>
                    {total('applications')}
                    {withGoal > 0 && <Text span size="sm" c="dimmed" fw={400}> · цель выполнена {goalDays} из {withGoal} дн.</Text>}
                  </Table.Th>
                  <Table.Th />
                  <Table.Th ta="right">{total('new')}</Table.Th>
                  <Table.Th ta="right">{total('hidden')}</Table.Th>
                  <Table.Th ta="right">{total('new') - total('hidden')}</Table.Th>
                  <Table.Th ta="right">{total('edited')}</Table.Th>
                  <Table.Th ta="right">{total('expired')}</Table.Th>
                </Table.Tr>
              </Table.Tfoot>
            </Table>
          </Table.ScrollContainer>
        </Paper>
      )}
    </Stack>
  )
}
