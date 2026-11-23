// Built-in preview data sets (spec 041 §4). Values match the backend SyntheticSample.

import type { SyntheticSample } from '../api/types'

export const SYNTHETIC_SAMPLES: { value: SyntheticSample; label: string; hint: string }[] = [
  {
    value: 'full',
    label: 'Все данные',
    hint: 'Новые, обновлённые и вернувшиеся вакансии, автослинковка, все причины «не в наборах», предупреждения и ошибки; часть полей пустая.',
  },
  {
    value: 'many',
    label: 'Много вакансий',
    hint: 'Больше 50 новых вакансий и длинные списки обновлённых и вернувшихся — видно лимиты и «… и ещё N».',
  },
  {
    value: 'failures',
    label: 'Только сбои',
    hint: 'Ни одной вакансии, только предупреждения и ошибки — для проверки пресета «Только сбои».',
  },
  {
    value: 'empty',
    label: 'Ничего нет',
    hint: 'Пустые списки и нулевые счётчики: шаблон прогона рендерится в пустоту.',
  },
]
