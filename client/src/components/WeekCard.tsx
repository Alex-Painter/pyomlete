import { useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CalendarHeart, Check, Loader2, Sparkles } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { RecipeThumb } from '@/components/RecipeThumb'
import { useUndo } from '@/components/UndoToast'
import { ApiError, apiFetch, apiJson } from '@/lib/api'
import { undoChange } from '@/lib/chef'
import { useMissedWeek, useWeekPlan } from '@/lib/queries'
import type { ISODate, WeekPlan } from '@/lib/types'
import { cn } from '@/lib/utils'
import { dayLong, dayShort, longDate } from '@/lib/week'

/**
 * Chef's week: five dinners on one card, three of yours and two new ideas.
 * Every dinner starts ticked; one tap on a row leaves it out, and its evening
 * stays open. Nothing changes until Make the list, which puts the ticked
 * dinners on the list at once with Undo and never navigates on its own. Not this week hides the card and teaches Chef
 * nothing. With `offerToPlan`, and no week waiting, it offers to plan one.
 * When Chef's weekly run failed to plan a week, it says so and offers to plan
 * that week, wherever the card is.
 */
export function WeekCard({
  offerToPlan = false,
  className,
}: {
  offerToPlan?: boolean
  className?: string
}) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const showUndo = useUndo()
  const { data: week } = useWeekPlan()
  const { data: missed } = useMissedWeek()
  // The evenings left out, for the plan they were chosen on: a new plan
  // starts with every dinner ticked again.
  const [leftOut, setLeftOut] = useState<{
    planId: string
    days: ReadonlySet<ISODate>
  } | null>(null)
  const off: ReadonlySet<ISODate> =
    week && leftOut?.planId === week.id ? leftOut.days : new Set()
  const toggle = (day: ISODate) => {
    if (!week) return
    const days = new Set(off)
    if (days.has(day)) days.delete(day)
    else days.add(day)
    setLeftOut({ planId: week.id, days })
  }

  const plan = useMutation({
    mutationFn: (weekOf?: ISODate) =>
      apiJson<WeekPlan>('/api/weeks/plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(weekOf ? { week_of: weekOf } : {}),
      }),
    onSuccess: (planned) => {
      queryClient.setQueryData(['week'], planned)
      queryClient.setQueryData(['week-missed'], null)
    },
    onError: () =>
      showUndo({
        message: "Chef couldn't plan a week right now. Try again in a bit.",
      }),
  })

  const make = useMutation({
    // `days` is sent only when some are left out, so all of them is the
    // request it always was.
    mutationFn: ({ w, days }: { w: WeekPlan; days?: ISODate[] }) =>
      apiJson<{ list_id: string; name: string; undo: string }>(
        `/api/weeks/${w.id}/make`,
        days
          ? {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ days }),
            }
          : { method: 'POST' },
      ),
    onSuccess: (made, { w, days }) => {
      // Only a new idea that went on the list is still on its way.
      const ideasComing = w.meals.some(
        (m) => m.is_new && (!days || days.includes(m.day)),
      )
      queryClient.setQueryData(['week'], null)
      void queryClient.invalidateQueries({ queryKey: ['lists'] })
      void queryClient.invalidateQueries({ queryKey: ['week-ideas'] })
      showUndo({
        message: ideasComing
          ? `Made ${made.name}. New ideas join it as they're ready.`
          : `Made ${made.name}.`,
        duration: 8000,
        action: {
          label: 'Open',
          onSelect: () =>
            void navigate({
              to: '/list/$listId',
              params: { listId: made.list_id },
            }),
        },
        onUndo: () =>
          void undoChange(made.undo)
            .catch((err: unknown) =>
              showUndo({
                message:
                  err instanceof ApiError && err.status === 409
                    ? 'That list has changed since, so it was kept.'
                    : "Couldn't undo that. Try again.",
              }),
            )
            .finally(() => void queryClient.invalidateQueries()),
      })
    },
    onError: () => {
      showUndo({ message: "Couldn't make the list. Try again." })
      void queryClient.invalidateQueries({ queryKey: ['week'] })
    },
  })

  const skip = (w: WeekPlan) => {
    queryClient.setQueryData(['week'], null)
    showUndo({
      message: 'Skipped this week',
      onUndo: () => queryClient.setQueryData(['week'], w),
      onCommit: () =>
        void apiFetch(`/api/weeks/${w.id}/skip`, {
          method: 'POST',
          keepalive: true,
        }),
    })
  }

  if (!week) {
    const missedWeek = missed?.week_of
    if (!offerToPlan && !missedWeek) return null
    return (
      <section
        className={cn(
          'mb-6 flex flex-wrap items-center gap-3 rounded-2xl border border-dashed border-line px-4 py-4',
          className,
        )}
      >
        <CalendarHeart className="size-6 shrink-0 text-ink-faint" />
        <p className="min-w-0 flex-1 text-sm text-ink-muted">
          {plan.isPending
            ? 'Chef is planning your week. This takes a minute.'
            : missedWeek
              ? `Chef couldn't plan your week from ${longDate(missedWeek)} on its own.`
              : 'Let Chef plan five dinners for this week: three you love and two new ones.'}
        </p>
        <Button
          variant="outline"
          onClick={() => plan.mutate(missedWeek)}
          disabled={plan.isPending}
          className="min-h-[44px]"
        >
          {plan.isPending ? (
            <Loader2 className="animate-spin" />
          ) : (
            <Sparkles className="size-4" />
          )}
          {missedWeek ? 'Plan it now' : 'Plan my week'}
        </Button>
      </section>
    )
  }

  const chosenCount = week.meals.filter((m) => !off.has(m.day)).length

  return (
    <section
      aria-labelledby="your-week"
      className={cn(
        'mb-6 overflow-hidden rounded-2xl border border-line bg-white shadow-sm',
        className,
      )}
    >
      <div className="px-4 pt-4 pb-3">
        <h2
          id="your-week"
          className="flex items-center gap-2 text-lg font-semibold"
        >
          <Sparkles className="size-4 text-[#7a5a12]" />
          Your week from {longDate(week.week_of)}
        </h2>
        <p className="mt-1 text-sm text-ink-muted">{week.note}</p>
      </div>
      <ul className="divide-y divide-line border-y border-line">
        {week.meals.map((m) => {
          const chosen = !off.has(m.day)
          return (
            <li key={m.day}>
              <label
                className={cn(
                  'flex min-h-[60px] cursor-pointer items-center gap-3 px-4 py-2 transition-colors select-none hover:bg-sand/40 has-[:focus-visible]:bg-sand/40',
                  make.isPending && 'pointer-events-none',
                )}
              >
                <input
                  type="checkbox"
                  className="peer sr-only"
                  checked={chosen}
                  onChange={() => toggle(m.day)}
                  disabled={make.isPending}
                  aria-label={`${dayLong(m.day)}: ${m.title}`}
                />
                <span
                  aria-hidden
                  className={cn(
                    'flex size-6 shrink-0 items-center justify-center rounded-full border-2 transition-colors peer-focus-visible:ring-2 peer-focus-visible:ring-[#7a5a12]/40',
                    chosen
                      ? 'border-[#7a5a12] bg-[#7a5a12] text-white'
                      : 'border-line bg-white',
                  )}
                >
                  {chosen && <Check className="size-3.5" strokeWidth={3} />}
                </span>
                <span
                  className={cn(
                    'flex min-w-0 flex-1 items-center gap-3 transition-opacity',
                    !chosen && 'opacity-45',
                  )}
                >
                  <span className="w-9 shrink-0 text-sm font-semibold text-ink-soft">
                    {dayShort(m.day)}
                  </span>
                  <RecipeThumb
                    src={m.image_url}
                    title={m.title}
                    className="size-11 shrink-0 rounded-lg"
                  />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2">
                      <span className="line-clamp-1 font-medium">
                        {m.title}
                      </span>
                      {m.is_new && (
                        <span className="shrink-0 rounded-full bg-sand px-2 py-0.5 text-xs font-medium text-ink-soft">
                          New
                        </span>
                      )}
                    </span>
                    <span className="line-clamp-1 text-sm text-ink-muted">
                      {m.reason}
                    </span>
                  </span>
                </span>
              </label>
            </li>
          )
        })}
      </ul>
      <div className="flex flex-wrap items-center justify-end gap-2 px-4 py-3">
        {off.size > 0 && (
          <p
            className="mr-auto text-sm text-ink-muted"
            aria-live="polite"
            data-testid="week-chosen-count"
          >
            {chosenCount === 0
              ? 'Tick a dinner to make the list'
              : `${chosenCount} of ${week.meals.length} dinners`}
          </p>
        )}
        <Button
          variant="ghost"
          className="min-h-[44px]"
          onClick={() => skip(week)}
          disabled={make.isPending}
        >
          Not this week
        </Button>
        <Button
          className="min-h-[44px] font-semibold"
          onClick={() =>
            make.mutate({
              w: week,
              days:
                off.size > 0
                  ? week.meals.map((m) => m.day).filter((d) => !off.has(d))
                  : undefined,
            })
          }
          disabled={make.isPending || chosenCount === 0}
        >
          {make.isPending && <Loader2 className="animate-spin" />}
          Make the list
        </Button>
      </div>
    </section>
  )
}
