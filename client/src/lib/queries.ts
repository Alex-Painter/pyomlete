import { useMemo } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, apiJson } from '@/lib/api'
import { classifyWeek, weekRange } from '@/lib/calendarDays'
import type { BusyBlock, Evening } from '@/lib/calendarDays'
import { fetchListWithPending } from '@/lib/offline'
import type {
  CalendarStatus,
  CategoryConfig,
  ISODate,
  PlanDay,
  ListSummary,
  PlanSettings,
  Preference,
  RecipeDetail,
  RecipeSummary,
  Suggestion,
  WeekIdea,
  WeekPlan,
  WeeklyPlanSettings,
} from '@/lib/types'

export function useLists() {
  return useQuery({
    queryKey: ['lists'],
    queryFn: () => apiJson<ListSummary[]>('/api/lists/'),
  })
}

/**
 * One list, as the phone last saw it plus any changes still waiting to sync.
 * `networkMode: 'always'` so a phone with no signal still runs the query and
 * falls back to its saved copy instead of sitting in a paused state.
 */
export function useList(listId: string, { enabled = true } = {}) {
  return useQuery({
    queryKey: ['list', listId],
    queryFn: () => fetchListWithPending(listId),
    networkMode: 'always',
    enabled,
  })
}

export function useCategories() {
  return useQuery({
    queryKey: ['categories'],
    queryFn: () => apiJson<CategoryConfig[]>('/api/settings/categories'),
    select: (cats) => [...cats].sort((a, b) => a.order - b.order),
  })
}

type WeekFields = 'ingredient_names' | 'cuisine' | 'last_planned_on' | 'tags'
// A server from before week plans leaves these out.
type RecipeRow = Omit<RecipeSummary, WeekFields> &
  Partial<Pick<RecipeSummary, WeekFields>>

export function useRecipes() {
  return useQuery({
    queryKey: ['recipes'],
    queryFn: async () =>
      (await apiJson<RecipeRow[]>('/api/recipes/')).map(
        (r): RecipeSummary => ({
          ...r,
          ingredient_names: r.ingredient_names ?? [],
          cuisine: r.cuisine ?? null,
          last_planned_on: r.last_planned_on ?? null,
          tags: r.tags ?? null,
        }),
      ),
  })
}

const DEFAULT_PLAN_SETTINGS: PlanSettings = {
  week_start_weekday: 5,
  variety_days: 3,
}

/** Which weekday a week starts on. Falls back to Saturday when unreachable. */
export function usePlanSettings() {
  return useQuery({
    queryKey: ['settings', 'plan'],
    queryFn: () => apiJson<PlanSettings>('/api/settings/plan'),
    placeholderData: DEFAULT_PLAN_SETTINGS,
    staleTime: 60 * 60 * 1000,
  })
}

export function useWeeklyPlanSettings() {
  return useQuery({
    queryKey: ['settings', 'weekly-plan'],
    queryFn: () => apiJson<WeeklyPlanSettings>('/api/settings/weekly-plan'),
  })
}

export function useRecipe(recipeId: string, { enabled = true } = {}) {
  return useQuery({
    queryKey: ['recipe', recipeId],
    queryFn: () => apiJson<RecipeDetail>(`/api/recipes/${recipeId}`),
    enabled,
  })
}

export function useUnits() {
  return useQuery({
    queryKey: ['units'],
    queryFn: () => apiJson<string[]>('/api/units'),
  })
}

export function useSuggestions() {
  return useQuery({
    queryKey: ['suggestions'],
    queryFn: () => apiJson<Suggestion[]>('/api/suggestions/'),
    // A saved card turns into a recipe in the background; keep looking until
    // every one has landed.
    refetchInterval: (query) =>
      query.state.data?.some((s) => s.status === 'saving') ? 3000 : false,
  })
}

/** What Chef knows: told preferences first, then what it noticed. */
export function usePreferences() {
  return useQuery({
    queryKey: ['preferences'],
    queryFn: () => apiJson<Preference[]>('/api/preferences'),
  })
}

/** The week Chef proposes, while it waits for Make the list; null when there isn't one. */
export function useWeekPlan() {
  return useQuery({
    queryKey: ['week'],
    queryFn: () => apiJson<WeekPlan | null>('/api/weeks/current'),
  })
}

/**
 * A made week's new ideas still saving or failed. Keeps looking while one
 * saves, and fetches the lists again when one lands on its list.
 */
export function useWeekIdeas() {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: ['week-ideas'],
    queryFn: async () => {
      const before = queryClient.getQueryData<WeekIdea[]>(['week-ideas']) ?? []
      const ideas = await apiJson<WeekIdea[]>('/api/weeks/ideas')
      const still = new Set(ideas.map((i) => i.id))
      for (const landed of before.filter(
        (i) => i.status === 'saving' && !still.has(i.id),
      )) {
        void queryClient.invalidateQueries({
          queryKey: ['list', landed.list_id],
        })
        void queryClient.invalidateQueries({ queryKey: ['lists'] })
      }
      return ideas
    },
    refetchInterval: (query) =>
      query.state.data?.some((i) => i.status === 'saving') ? 3000 : false,
  })
}

/** The week Chef's weekly run failed to plan, while it has no plan; null otherwise. */
export function useMissedWeek() {
  return useQuery({
    queryKey: ['week-missed'],
    queryFn: () => apiJson<{ week_of: ISODate } | null>('/api/weeks/missed'),
  })
}

export function useCalendar() {
  return useQuery({
    queryKey: ['calendar'],
    queryFn: () => apiJson<CalendarStatus>('/api/calendar'),
    staleTime: 5 * 60 * 1000,
  })
}

/**
 * What the calendar says about each evening of a week, or an empty map with
 * no calendar connected, offline, or when Google wants a reconnect (which
 * Settings shows). Read live each time, never written to the list.
 */
export function useEvenings(days: PlanDay[]): Map<ISODate, Evening> {
  const { data: calendar } = useCalendar()
  const range = weekRange(days)
  const enabled = !!calendar?.connected && range != null
  const { data: busy } = useQuery({
    queryKey: ['calendar', 'busy', range?.start, range?.end],
    queryFn: () =>
      apiJson<{ busy: BusyBlock[] }>(
        `/api/calendar/busy?${new URLSearchParams(range!)}`,
      ).then((r) => r.busy),
    enabled,
    staleTime: 10 * 60 * 1000,
    retry: (count, error) => !(error instanceof ApiError) && count < 2,
  })
  return useMemo(
    () =>
      calendar && busy
        ? classifyWeek(busy, days, {
            start: calendar.dinner_start,
            end: calendar.dinner_end,
          })
        : new Map(),
    [calendar, busy, days],
  )
}
