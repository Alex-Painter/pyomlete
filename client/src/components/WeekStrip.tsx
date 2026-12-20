import { useDraggable, useDroppable } from '@dnd-kit/core'
import { useCallback } from 'react'
import { CalendarX, Moon, NotebookPen } from 'lucide-react'
import { RecipeThumb } from '@/components/RecipeThumb'
import { dayKind, dayLong, dayOfMonth, dayShort, longDate } from '@/lib/week'
import type { DayKind } from '@/lib/week'
import { isBusyEvening } from '@/lib/calendarDays'
import type { Evening } from '@/lib/calendarDays'
import type { ISODate, PlanDay, RecipeSummary } from '@/lib/types'
import { cn } from '@/lib/utils'

type Variant = 'strip' | 'columns'

type StripProps = {
  days: PlanDay[]
  selected: ISODate
  today: ISODate
  recipes: Map<string, RecipeSummary>
  onSelect: (date: ISODate) => void
  /** What the calendar says about each evening, when one is connected. */
  evenings?: Map<ISODate, Evening>
}

/** How a day shows: its own state, or busy when it's open and the calendar says you're out. */
type Shown = DayKind | 'busy'

function shownKind(day: PlanDay, evening: Evening | undefined): Shown {
  const kind = dayKind(day)
  return kind === 'open' && isBusyEvening(evening) ? 'busy' : kind
}

function describe(
  day: PlanDay,
  recipe: RecipeSummary | undefined,
  today: ISODate,
  evening: Evening | undefined,
): string {
  const when = `${day.date === today ? 'Today, ' : ''}${dayLong(day.date)} ${longDate(day.date)}`
  const what: Record<DayKind, string> = {
    planned: recipe?.title ?? 'meal planned',
    typed: day.meal_text ?? 'meal planned',
    open: 'nothing planned',
    out: 'out',
  }
  const calendar = evening && evening.kind !== 'free' && dayKind(day) !== 'out' ? `, calendar: ${evening.reason}` : ''
  return `${when}, ${what[dayKind(day)]}${calendar}`
}

/**
 * The week at a glance: one button per evening. On a phone it's a compact
 * strip pinned under the header; at 1024px and wider the same days become
 * columns showing each meal. A library meal dragged onto a day plans it, and
 * a day's meal dragged onto another day moves there or swaps (`useDayDrag`).
 */
export function WeekStrip({
  variant,
  ...props
}: StripProps & { variant: Variant }) {
  if (variant === 'columns') {
    return (
      <ol aria-label="This week" className="grid grid-cols-7 gap-2">
        {props.days.map((day) => (
          <li key={day.date}>
            <DayColumn day={day} {...props} />
          </li>
        ))}
      </ol>
    )
  }
  return (
    <ol aria-label="This week" className="grid grid-cols-7 gap-1">
      {props.days.map((day) => (
        <li key={day.date}>
          <StripDay day={day} {...props} />
        </li>
      ))}
    </ol>
  )
}

/**
 * Every day takes a dropped meal, and a planned day's meal can be picked up:
 * dropped on an open day it moves there, on a planned day the two swap. A
 * mouse picks it up after moving a few pixels, a finger after a short hold,
 * so a tap still selects the day and the page still scrolls.
 */
function useDayDrag(day: PlanDay, variant: Variant) {
  const hasMeal = day.recipe_id != null || !!day.meal_text
  // Both variants are mounted, one hidden by CSS, so each needs its own ids.
  const drop = useDroppable({
    id: `${variant}:day:${day.date}`,
    data: { date: day.date },
  })
  const drag = useDraggable({
    id: `${variant}:meal:${day.date}`,
    data: { date: day.date, recipeId: day.recipe_id, mealText: day.meal_text },
    disabled: !hasMeal,
  })
  const { setNodeRef: setDrop } = drop
  const { setNodeRef: setDrag } = drag
  const ref = useCallback(
    (node: HTMLElement | null) => {
      setDrop(node)
      setDrag(node)
    },
    [setDrop, setDrag],
  )
  return {
    ref,
    listeners: hasMeal ? drag.listeners : {},
    isOver: drop.isOver && !drag.isDragging,
    isDragging: drag.isDragging,
  }
}

function StripDay({
  day,
  selected,
  today,
  recipes,
  onSelect,
  evenings,
}: StripProps & { day: PlanDay }) {
  const { ref, listeners, isOver, isDragging } = useDayDrag(day, 'strip')
  const isSelected = day.date === selected
  return (
    <button
      ref={ref}
      type="button"
      {...listeners}
      aria-pressed={isSelected}
      aria-label={describe(
        day,
        recipes.get(day.recipe_id ?? ''),
        today,
        evenings?.get(day.date),
      )}
      onClick={() => onSelect(day.date)}
      className={cn(
        'touch-row flex min-h-[60px] w-full flex-col items-center justify-center gap-0.5 rounded-xl border-2 border-transparent py-1 transition-colors hover:bg-sand',
        isSelected && 'border-primary bg-white shadow-sm hover:bg-white',
        isOver && 'border-primary bg-[#fdf6e3]',
        isDragging && 'opacity-40',
      )}
    >
      <span
        className={cn(
          'text-[11px] leading-none text-ink-muted',
          day.date === today && 'font-bold text-ink',
        )}
      >
        {day.date === today ? 'Today' : dayShort(day.date)}
      </span>
      <span className="text-base font-semibold leading-tight">
        {dayOfMonth(day.date)}
      </span>
      <DayIndicator kind={shownKind(day, evenings?.get(day.date))} />
    </button>
  )
}

function DayIndicator({ kind }: { kind: Shown }) {
  switch (kind) {
    case 'planned':
    case 'typed':
      return <span aria-hidden className="size-2 rounded-full bg-[#b7860b]" />
    case 'open':
      return <span aria-hidden className="size-2 rounded-full border border-ink-muted" />
    case 'out':
      return <Moon aria-hidden className="size-3 text-ink-muted" />
    case 'busy':
      return <CalendarX aria-hidden className="size-3 text-ink-muted" />
  }
}

function DayColumn({
  day,
  selected,
  today,
  recipes,
  onSelect,
  evenings,
}: StripProps & { day: PlanDay }) {
  const { ref, listeners, isOver, isDragging } = useDayDrag(day, 'columns')
  const evening = evenings?.get(day.date)
  const kind = shownKind(day, evening)
  const recipe = day.recipe_id ? recipes.get(day.recipe_id) : undefined
  const isSelected = day.date === selected
  return (
    <button
      ref={ref}
      type="button"
      {...listeners}
      aria-pressed={isSelected}
      aria-label={describe(day, recipe, today, evening)}
      onClick={() => onSelect(day.date)}
      className={cn(
        'touch-row flex h-full min-h-[150px] w-full flex-col overflow-hidden rounded-2xl border-2 border-line bg-white text-left shadow-sm transition-colors hover:border-ink-faint',
        isSelected && 'border-primary hover:border-primary',
        isOver && 'border-primary bg-[#fdf6e3]',
        isDragging && 'opacity-40',
        (kind === 'planned' || kind === 'typed') && 'cursor-grab',
      )}
    >
      <span className="flex items-baseline justify-between gap-1 px-2 pb-1 pt-2">
        <span className={cn('text-xs text-ink-muted', day.date === today && 'font-bold text-ink')}>
          {day.date === today ? 'Today' : dayShort(day.date)}
        </span>
        <span className="text-base font-semibold">{dayOfMonth(day.date)}</span>
      </span>
      {kind === 'planned' && (
        <>
          <RecipeThumb
            src={recipe?.image_url}
            title={recipe?.title ?? ''}
            className="aspect-[4/3] w-full"
          />
          {/* Padding sits outside the clamp: a clamped box clips at its padding
              edge, so padding inside it shows the top of a fourth line. */}
          <span className="px-2 py-1.5">
            <span className="line-clamp-3 text-xs font-medium leading-snug">
              {recipe?.title ?? 'Meal'}
            </span>
          </span>
        </>
      )}
      {kind === 'typed' && (
        // Laid out like a recipe, with a plain tile where its photo would be.
        <>
          <span className="flex aspect-[4/3] w-full items-center justify-center bg-cream">
            <NotebookPen aria-hidden className="size-5 text-ink-muted" />
          </span>
          <span className="px-2 py-1.5">
            <span className="line-clamp-3 break-words text-xs font-medium leading-snug">{day.meal_text}</span>
          </span>
        </>
      )}
      {kind === 'open' && (
        <span className="mx-2 mb-2 flex flex-1 items-center justify-center rounded-xl border border-dashed border-line text-xs text-ink-muted">
          Open
        </span>
      )}
      {kind === 'out' && (
        <span className="mx-2 mb-2 flex flex-1 flex-col items-center justify-center gap-1 rounded-xl bg-cream text-xs text-ink-muted">
          <Moon aria-hidden className="size-4" />
          Out
        </span>
      )}
      {kind === 'busy' && evening && evening.kind !== 'free' && (
        <span className="mx-2 mb-2 flex flex-1 flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-line px-1 text-center text-xs text-ink-muted">
          <CalendarX aria-hidden className="size-4" />
          {evening.reason}
        </span>
      )}
    </button>
  )
}
