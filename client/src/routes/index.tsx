import { useState } from 'react'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CalendarDays, CalendarPlus, ChefHat, ChevronRight, Clock, Sparkles, Copy, ListPlus, Loader2, Plus, MoreHorizontal, Pencil, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ActionSheet } from '@/components/BottomSheet'
import { ErrorState } from '@/components/ErrorState'
import { PageHeader } from '@/components/PageHeader'
import { useUndo } from '@/components/UndoToast'
import { CookedBadge } from '@/components/Cooked'
import { WeekCard } from '@/components/WeekCard'
import { WeekIdeas } from '@/components/WeekIdeas'
import { RecipeThumb } from '@/components/RecipeThumb'
import { RenameListSheet } from '@/components/RenameListSheet'
import { createList, useCurrentList } from '@/hooks/useAddToList'
import { apiFetch, apiJson } from '@/lib/api'
import { useSuggestionActions } from '@/hooks/useSuggestionActions'
import { useLists, usePlanSettings, useRecipes, useSuggestions } from '@/lib/queries'
import { daysBetween, shortLabel, todayISO, weekStartFor, weekToPlan, weeksAhead } from '@/lib/week'
import type { ISODate, ListSummary } from '@/lib/types'

/** What a new-list tap opens: a plain list, the week Plan a week picks, or a given week. */
type ListTarget = 'plain' | 'plan' | { weekStart: ISODate; listId: string | null }

export const Route = createFileRoute('/')({ component: HomePage })

/**
 * Home: where you land, built as a stack of sections so v2 can add more
 * without a redesign. Today: your lists, led by the current list with its
 * meals beside it ready to cook (Plan a week is the most common action, so it
 * stays above the fold, beside New list for a plain list or a week ahead), then
 * Chef's week and Chef's picks (the proactive suggestions agent). Recent activity
 * and stats slot in as further sections below.
 */
function HomePage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const showUndo = useUndo()
  const { data: lists, isLoading, error, refetch } = useLists()
  const [actionsFor, setActionsFor] = useState<ListSummary | null>(null)
  const [renaming, setRenaming] = useState<ListSummary | null>(null)
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const {
    data: planSettings,
    isPlaceholderData: settingsLoading,
    isError: settingsFailed,
  } = usePlanSettings()

  // The week runs from one shop to the next, so it starts on the most recent
  // shop day rather than on Monday. A week that already has a list opens it.
  const openList = useMutation({
    mutationFn: async (target: ListTarget) => {
      if (target === 'plain') return createList()
      const { weekStart, listId } =
        target === 'plan'
          ? weekToPlan(todayISO(), planSettings?.week_start_weekday ?? 5, visibleLists())
          : target
      return listId ? { id: listId } : createList({ week_start: weekStart })
    },
    onSuccess: (data) => {
      void queryClient.invalidateQueries({ queryKey: ['lists'] })
      void navigate({ to: '/list/$listId', params: { listId: data.id } })
    },
  })
  const visibleLists = () => (lists ?? []).filter((l) => !hidden.has(l.id))
  const [choosingNew, setChoosingNew] = useState(false)
  const pendingTarget = openList.isPending ? openList.variables : null
  const weeksReady = !!lists && !(settingsLoading && !settingsFailed)

  const duplicateList = useMutation({
    mutationFn: (listId: string) =>
      apiJson<{ id: string }>(`/api/lists/${listId}/duplicate`, { method: 'POST' }),
    onSuccess: (data) => {
      void queryClient.invalidateQueries({ queryKey: ['lists'] })
      void navigate({ to: '/list/$listId', params: { listId: data.id } })
    },
  })

  const deleteList = (list: ListSummary) => {
    setHidden((h) => new Set(h).add(list.id))
    showUndo({
      message: `Deleted ${list.name}`,
      onUndo: () =>
        setHidden((h) => {
          const next = new Set(h)
          next.delete(list.id)
          return next
        }),
      onCommit: () =>
        void apiFetch(`/api/lists/${list.id}`, { method: 'DELETE', keepalive: true }).then(() =>
          queryClient.invalidateQueries({ queryKey: ['lists'] }),
        ),
    })
  }

  const visible = lists?.filter((l) => !hidden.has(l.id))
  // The current list (the one last added to, else the newest) leads, with its
  // meals beside it; a deleted one hands over to the next while Undo shows.
  const current = useCurrentList()
  const featured = visible?.find((l) => l.id === current?.id) ?? visible?.[0]
  const others = visible?.filter((l) => l.id !== featured?.id) ?? []

  return (
    <main className="min-h-screen bg-cream text-ink">
      <div className="mx-auto max-w-page px-4 pt-3 pb-6 sm:px-6 sm:py-10">
        <PageHeader
          title="Home"
          subtitle="Plan the week, shop, cook."
        />

        <div className="mb-3 flex items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">Lists</h2>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              onClick={() => setChoosingNew(true)}
              disabled={openList.isPending}
              className="min-h-[44px] font-semibold"
            >
              {pendingTarget != null && pendingTarget !== 'plan' ? (
                <Loader2 className="animate-spin" />
              ) : (
                <Plus className="size-4" />
              )}
              New list
            </Button>
            <Button
              onClick={() => openList.mutate('plan')}
              disabled={openList.isPending || !weeksReady}
              className="min-h-[44px] font-semibold"
            >
              {pendingTarget === 'plan' ? (
                <Loader2 className="animate-spin" />
              ) : (
                <CalendarPlus className="size-4" />
              )}
              Plan a week
            </Button>
          </div>
        </div>

        {isLoading && (
          <div className="flex justify-center py-12">
            <Loader2 className="size-6 animate-spin text-ink-muted" />
          </div>
        )}

        {error && <ErrorState error={error} onRetry={() => void refetch()} />}

        {visible && visible.length === 0 && (
          <p className="flex items-center gap-3 rounded-2xl border border-dashed border-line px-4 py-5 text-sm text-ink-muted">
            <CalendarDays className="size-6 shrink-0 text-ink-faint" />
            No lists yet. Plan a week, pick a dinner for each day, and the shopping list builds
            itself. Or start a New list and add what you need.
          </p>
        )}

        {featured && (
          <CurrentList list={featured} onMore={() => setActionsFor(featured)} />
        )}

        {others.length > 0 && (
          <>
            <h3 className="mt-6 mb-3 text-sm font-semibold text-ink-muted">Other lists</h3>
            <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
              {others.map((list) => (
                <li key={list.id} className="relative">
                  <Link
                    to="/list/$listId"
                    params={{ listId: list.id }}
                    className="block rounded-2xl border border-line bg-white p-4 pr-14 shadow-sm transition-all hover:border-primary hover:shadow-md"
                  >
                    <div className="mb-1 flex items-baseline justify-between gap-3">
                      <h2 className="truncate text-lg font-semibold">{list.name}</h2>
                    </div>
                    <ListCounts list={list} />
                    <ListProgress list={list} />
                    {list.recipes.length > 0 && (
                      <p className="mt-3 line-clamp-2 text-sm text-ink-soft">
                        {list.recipes.map((r) => r.title).join(' · ')}
                      </p>
                    )}
                  </Link>
                  <MoreButton list={list} onClick={() => setActionsFor(list)} />
                </li>
              ))}
            </ul>
          </>
        )}

        <WeekIdeas className="mt-8" />
        <WeekCard className="mt-8 mb-0" />
        <ChefPicks />
      </div>

      <ActionSheet
        open={actionsFor != null}
        onOpenChange={(o) => !o && setActionsFor(null)}
        title={actionsFor?.name ?? ''}
        actions={
          actionsFor
            ? [
                {
                  label: 'Rename',
                  icon: <Pencil className="size-5 text-ink-muted" />,
                  onSelect: () => setRenaming(actionsFor),
                },
                {
                  label: 'Duplicate',
                  icon: <Copy className="size-5 text-ink-muted" />,
                  onSelect: () => duplicateList.mutate(actionsFor.id),
                },
                {
                  label: 'Delete list',
                  destructive: true,
                  icon: <Trash2 className="size-5" />,
                  onSelect: () => deleteList(actionsFor),
                },
              ]
            : []
        }
      />

      <ActionSheet
        open={choosingNew}
        onOpenChange={setChoosingNew}
        title="New list"
        message="A list to add meals and items to, or a week of dinners planned ahead."
        actions={[
          {
            label: 'Shopping list',
            icon: <ListPlus className="size-5 text-ink-muted" />,
            onSelect: () => openList.mutate('plain'),
          },
          ...(weeksReady
            ? weeksAhead(todayISO(), planSettings?.week_start_weekday ?? 5, visibleLists()).map(
                (w) => ({
                  label: weekChoice(w, planSettings?.week_start_weekday ?? 5),
                  icon: <CalendarDays className="size-5 text-ink-muted" />,
                  onSelect: () => openList.mutate(w),
                }),
              )
            : []),
        ]}
      />

      <RenameListSheet list={renaming} onClose={() => setRenaming(null)} />
    </main>
  )
}

/**
 * "This week, Sat 31 Oct", "Next week, Sat 7 Nov", then "Week of Sat 14 Nov",
 * with "Open" in front when the week already has a list.
 */
function weekChoice(w: { weekStart: ISODate; listId: string | null }, weekday: number): string {
  const ahead = daysBetween(weekStartFor(todayISO(), weekday), w.weekStart) / 7
  const date = shortLabel(w.weekStart)
  const name =
    ahead === 0 ? `this week, ${date}` : ahead === 1 ? `next week, ${date}` : `week of ${date}`
  return w.listId ? `Open ${name}` : name[0].toUpperCase() + name.slice(1)
}

function ListCounts({ list }: { list: ListSummary }) {
  return (
    <p className="text-sm text-ink-muted">
      {list.recipes.length} meal{list.recipes.length === 1 ? '' : 's'} ·{' '}
      {list.item_count - list.checked_count} to get
      {list.checked_count > 0 && ` · ${list.checked_count} got`}
    </p>
  )
}

function ListProgress({ list }: { list: ListSummary }) {
  if (list.item_count === 0) return null
  return (
    <div className="mt-3 h-1.5 w-full rounded-full bg-line">
      <div
        className="h-full rounded-full bg-primary transition-all"
        style={{ width: `${(list.checked_count / list.item_count) * 100}%` }}
      />
    </div>
  )
}

function MoreButton({ list, onClick }: { list: ListSummary; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={`More for ${list.name}`}
      onClick={onClick}
      className="absolute right-2 top-2 flex size-11 items-center justify-center rounded-full text-ink-muted hover:bg-sand hover:text-ink"
    >
      <MoreHorizontal className="size-5" />
    </button>
  )
}

/**
 * The current list and its meals as one card: the list on the left (opens
 * Plan), its meals on the right, each one tap from Cook. Stacked on a phone,
 * the list above a row of meals. Opening the app to cook or to shop starts from
 * the same place, so there is one thing to look at rather than two sections
 * that both say "this week". A cooked meal keeps its place and gets a mark, so
 * what's left is easy to see.
 */
function CurrentList({ list, onMore }: { list: ListSummary; onMore: () => void }) {
  const { data: recipes } = useRecipes()
  const details = new Map(recipes?.map((r) => [r.id, r]))

  return (
    <section
      aria-label={`Current list, ${list.name}`}
      className="overflow-hidden rounded-2xl border border-line bg-white shadow-sm lg:grid lg:grid-cols-[minmax(16rem,22rem)_1fr]"
    >
      <div className="relative border-b border-line lg:border-r lg:border-b-0">
        <Link
          to="/list/$listId"
          params={{ listId: list.id }}
          className="flex h-full flex-col p-4 pr-14 transition-colors hover:bg-cream/60"
        >
          <h3 className="mb-1 truncate text-xl font-semibold">{list.name}</h3>
          <ListCounts list={list} />
          <ListProgress list={list} />
          <span className="mt-3 flex items-center gap-0.5 text-sm font-medium text-ink-soft lg:mt-auto lg:pt-4">
            Open list
            <ChevronRight className="size-4" />
          </span>
        </Link>
        <MoreButton list={list} onClick={onMore} />
      </div>

      <div className="@container p-3 sm:p-4">
        {list.recipes.length === 0 ? (
          <Link
            to="/list/$listId"
            params={{ listId: list.id }}
            className="flex h-full min-h-[6rem] items-center justify-center rounded-xl border border-dashed border-line px-4 text-center text-sm text-ink-muted hover:border-primary hover:text-ink"
          >
            No meals on this list yet. Open it to add some, and they'll be here to cook.
          </Link>
        ) : (
          <ul
            aria-label={`Cook from ${list.name}`}
            className="no-scrollbar -mx-3 flex snap-x scroll-px-3 gap-3 overflow-x-auto px-3 pb-1 sm:-mx-4 sm:scroll-px-4 sm:px-4 @xl:mx-0 @xl:grid @xl:grid-cols-3 @xl:px-0 @3xl:grid-cols-4 @5xl:grid-cols-5"
          >
            {list.recipes.map((r) => {
              const d = details.get(r.id)
              return (
                <li key={r.id} className="w-40 shrink-0 snap-start @xl:w-auto">
                  <Link
                    to="/cook/$recipeId"
                    params={{ recipeId: r.id }}
                    search={{ list: list.id }}
                    aria-label={`Cook ${r.title}${r.cooked ? ', cooked' : ''}`}
                    className="relative block h-full overflow-hidden rounded-xl border border-line bg-white transition-all hover:border-primary hover:shadow-md"
                  >
                    <RecipeThumb src={d?.image_url} title={r.title} className="aspect-[4/3] w-full" />
                    <CookedBadge cooked={r.cooked} className="left-2 top-2" />
                    <div className="p-3">
                      <p className="line-clamp-2 min-h-[2.5rem] text-sm font-semibold leading-5">{r.title}</p>
                      <p className="mt-2 flex items-center gap-3 text-sm text-ink-muted">
                        <span className="flex items-center gap-1 font-medium text-ink">
                          <ChefHat className="size-4" />
                          Cook
                        </span>
                        {d?.total_minutes != null && (
                          <span className="flex items-center gap-1">
                            <Clock className="size-3.5" />
                            {d.total_minutes} min
                          </span>
                        )}
                      </p>
                    </div>
                  </Link>
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </section>
  )
}

/**
 * A taste of Discover: Chef's newest picks, so new ideas find you without
 * going looking. Hidden until Chef has something to show.
 */
function ChefPicks() {
  const { data } = useSuggestions()
  const { clear } = useSuggestionActions()
  const picks = data?.filter((s) => s.status === 'new').slice(0, 3) ?? []
  if (picks.length === 0) return null

  return (
    <section aria-labelledby="chef-picks" className="mt-8">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 id="chef-picks" className="flex items-center gap-2 text-lg font-semibold">
          <Sparkles className="size-4 text-[#7a5a12]" />
          Chef's picks
        </h2>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => clear(data?.filter((s) => s.status === 'new') ?? [])}
            className="min-h-[44px] rounded-full px-3 text-sm font-medium text-ink-soft hover:bg-sand hover:text-ink"
          >
            Clear
          </button>
          <Link
            to="/discover"
            className="flex min-h-[44px] items-center gap-0.5 text-sm font-medium text-ink-soft hover:text-ink"
          >
            See all
            <ChevronRight className="size-4" />
          </Link>
        </div>
      </div>
      <ul className="grid gap-2 sm:grid-cols-3">
        {picks.map((s) => (
          <li key={s.id}>
            <Link
              to="/discover"
              className="flex items-center gap-3 rounded-2xl border border-line bg-white p-2 pr-3 shadow-sm transition-all hover:border-primary hover:shadow-md"
            >
              <RecipeThumb src={s.image_url} title={s.title} className="size-16 shrink-0 rounded-xl" />
              <span className="min-w-0">
                <span className="line-clamp-1 font-semibold">{s.title}</span>
                {s.reason && <span className="line-clamp-2 text-sm text-ink-muted">{s.reason}</span>}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}
