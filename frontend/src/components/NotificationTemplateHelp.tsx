import { Code, Group, Modal, ScrollArea, Stack, Table, Text, Title } from '@mantine/core'
import type { ReactNode } from 'react'

type VarRow = { name: string; type: string; text: ReactNode }

function VarTable({ rows }: { rows: VarRow[] }) {
  return (
    <Table withTableBorder withColumnBorders fz="xs" verticalSpacing={4} horizontalSpacing="xs">
      <Table.Thead>
        <Table.Tr>
          <Table.Th w={150}>Переменная</Table.Th>
          <Table.Th w={150}>Тип</Table.Th>
          <Table.Th>Что содержит</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {rows.map((row) => (
          <Table.Tr key={row.name}>
            <Table.Td><Code>{row.name}</Code></Table.Td>
            <Table.Td c="dimmed">{row.type}</Table.Td>
            <Table.Td>{row.text}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Stack gap={6}>
      <Title order={6}>{title}</Title>
      {children}
    </Stack>
  )
}

const TOP_LEVEL: VarRow[] = [
  { name: 'kind', type: 'строка', text: <><Code>run</Code> — сообщение о прогоне, <Code>digest</Code> — дайджест.</> },
  { name: 'runs', type: 'список RunInfo', text: 'Прогоны сообщения: батч для прогона, все прогоны периода для дайджеста. Объект описан ниже.' },
  { name: 'new_sets', type: 'список SetBlock', text: 'Блоки новых вакансий по наборам в порядке настроек; встроенный «Все» — последним. Объект описан ниже.' },
  { name: 'updated', type: 'список Vacancy', text: 'Обновлённые вакансии в порядке появления в прогоне; без процента мэтча.' },
  { name: 'returned', type: 'список Vacancy', text: 'Вакансии, вернувшиеся после скрытия, в порядке появления в прогоне.' },
  { name: 'not_in_sets', type: 'список Vacancy', text: 'Только новые вакансии, не попавшие в блоки наборов. Причина — в поле reason.' },
  { name: 'totals', type: 'Totals', text: 'Счётчики сообщения; объект описан ниже.' },
  { name: 'warnings', type: 'список RunInfo', text: 'Прогоны со статусом partial или busy; у них есть error.' },
  { name: 'errors', type: 'список RunInfo', text: 'Прогоны со статусом failed.' },
  { name: 'period_start', type: 'дата или null', text: 'Начало периода дайджеста. Для сообщения о прогоне — null.' },
  { name: 'period_end', type: 'дата или null', text: 'Конец периода дайджеста. Для сообщения о прогоне — null.' },
  { name: 'now', type: 'дата', text: 'Время рендера шаблона.' },
]

const VACANCY: VarRow[] = [
  { name: 'vacancy_id', type: 'число или null', text: 'id вакансии в базе. null — вакансию удалили, остался снимок.' },
  { name: 'kind', type: 'строка', text: <><Code>new</Code>, <Code>updated</Code> или <Code>returned</Code> — событие снимка. В not_in_sets всегда new.</> },
  { name: 'title', type: 'строка', text: 'Заголовок вакансии.' },
  { name: 'url', type: 'строка или null', text: 'Ссылка на вакансию; может быть null.' },
  { name: 'company', type: 'строка или null', text: 'Компания; может быть null.' },
  { name: 'salary', type: 'строка или null', text: 'Зарплата как её видела площадка; может быть null.' },
  { name: 'source_id, source_name', type: 'строка', text: 'Идентификатор и название источника.' },
  { name: 'auto_linked', type: 'true/false', text: 'Новая вакансия автоматически слинкована при создании и требует подтверждения.' },
  { name: 'reason', type: 'строка', text: <><Code>deleted</Code>, <Code>hidden</Code>, <Code>linked</Code>, <Code>filtered</Code> — почему вакансии нет в наборах; у остальных — <Code>none</Code>.</> },
  { name: 'published_at', type: 'дата или null', text: 'Дата публикации вакансии; может быть null.' },
  { name: 'first_seen_at', type: 'дата или null', text: 'Когда вакансия впервые появилась в базе.' },
  { name: 'changed_at', type: 'дата или null', text: 'Когда прогон увидел изменение или возврат; для новых — first_seen_at.' },
  { name: 'position', type: 'число', text: 'Порядок появления в прогоне.' },
  { name: 'score', type: 'число или null', text: 'Процент совпадения навыков. Только в new_sets.items; в остальных списках null.' },
  { name: 'link', type: 'HTML', text: 'Готовая безопасная ссылка «заголовок»; если url пустой — просто экранированный заголовок.' },
  { name: 'line', type: 'HTML', text: 'Готовая строка списка: процент (если есть), ссылка, компания и зарплата (если есть).' },
]

const SET_BLOCK: VarRow[] = [
  { name: 'id', type: 'число или null', text: 'id сохранённого набора; у встроенного «Все» — null.' },
  { name: 'name', type: 'строка', text: 'Название набора.' },
  { name: 'count', type: 'число', text: 'Сколько вакансий подошло до дедупликации между наборами.' },
  { name: 'available', type: 'число', text: 'Сколько осталось после дедупликации; столько строк можно показать без повторов.' },
  { name: 'max_items', type: 'число', text: 'Лимит из настроек набора — значение по умолчанию для шаблона. 0 означает, что набора в контексте нет.' },
  { name: 'items', type: 'список Vacancy', text: 'Все вакансии набора после дедупликации, по убыванию score. Лимит сообщения задаёт шаблон фильтром limit. Объект Vacancy описан ниже.' },
]

const RUN_INFO: VarRow[] = [
  { name: 'id', type: 'число', text: 'id прогона (0 у ещё не сохранённого).' },
  { name: 'source_id, source_name', type: 'строка', text: 'Идентификатор и название источника.' },
  { name: 'status', type: 'строка', text: <><Code>success</Code>, <Code>partial</Code>, <Code>failed</Code> или <Code>busy</Code>.</> },
  { name: 'trigger', type: 'строка', text: 'Как запущен прогон: расписание, вручную, из CLI и т. п.' },
  { name: 'created, updated, returned', type: 'число', text: 'Счётчики прогона: новые, обновлённые, вернувшиеся.' },
  { name: 'auto_linked', type: 'число', text: 'Сколько новых вакансий слинковано автоматически.' },
  { name: 'hidden_language, deleted_language', type: 'число', text: 'Скрыто и удалено по языку.' },
  { name: 'error', type: 'строка или null', text: 'Текст ошибки или предупреждения; null, если всё хорошо.' },
  { name: 'icon', type: 'строка', text: 'Готовый значок статуса: ✅, ⚠️, ❌ или ⏳.' },
  { name: 'finished_at', type: 'дата или null', text: 'Время завершения; может быть null.' },
]

const TOTALS: VarRow[] = [
  { name: 'new', type: 'число', text: 'Все новые вакансии, включая not_in_sets.' },
  { name: 'updated', type: 'число', text: 'Обновлённые вакансии.' },
  { name: 'returned', type: 'число', text: 'Вернувшиеся после скрытия.' },
  { name: 'auto_linked', type: 'число', text: 'Новые вакансии, слинкованные автоматически.' },
  { name: 'hidden_language', type: 'число', text: 'Скрыто по языку.' },
  { name: 'deleted_language', type: 'число', text: 'Удалено по языку.' },
  { name: 'not_in_sets', type: 'число', text: 'Новые вакансии, не попавшие в блоки наборов.' },
]

const EXAMPLE = `{# 5 последних по дате публикации; без даты — в конце #}
{% for v in s.items|sort_by('published_at', reverse=True)|limit(5) %}
• {{ v.line }}
{% endfor %}

{# 3 лучших по мэтчу; score уже отсортирован по убыванию #}
{% for v in s.items|limit(3) %}
• {{ v.score }}% — {{ v.link }}
{% endfor %}

{# только новые с предупреждением #}
{% if totals.new and warnings %}
<b>Есть новые вакансии, но сбор неполный</b>
{% endif %}`

const TRIM_EXAMPLE = `{# без «-» вокруг блока останутся лишние пустые строки #}
{%- if totals.new -%}
<b>Новые: {{ totals.new }}</b>
{%- endif -%}`

/** The full variable reference for the notification template (spec 041 §2). */
export function NotificationTemplateHelp({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  return (
    <Modal opened={opened} onClose={onClose} title="Переменные шаблона" size="xl">
      <ScrollArea.Autosize mah="72vh" type="auto" offsetScrollbars>
        <Stack gap="lg">
          <Stack gap="xs">
            <Text size="sm">
              Шаблон — Jinja2 с HTML-разметкой Telegram. Динамические значения экранируются
              автоматически, поэтому вставлять их можно как есть. Списки приходят уже
              подготовленными; запросов к базе во время рендера нет.
            </Text>
            <Text size="sm" fw={700}>
              Если после рендера не осталось видимого текста — только пробелы, переносы строк
              и HTML-теги, — уведомление не отправляется. Заголовок «Дайджест» и заглушка
              «Никаких изменений.» в встроенных шаблонах — это текст, поэтому дайджест без
              данных всё равно отправляется.
            </Text>
          </Stack>

          <Section title="Общие переменные">
            <VarTable rows={TOP_LEVEL} />
          </Section>

          <Section title="Объект Vacancy — вакансия в списках">
            <Text size="xs" c="dimmed">
              Используется в new_sets[].items, updated, returned и not_in_sets.
            </Text>
            <VarTable rows={VACANCY} />
          </Section>

          <Section title="Объект SetBlock — блок набора в new_sets">
            <VarTable rows={SET_BLOCK} />
          </Section>

          <Section title="Объект RunInfo — прогон">
            <Text size="xs" c="dimmed">Используется в runs, warnings и errors.</Text>
            <VarTable rows={RUN_INFO} />
          </Section>

          <Section title="Объект Totals — счётчики">
            <VarTable rows={TOTALS} />
          </Section>

          <Section title="Порядок по умолчанию">
            <Stack gap={4}>
              <Text size="sm">• Блоки new_sets идут в порядке настроек, встроенный «Все» — последним.</Text>
              <Text size="sm">
                • В new_sets[].items сначала вакансии с процентом совпадения по убыванию, затем
                без процента; при равном проценте — по position.
              </Text>
              <Text size="sm">
                • updated, returned и not_in_sets идут по position — порядку появления в прогоне.
              </Text>
              <Text size="sm">
                • items содержит весь набор после дедупликации; лимит сообщения задаёт шаблон.
                У набора нет неявного обрезания по max_items — используйте limit.
              </Text>
            </Stack>
          </Section>

          <Section title="Сортировка, лимит и даты">
            <Stack gap={6}>
              <Text size="sm">
                <Code>sort_by('поле', reverse=True)</Code> сортирует по полю вакансии; вакансии
                с null в этом поле всегда идут в конец. <Code>limit(n)</Code> берёт первые n
                элементов. <Code>fmt_dt</Code> форматирует дату: <Code>{"{{ now|fmt_dt }}"}</Code>,
                по умолчанию <Code>%d.%m.%Y %H:%M</Code>; можно передать свой формат:
                <Code>{"{{ now|fmt_dt('%d.%m.%Y') }}"}</Code>.
              </Text>
              <Code block style={{ whiteSpace: 'pre-wrap' }}>{EXAMPLE}</Code>
            </Stack>
          </Section>

          <Section title="Обрезка пробелов: {%- и -%}">
            <Stack gap={6}>
              <Text size="sm">
                Jinja оставляет вокруг блоков пробелы и переносы строк. Знак «минус» после
                <Code>{'{%'}</Code> (<Code>{'{%-'}</Code>) убирает пробелы перед тегом, а перед
                <Code>{'%}'}</Code> (<Code>{'-%}'}</Code>) — после тега. В встроенных шаблонах
                так убраны пустые строки в начале, конце и между блоками.
              </Text>
              <Text size="sm">
                Если писать свой шаблон без этих знаков, Telegram покажет лишние пустые строки,
                хотя текст не станет пустым. Для аккуратного вида ставьте <Code>{'{%-'}</Code> и
                <Code>{'-%}'}</Code> у условных блоков и циклов.
              </Text>
              <Code block style={{ whiteSpace: 'pre-wrap' }}>{TRIM_EXAMPLE}</Code>
            </Stack>
          </Section>

          <Section title="HTML">
            <Stack gap={4}>
              <Text size="sm">
                Разметка — только HTML, поддерживаемый Telegram: <Code>{'<b>'}</Code>, <Code>{'<i>'}</Code>,
                <Code>{'<u>'}</Code>, <Code>{'<s>'}</Code>, <Code>{'<a href="…">'}</Code>, <Code>{'<code>'}</Code>,
                <Code>{'<pre>'}</Code>. Markdown не поддерживается.
              </Text>
              <Text size="sm">
                Для ссылки на вакансию используйте готовое поле <Code>v.link</Code>: оно уже
                экранировано и безопасно. Для компактной строки списка — <Code>v.line</Code>.
              </Text>
            </Stack>
          </Section>

          <Group justify="flex-end">
            <Text size="xs" c="dimmed">Полный контекст собирается один раз перед рендером.</Text>
          </Group>
        </Stack>
      </ScrollArea.Autosize>
    </Modal>
  )
}
