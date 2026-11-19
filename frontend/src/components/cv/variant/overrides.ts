import type { CvCompany, CvText } from '../../../api/types'
import { isEmptyText, textOf } from '../../../lib/cv'
import type { Ctx } from './context'

/** What an override is and its value, in words — the hint on «Переопределено» (spec 011 §4). */

const MAX = 80
const cut = (s: string, max = MAX) => (s.length > max ? `${s.slice(0, max - 1)}…` : s)

const DATE_FORMATS: Record<string, string> = { 'YYYY.MM': '2025.07', 'MM.YYYY': '07.2025', month: 'июль 2025' }
const SECTIONS: Record<string, string> = { experience: 'опыт', education: 'образование', skills: 'навыки', languages: 'языки' }

/** The setting a path stands for. */
export function overrideLabel(path: string[]): string {
  const last = path[path.length - 1]
  const at = path.join('.')
  if (path[0] === 'skill_categories') {
    if (last === 'include') return 'Группа навыков в резюме'
    if (last === 'name') return 'Название группы навыков'
    if (last === 'skills') return 'Навыки группы'
    return 'Группа навыков'
  }
  if (path[0] === 'category_order') return 'Порядок групп навыков'
  if (last === 'include') {
    if (path[0] === 'companies' && path.length === 3) return 'Компания в резюме'
    if (path.includes('projects')) return 'Проект в резюме'
    if (path.includes('achievements')) return 'Достижение в резюме'
    return 'В резюме'
  }
  if (path[0] === 'skill_order') return 'Порядок навыков в группе'
  if (path[0] === 'layout' && path[1] === 'section_breaks') return `Разрыв перед разделом «${SECTIONS[last] ?? last}»`
  if (path[0] === 'languages' && last === 'level') return 'Уровень языка'
  if (path[0] === 'companies') {
    if (last === 'text') return 'Текст достижения'
    if (last === 'stack') return 'Стек компании'
    if (last === 'stack_order') return 'Порядок стека'
    if (last === 'position') return 'Должность'
    if (last === 'position_text') return 'Свой текст должности'
    if (last === 'wording') return 'Формулировка достижения'
    if (last === 'page_break') return 'Разрыв страницы перед компанией'
    if (last === 'show_projects') return 'Показывать проекты'
    if (last === 'achievement_order') return 'Порядок достижений'
  }
  const labels: Record<string, string> = {
    lang: 'Язык',
    title: 'Заголовок',
    about: '«О себе»',
    company_order: 'Порядок компаний',
    core_skills: 'Навыки без упоминания',
    'layout.group_by_project': 'Группировать по проектам',
    'layout.template': 'Шаблон PDF',
    'layout.markdown_template': 'Шаблон Markdown',
    'layout.text_template': 'Шаблон TXT',
    'layout.justify': 'Выравнивание по ширине',
    'layout.date_format': 'Формат дат',
    'layout.filename': 'Имя файла',
    'layout.max_pages': 'Не больше страниц',
  }
  return labels[at] ?? at
}

const isText = (v: unknown): v is CvText =>
  typeof v === 'object' && v !== null && !Array.isArray(v) && Object.keys(v).every((k) => k === 'ru' || k === 'en')

const textValue = (t: CvText) =>
  isEmptyText(t) ? 'пусто' : (['ru', 'en'] as const).filter((l) => textOf(t, l)).map((l) => `${l}: «${cut(textOf(t, l), 60)}»`).join(', ')

/** `{skill: on}` as «+A, −B». */
export const plusMinus = (map: Record<string, boolean>) =>
  Object.entries(map).map(([k, on]) => `${on ? '+' : '−'}${k}`).join(', ') || 'без изменений'

/** A value of a path, in words. */
export function overrideValue(ctx: Ctx, path: string[], value: unknown): string {
  const last = path[path.length - 1]
  if (value === undefined || value === null) return 'не задано'
  if (typeof value === 'boolean') {
    if (last === 'include') return value ? 'включено вручную' : 'исключено вручную'
    if (last === 'show_projects') return value ? 'показаны' : 'скрыты'
    return value ? 'да' : 'нет'
  }
  if (typeof value === 'number') return String(value)
  if (typeof value === 'string') {
    if (last === 'position' && path[0] === 'companies') return positionName(ctx, path[1], value)
    if (last === 'wording' && path[0] === 'companies') return wordingName(ctx, path[1], path[3], value)
    if (last === 'lang') return value.toUpperCase()
    if (last === 'date_format') return DATE_FORMATS[value] ?? value
    if (value.startsWith('builtin:')) return `встроенный ${value.slice('builtin:'.length)}`
    return cut(value)
  }
  if (Array.isArray(value)) {
    const names = path[0] === 'company_order'
      ? value.map((id) => ctx.profile.companies.find((c) => c.id === id)?.name ?? String(id))
      : path[0] === 'category_order'
        ? value.map((id) => {
          const name = ctx.profile.skill_categories.find((c) => c.id === id)?.name ?? ctx.effective.skill_categories?.[String(id)]?.name
          return textOf(name, 'ru') || textOf(name, 'en') || String(id)
        })
        : value.map(String)
    return cut(names.join(' → '), 160)
  }
  if (isText(value)) return textValue(value)
  if (typeof value === 'object' && Object.values(value).every((v) => typeof v === 'boolean')) {
    return cut(plusMinus(value as Record<string, boolean>), 160)
  }
  return cut(JSON.stringify(value))
}

/** A company's position by its id, as in the variant's choice (spec 031 §4.2). */
export function positionName(ctx: Ctx, companyId: string, id: string): string {
  const p = ctx.profile.companies.find((c) => c.id === companyId)?.positions.find((x) => x.id === id)
  return p ? cut(textOf(p.title, 'ru') || textOf(p.title, 'en') || id, 60) : `удалённая (${id})`
}

/** An achievement's wording by its id: its label, else the start of its text (spec 031 §8.2). */
export function wordingName(ctx: Ctx, companyId: string, achievementId: string, id: string): string {
  const a = ctx.profile.companies.find((c) => c.id === companyId)?.achievements.find((x) => x.id === achievementId)
  if (id === 'main') return a?.label?.trim() || 'Основная'
  const w = a?.wordings?.find((x) => x.id === id)
  if (!w) return `удалённая (${id})`
  return w.label?.trim() || cut(textOf(w.text, 'ru') || textOf(w.text, 'en') || id, 40)
}

/** «Переопределено» on a reset button: the setting, its value here and the inherited one. */
export function overrideHint(ctx: Ctx, path: string[]): string[] {
  const inherited = ctx.inheritedAt(path)
  const target = ctx.variant.parent_id ? 'к родителю' : 'к профилю'
  return [
    `Переопределено — ${overrideLabel(path)}: ${overrideValue(ctx, path, ctx.own(path))}`,
    ...(inherited !== undefined ? [`У родителя: ${overrideValue(ctx, path, inherited)}`] : []),
    `Клик — вернуть ${target}`,
  ]
}

/** What the variant changed in a company — the hint on its «переопределено» badge. */
export function companyOverrideLines(ctx: Ctx, c: CvCompany): string[] {
  const o = ctx.effective.companies?.[c.id] ?? {}
  const lang = ctx.effective.lang ?? 'ru'
  const nameOf = (t: CvText) => cut(textOf(t, lang) || textOf(t, lang === 'ru' ? 'en' : 'ru'), 50)
  const lines: string[] = []
  if (o.position) lines.push(`Должность: ${positionName(ctx, c.id, o.position)}`)
  if (o.position_text && !isEmptyText(o.position_text)) lines.push(`Должность: свой текст «${nameOf(o.position_text)}»`)
  if (o.show_projects !== undefined) lines.push(`Проекты: ${o.show_projects ? 'показаны' : 'скрыты'}`)
  for (const [id, p] of Object.entries(o.projects ?? {})) {
    if (p.include === undefined) continue
    const project = c.projects.find((x) => x.id === id)
    lines.push(`Проект «${project ? nameOf(project.text) : id}»: ${p.include ? 'включён' : 'исключён'} вручную`)
  }
  for (const [id, a] of Object.entries(o.achievements ?? {})) {
    const achievement = c.achievements.find((x) => x.id === id)
    const name = `Достижение «${achievement ? nameOf(achievement.text) : id}»`
    if (a.include !== undefined) lines.push(`${name}: ${a.include ? 'включено' : 'исключено'} вручную`)
    if (a.text && !isEmptyText(a.text)) lines.push(`${name}: свой текст`)
    if (a.wording) lines.push(`${name}: формулировка «${wordingName(ctx, c.id, id, a.wording)}»`)
  }
  if (o.achievement_order?.length) lines.push('Свой порядок достижений')
  if (o.stack && Object.keys(o.stack).length) lines.push(`Стек: ${cut(plusMinus(o.stack), 160)}`)
  if (o.stack_order?.length) lines.push(`Порядок стека: ${cut(o.stack_order.join(' → '), 160)}`)
  return lines.length ? lines : ['Свои настройки компании']
}
