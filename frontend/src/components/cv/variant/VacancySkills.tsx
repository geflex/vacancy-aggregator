import { Badge, Button, Card, Group, Stack, Text, Tooltip } from '@mantine/core'
import { useCvMatches, useCvVacancySkills } from '../../../api/hooks'
import type { CvOverrides, CvVacancySkill } from '../../../api/types'
import { MatchBadge } from '../../MatchBadge'
import { setPath } from '../../../lib/cv'
import { optionKey, skillOptions } from '../../../lib/skills'
import type { Ctx } from './context'
import { QueryStatus } from '../../QueryStatus'

const STATUS: Record<CvVacancySkill['status'], { label: string; color: string }> = {
  in_cv: { label: 'в резюме', color: 'green' },
  hidden: { label: 'скрыт', color: 'orange' },
  core: { label: 'без упоминания', color: 'teal' },
  in_profile: { label: 'есть в профиле', color: 'blue' },
  none: { label: 'нет опыта', color: 'gray' },
}
const REASONS: Record<string, string> = {
  hidden: 'скрыт в навыках',
  stack_hidden: 'скрыт в стеках',
  removed: 'убран из стека',
  no_category: 'нет группы в профиле',
  excluded: 'исключён полностью',
}

export function VacancySkills({ ctx }: { ctx: Ctx }) {
  const v = ctx.variant
  const skills = useCvVacancySkills(v.id, !!v.vacancy)
  // Refetched after every saved edit of the variant (spec 011 §6.6).
  const match = useCvMatches(v.vacancy?.id).data?.variants.find((m) => m.variant_id === v.id)?.match ?? null
  /** Un-hide in «Навыки» and stacks: an own `false` over an inherited `true`, else no key. */
  const show = (name: string) => (own: CvOverrides) => {
    const base = skillOptions(name, ctx.profile.skill_options, v.inherited.skills)
    const k = optionKey(own.skills, name) ?? name
    for (const f of ['hide_in_skills', 'hide_in_stacks', 'exclude'] as const) own = setPath(own, ['skills', k, f], base[f] ? false : undefined)
    return own
  }
  return (
    <Card withBorder>
      <Group gap="xs" mb={4}>
        <Text fw={500}>Навыки вакансии</Text>
        <MatchBadge match={match} />
      </Group>
      {skills.data === undefined ? <QueryStatus query={skills} size="xs" py="xs" /> : !skills.data?.length ? (
        <Text size="sm" c="dimmed">У вакансии нет навыков.</Text>
      ) : (
        <Stack gap={4}>
          {skills.data.map((s) => (
            <Group key={s.name} gap="xs">
              <Badge color={STATUS[s.status].color} variant="light" w={150}>{STATUS[s.status].label}</Badge>
              <Text size="sm">{s.name}</Text>
              {s.reasons.length > 0 && <Text size="xs" c="dimmed">{s.reasons.map((r) => REASONS[r]).join(', ')}</Text>}
              {s.status === 'hidden' && (['hidden', 'stack_hidden', 'excluded'] as const).some((r) => s.reasons.includes(r)) && (
                <Button size="compact-xs" variant="subtle" onClick={() => ctx.change(show(s.name))}>показать</Button>
              )}
              {s.status === 'none' && (
                <Tooltip label="Навык без упоминания: в мэтче — без лет; показать в «Навыках» — в настройках навыков">
                  <Button size="compact-xs" variant="subtle" color="teal" onClick={() => ctx.set(['core_skills', s.name], true)}>
                    добавить без упоминания
                  </Button>
                </Tooltip>
              )}
            </Group>
          ))}
        </Stack>
      )}
    </Card>
  )
}
