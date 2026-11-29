// One dialog for card and bulk applying: the composition and the deletion warning (spec 054 §3.5).

import { modals } from '@mantine/modals'
import { createElement } from 'react'

import { ConfirmActions } from './ConfirmActions'

export const ACTION_LABELS: Record<string, string> = {
  delete: 'Удалить',
  hide: 'Скрыть',
  priority: 'Приоритет',
  note: 'Заметка',
  metadata: 'Метаданные',
  note_skipped: 'Заметка',
}

export function compositionText(composition: Record<string, number>): string {
  return Object.entries(composition)
    .filter(([, count]) => count > 0)
    .map(([kind, count]) => `${ACTION_LABELS[kind] ?? kind} ${count}`)
    .join(' · ')
}

export function confirmActions({
  composition,
  danger,
  onConfirm,
}: {
  composition: Record<string, number>
  danger: boolean
  onConfirm: (exclude: boolean) => void
}) {
  modals.open({
    title: danger ? 'Применить действия с удалением?' : 'Применить действия?',
    children: createElement(ConfirmActions, {
      text: compositionText(composition),
      danger,
      onConfirm,
    }),
  })
}
