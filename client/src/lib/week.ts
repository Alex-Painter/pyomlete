/**
 * Calendar dates for the week view. Dates are `YYYY-MM-DD` strings, as the
 * API sends them, and all arithmetic runs in UTC so a clocks change can never
 * make a day 23 hours long and skip a date.
 */
import type { ISODate, PlanDay } from '@/lib/types'

const DAY_SHORT = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const DAY_LONG = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const MONTH_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const MONTH_LONG = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
]

const MS_PER_DAY = 86_400_000

function toUTC(date: ISODate): Date {
  const [y, m, d] = date.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d))
}

function fromUTC(d: Date): ISODate {
  return d.toISOString().slice(0, 10)
}

/** Today on this device's calendar, not UTC's. */
export function todayISO(now: Date = new Date()): ISODate {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

export function addDays(date: ISODate, n: number): ISODate {
  return fromUTC(new Date(toUTC(date).getTime() + n * MS_PER_DAY))
}

/** Whole days from `a` to `b`; negative when `b` is earlier. */
export function daysBetween(a: ISODate, b: ISODate): number {
  return Math.round((toUTC(b).getTime() - toUTC(a).getTime()) / MS_PER_DAY)
}

/** 0 is Monday, matching the server's `week_start_weekday`. */
export function weekdayOf(date: ISODate): number {
  return (toUTC(date).getUTCDay() + 6) % 7
}

/** The most recent `weekday` on or before `today`. */
export function weekStartFor(today: ISODate, weekday: number): ISODate {
  return addDays(today, -((weekdayOf(today) - weekday + 7) % 7))
}

/**
 * The week "Plan a week" opens: this one, or next week on its last day, when
 * this week is all but over. An existing list for that week is opened rather
 * than a second one made.
 */
export function weekToPlan(
  today: ISODate,
  weekday: number,
  lists: { id: string; week_start: ISODate | null }[],
): { weekStart: ISODate; listId: string | null } {
  const current = weekStartFor(today, weekday)
  const weekStart = daysBetween(current, today) === 6 ? addDays(current, 7) : current
  return { weekStart, listId: lists.find((l) => l.week_start === weekStart)?.id ?? null }
}

/**
 * The weeks New list offers: the one Plan a week opens and the next two, so a
 * week can be planned ahead. Each carries its list when one is already made,
 * which is opened rather than a second copy made.
 */
export function weeksAhead(
  today: ISODate,
  weekday: number,
  lists: { id: string; week_start: ISODate | null }[],
  count = 3,
): { weekStart: ISODate; listId: string | null }[] {
  const { weekStart: first } = weekToPlan(today, weekday, lists)
  return Array.from({ length: count }, (_, n) => {
    const weekStart = addDays(first, 7 * n)
    return { weekStart, listId: lists.find((l) => l.week_start === weekStart)?.id ?? null }
  })
}

export const dayShort = (date: ISODate) => DAY_SHORT[weekdayOf(date)]
export const dayLong = (date: ISODate) => DAY_LONG[weekdayOf(date)]
export const dayOfMonth = (date: ISODate) => toUTC(date).getUTCDate()

/** "Tue 20 Oct" */
export function shortLabel(date: ISODate): string {
  return `${dayShort(date)} ${dayOfMonth(date)} ${MONTH_SHORT[toUTC(date).getUTCMonth()]}`
}

/** "20 October" */
export function longDate(date: ISODate): string {
  return `${dayOfMonth(date)} ${MONTH_LONG[toUTC(date).getUTCMonth()]}`
}

/**
 * What an evening shows: a recipe, a meal typed in that isn't a recipe,
 * nothing yet, or Out. A meal wins over Out: putting one on an out day plans
 * it, as the server does.
 */
export type DayKind = 'planned' | 'typed' | 'open' | 'out'

export function dayKind(day: PlanDay): DayKind {
  if (day.recipe_id != null) return 'planned'
  if (day.meal_text) return 'typed'
  return day.status === 'out' ? 'out' : 'open'
}

/** The longest meal a person can type on a day; the server refuses longer. */
export const MEAL_TEXT_MAX = 120

export const isOpenEmpty = (day: PlanDay) => dayKind(day) === 'open'

/** Today when it's in the week, else the first evening still to plan. */
export function defaultDay(days: PlanDay[], today: ISODate): ISODate | null {
  if (days.length === 0) return null
  if (days.some((d) => d.date === today)) return today
  return (days.find(isOpenEmpty) ?? days[0]).date
}

/**
 * The next evening still to plan after `from`, wrapping round the week, so
 * filling a week is one tap per day. Stays on `from` when nothing is left.
 * `skip` passes over evenings the calendar says you're out.
 */
export function nextOpenDay(
  days: PlanDay[],
  from: ISODate,
  skip: (date: ISODate) => boolean = () => false,
): ISODate {
  const i = days.findIndex((d) => d.date === from)
  for (let step = 1; step < days.length; step++) {
    const day = days[(i + step) % days.length]
    if (isOpenEmpty(day) && !skip(day.date)) return day.date
  }
  return from
}

/** "August" */
export const monthLong = (date: ISODate) => MONTH_LONG[toUTC(date).getUTCMonth()]

/** One day's new meal, as `setDay` takes it. */
export type DayChange = {
  date: ISODate
  recipeId: string | null
  /** Left out, the day keeps its typed meal (a recipe replaces it). */
  mealText?: string | null
  status: PlanDay['status']
}

const hasMeal = (d: PlanDay) => d.recipe_id != null || !!d.meal_text

/**
 * Dragging the meal on `from` onto `to`: an open day takes it and `from`
 * empties, a planned day swaps meals with `from`. A typed meal moves like a
 * recipe. A meal on an Out day turns it back to open, as the server does.
 * Each day keeps its own Quick night, since that belongs to the evening.
 * Empty when nothing would move.
 */
export function moveMeal(days: PlanDay[], from: ISODate, to: ISODate): DayChange[] {
  const source = days.find((d) => d.date === from)
  const target = days.find((d) => d.date === to)
  if (!source || !hasMeal(source) || !target || from === to) return []
  if (source.recipe_id === target.recipe_id && (source.meal_text ?? null) === (target.meal_text ?? null)) return []
  const mealOf = (d: PlanDay) => ({ recipeId: d.recipe_id, mealText: d.meal_text ?? null })
  return [
    { date: to, ...mealOf(source), status: 'open' },
    hasMeal(target)
      ? { date: from, ...mealOf(target), status: 'open' }
      : { date: from, recipeId: null, mealText: null, status: source.status },
  ]
}
