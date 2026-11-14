import { Stack, Text } from '@mantine/core'
import { modals } from '@mantine/modals'

import { DeleteHint, DontExclude } from './DontExclude'

/** The delete confirmation of one vacancy (spec §5.4), from its card or from the feed (§8.1). */
export function confirmDeleteVacancy({ manual, ownApplication, inGroup, onConfirm }: {
  manual: boolean
  ownApplication: boolean // the application was made through this vacancy
  inGroup: boolean
  onConfirm: (exclude: boolean) => void
}) {
  const choice = { keep: false } // the modal content is not reactive: read on confirm
  modals.openConfirmModal({
    title: 'Удалить вакансию?',
    children: (
      <Stack gap="sm">
        <Text size="sm">
          {manual
            ? 'Созданная вручную вакансия будет удалена безвозвратно.'
            : 'Вакансия будет удалена вместе с ручными правками и добавлена в список исключённых, чтобы не собраться снова. ' +
              'Вернуть её можно, убрав из списка исключённых в настройках (тогда она соберётся заново, если ещё есть на площадке).'}
          {/* The group's application survives while the group has other members (spec 002 §3 p.8). */}
          {ownApplication && (inGroup
            ? <Text span fw={600}> Отклик с этой вакансии перейдёт к другой вакансии группы.</Text>
            : <Text span c="red" fw={600}> У вакансии есть отклик — он удалится вместе с резюме и историей.</Text>)}
        </Text>
        {!manual && <DeleteHint />}
        {!manual && <DontExclude onChange={(keep) => (choice.keep = keep)} />}
      </Stack>
    ),
    labels: { confirm: 'Удалить', cancel: 'Отмена' },
    confirmProps: { color: 'red' },
    onConfirm: () => onConfirm(!choice.keep),
  })
}
