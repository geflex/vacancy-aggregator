/** Names of the languages of a vacancy's text (spec 030 §5, §6), as
 * `vacancy_aggregator/language_names.py`: the rest of the detector's codes are shown by the code. */
export const LANGUAGE_NAMES: Record<string, string> = {
  ru: 'Русский',
  en: 'Английский',
  uk: 'Украинский',
  be: 'Белорусский',
  kk: 'Казахский',
  uz: 'Узбекский',
  ky: 'Киргизский',
  tg: 'Таджикский',
  az: 'Азербайджанский',
  hy: 'Армянский',
  ka: 'Грузинский',
  tt: 'Татарский',
  pl: 'Польский',
  de: 'Немецкий',
  fr: 'Французский',
  es: 'Испанский',
  pt: 'Португальский',
  it: 'Итальянский',
  nl: 'Нидерландский',
  cs: 'Чешский',
  sk: 'Словацкий',
  sr: 'Сербский',
  hr: 'Хорватский',
  bs: 'Боснийский',
  sl: 'Словенский',
  bg: 'Болгарский',
  mk: 'Македонский',
  ro: 'Румынский',
  hu: 'Венгерский',
  lt: 'Литовский',
  lv: 'Латышский',
  et: 'Эстонский',
  fi: 'Финский',
  sv: 'Шведский',
  no: 'Норвежский',
  da: 'Датский',
  el: 'Греческий',
  tr: 'Турецкий',
  he: 'Иврит',
  ar: 'Арабский',
  fa: 'Персидский',
  hi: 'Хинди',
  zh: 'Китайский',
  ja: 'Японский',
  ko: 'Корейский',
  vi: 'Вьетнамский',
  th: 'Тайский',
  id: 'Индонезийский',
  ms: 'Малайский',
}

export const languageName = (code: string): string => LANGUAGE_NAMES[code] ?? code

/** `vacancy_language` of settings.yaml (spec 030 §5). */
export type LanguageMode = 'off' | 'detect' | 'hide' | 'delete'
export type VacancyLanguageSettings = { mode?: LanguageMode; allowed?: string[]; min_share?: number }

export const LANGUAGE_DEFAULTS = { mode: 'hide' as LanguageMode, allowed: ['ru', 'en'], min_share: 0.2 }

/** The codes of a vacancy's languages to show as a badge: all but the first allowed one (the
 * norm, e.g. Russian), each marked whether it is allowed (spec 030 §6.1). */
export function languageBadges(languages: unknown, allowed: string[]): { code: string; allowed: boolean }[] {
  if (!Array.isArray(languages)) return []
  return languages
    .filter((c): c is string => typeof c === 'string' && c !== allowed[0])
    .map((code) => ({ code, allowed: allowed.includes(code) }))
}
