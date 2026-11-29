import { Alert, Button, Chip, Group, Loader, Modal, NumberInput, SegmentedControl, Select, Stack, Text, Tooltip } from '@mantine/core'
import { AddSelect } from '../AddSelect'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'

import { useSkills } from '../../api/hooks'
import { interviewKeys, startSession, useInterviewStatus, useVacancyPlan } from '../../api/interview'
import { ApiError } from '../../api/client'
import type { InterviewMode, InterviewPlannedTopic, ProfileContext } from '../../api/types'
import { dots, MODE_HINTS, MODE_LABELS, PROFILE_HINTS, PROFILE_LABELS, STEP_LABELS } from '../../lib/interview'
import { MemoryHint } from '../memory/MemoryHint'

const MODES: InterviewMode[] = ['train', 'exam']
const CONTEXTS: ProfileContext[] = ['none', 'years', 'full']

/**
 * A session's settings before it starts (spec 026 §2 p.1): the topics — the vacancy's skills,
 * required ones on, more from the registry — the number of questions, the mode, the resume's
 * experience in the prompt and the command. `vacancyId` null — a review session of the due topics.
 */
export function StartSessionModal({ vacancyId, opened, onClose, commandId, note }: {
  vacancyId: number | null
  opened: boolean
  onClose: () => void
  /** The chat command's choice and the user's wishes (spec 045 §7.4, 055 §7.3). */
  commandId?: string | null
  note?: string | null
}) {
  const status = useInterviewStatus()
  const plan = useVacancyPlan(vacancyId ?? 0, opened && vacancyId !== null)
  const skills = useSkills()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [picked, setPicked] = useState<string[] | null>(null)
  const [added, setAdded] = useState<string[]>([])
  const [questions, setQuestions] = useState<number | null>(null)
  const [mode, setMode] = useState<InterviewMode | null>(null)
  const [context, setContext] = useState<ProfileContext | null>(null)
  const [command, setCommand] = useState<string | null>(commandId ?? null)
  useEffect(() => {
    if (opened) setCommand(commandId ?? null)
  }, [opened, commandId])
  const [step, setStep] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const starting = step !== null

  const s = status.data
  const topics: InterviewPlannedTopic[] = plan.data?.topics ?? []
  // Required ones (and the due ones) are on by default (§2 p.1).
  const chosen = picked ?? topics.filter((t) => t.weight >= 1 || t.due).map((t) => t.topic)
  const all = [...chosen, ...added.filter((a) => !chosen.includes(a))]
  const toggle = (topic: string) => setPicked(chosen.includes(topic) ? chosen.filter((x) => x !== topic) : [...chosen, topic])
  const options = (skills.data?.skills ?? [])
    .filter((x) => !x.not_skill && !topics.some((t) => t.topic === x.name) && !added.includes(x.name))
    .map((x) => x.name)

  const close = () => {
    if (starting) return
    setPicked(null)
    setAdded([])
    setError(null)
    onClose()
  }
  const start = async () => {
    setError(null)
    setStep('plan')
    let id: number | null = null
    try {
      await startSession(
        {
          vacancy_id: vacancyId,
          topics: vacancyId === null ? undefined : all,
          questions: questions ?? undefined,
          mode: mode ?? s?.mode,
          profile_context: context ?? s?.profile_context,
          command_id: command ?? s?.default_command,
          note: note ?? undefined,
        },
        (e) => {
          if ('session_id' in e) id = e.session_id
          else if ('step' in e) setStep(e.step)
          else if ('error' in e) setError(e.error)
        },
      )
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err))
    } finally {
      setStep(null)
      qc.invalidateQueries({ queryKey: interviewKeys.all })
    }
    // A failed first step is retried on the session's page.
    if (id !== null) navigate(`/interview/${id}`)
  }

  const isReview = vacancyId === null
  return (
    <Modal opened={opened} onClose={close} size="lg" title={isReview ? 'Повторение' : 'Подготовка к собеседованию'}>
      <Stack gap="sm">
        {s && !s.available && <Alert color="yellow" title="Подготовка недоступна">{s.reason}</Alert>}
        {note && (
          <Alert color="blue" variant="light" p="xs">
            <Text size="xs">Пожелания из чата: {note}</Text>
          </Alert>
        )}
        <MemoryHint usage="interview" />
        {isReview ? (
          <Text size="sm">Темы, которые пора повторить: {s?.due_topics ?? 0}. По два вопроса на тему, сложность — с последней.</Text>
        ) : (
          <Stack gap={4}>
            <Text size="sm" fw={500}>Темы</Text>
            {plan.isPending && <Loader size="xs" />}
            {plan.data && !topics.length && <Text size="sm" c="dimmed">У вакансии нет навыков — добавьте темы из реестра.</Text>}
            <Text size="xs" c="dimmed">
              Отмечены обязательные навыки вакансии; оранжевые — слабые темы, синие — пора повторить. Сложность — в подсказке.
              Выбрано: {all.length}.
            </Text>
            <Group gap={6}>
              {topics.map((t) => (
                <Tooltip key={t.topic} openDelay={300} label={[
                  `Стартовая сложность ${t.difficulty} из 5 ${dots(t.difficulty)}`,
                  t.weight < 1 ? 'необязательный навык' : '',
                  t.weak ? 'слабая тема' : '',
                  t.due ? 'пора повторить' : '',
                ].filter(Boolean).join(' · ')}>
                  <Chip size="xs" checked={chosen.includes(t.topic)} onChange={() => toggle(t.topic)}
                    color={t.weak ? 'orange' : t.due ? 'blue' : undefined} variant={t.weight < 1 ? 'outline' : 'light'}>
                    {t.topic}
                  </Chip>
                </Tooltip>
              ))}
              {added.map((topic) => (
                <Chip key={topic} size="xs" checked onChange={() => setAdded(added.filter((x) => x !== topic))}>{topic}</Chip>
              ))}
            </Group>
            <AddSelect size="xs" w={260} placeholder="Добавить тему из реестра" data={options}
              onAdd={(v) => setAdded([...added, v])} nothingFoundMessage="Нет такого навыка" />
          </Stack>
        )}
        <Group grow align="flex-start">
          <NumberInput size="xs" label="Вопросов" min={1} max={100} value={questions ?? (isReview ? '' : s?.questions ?? 15)}
            placeholder={isReview ? 'по 2 на тему' : undefined} onChange={(v) => setQuestions(typeof v === 'number' ? v : null)} />
          <Select size="xs" label="Команда" allowDeselect={false} value={command ?? s?.default_command ?? null} onChange={setCommand}
            data={(s?.commands ?? []).map((c) => ({ value: c.id, label: c.title }))} />
        </Group>
        <Stack gap={4}>
          <Text size="xs" fw={500}>Режим</Text>
          <SegmentedControl size="xs" value={mode ?? s?.mode ?? 'train'} onChange={(v) => setMode(v as InterviewMode)}
            data={MODES.map((m) => ({ value: m, label: MODE_LABELS[m] }))} />
          <Text size="xs" c="dimmed">{MODE_HINTS[mode ?? s?.mode ?? 'train']}</Text>
        </Stack>
        <Stack gap={4}>
          <Text size="xs" fw={500}>Опыт из резюме в вопросах</Text>
          <SegmentedControl size="xs" value={context ?? s?.profile_context ?? 'none'} onChange={(v) => setContext(v as ProfileContext)}
            data={CONTEXTS.map((c) => ({ value: c, label: PROFILE_LABELS[c] }))} />
          <Text size="xs" c="dimmed">{PROFILE_HINTS[context ?? s?.profile_context ?? 'none']}</Text>
        </Stack>
        {error && <Alert color="red" title="Не получилось">{error}</Alert>}
        <Group justify="flex-end">
          {starting && (
            <Group gap="xs"><Loader size="xs" /><Text size="xs" c="dimmed">{STEP_LABELS[step ?? ''] ?? 'Начинаю…'}</Text></Group>
          )}
          <Button size="xs" variant="subtle" onClick={close} disabled={starting}>Отмена</Button>
          <Button size="xs" loading={starting} onClick={() => void start()}
            disabled={!s?.available || (!isReview && all.length === 0) || (isReview && !s?.due_topics)}>
            Начать
          </Button>
        </Group>
      </Stack>
    </Modal>
  )
}
