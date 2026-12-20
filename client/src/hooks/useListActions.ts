import { useCallback, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError, apiJson } from '@/lib/api'
import {
  applyOps,
  cancelOp,
  enqueue,
  flushQueue,
  newId,
  pendingOpsFor,
  pendingRemoval,
} from '@/lib/offline'
import type { NewOp, QueuedOp } from '@/lib/offline'
import { guessCategory } from '@/lib/guessCategory'
import type { ParsedItem } from '@/lib/parseItems'
import type { DayStatus, ISODate, ListDetail, ListItem, ListSummary, PlanDay } from '@/lib/types'
import { MEAL_TEXT_MAX, dayLong, moveMeal as planMove } from '@/lib/week'
import { useUndo } from '@/components/UndoToast'

const UNDO_WINDOW_MS = 5000

/**
 * Every change to a list's items, shared by Plan and Shop.
 *
 * Changes apply to the screen at once, are queued on the phone, and are sent
 * when there's a connection (see lib/offline). Removals wait out the Undo
 * toast before they're sent at all.
 */
export function useListActions(listId: string) {
  const queryClient = useQueryClient()
  const showUndo = useUndo()
  const key = ['list', listId]

  const current = () => queryClient.getQueryData<ListDetail>(key)
  /** The list as it was before each meal removal, by the removal's op. */
  const beforeRemoval = useRef(new Map<string, ListDetail | undefined>())

  const setList = useCallback(
    (fn: (l: ListDetail) => ListDetail) =>
      queryClient.setQueryData<ListDetail>(['list', listId], (old) => (old ? fn(old) : old)),
    [queryClient, listId],
  )

  const apply = useCallback(
    (op: NewOp) => {
      const opId = enqueue(op)
      setList((l) => applyOps(l, [{ ...op, opId } as QueuedOp]))
      void flushQueue()
      return opId
    },
    [setList],
  )

  const restore = useCallback(
    (opIds: string[], previous: ListDetail | undefined) => {
      opIds.forEach(cancelOp)
      if (previous) {
        queryClient.setQueryData<ListDetail>(['list', listId], applyOps(previous, pendingOpsFor(listId)))
      }
      void queryClient.invalidateQueries({ queryKey: ['list', listId] })
    },
    [queryClient, listId],
  )

  const setChecked = useCallback(
    (item: ListItem, checked: boolean, withUndo = false) => {
      apply({ kind: 'patch', listId, itemId: item.id, updates: { checked } })
      if (withUndo) {
        showUndo({
          message: checked ? `Got ${item.name}` : `${item.name} back on the list`,
          onUndo: () =>
            apply({ kind: 'patch', listId, itemId: item.id, updates: { checked: !checked } }),
        })
      }
    },
    [apply, listId, showUndo],
  )

  const update = useCallback(
    (itemId: string, updates: Partial<ListItem>) =>
      apply({ kind: 'patch', listId, itemId, updates }),
    [apply, listId],
  )

  const addItems = useCallback(
    (parsed: ParsedItem[], categories: string[]) => {
      const existing = current()?.items ?? []
      for (const p of parsed) {
        const guess = guessCategory(p.name, categories, existing)
        const item: ListItem = {
          id: newId(),
          name: p.name,
          amount: p.amount,
          unit: p.unit,
          category: guess,
          checked: false,
          sources: [{ recipe_id: null, amount: p.amount }],
        }
        apply({ kind: 'add', listId, item })
        // The server's answer (its ingredient cache, then Haiku) wins over
        // the guess. With no signal the guess simply stays.
        apiJson<{ category: string }>('/api/categorize', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: p.name }),
        })
          .then(({ category }) => {
            const now = current()?.items.find((i) => i.id === item.id)
            if (now && now.category === guess && category !== guess) {
              apply({ kind: 'patch', listId, itemId: item.id, updates: { category } })
            }
          })
          .catch(() => {})
      }
    },
    [apply, listId],
  )

  /** Remove items now, send the delete only once Undo has had its chance. */
  const removeItems = useCallback(
    (items: ListItem[], message: string) => {
      if (items.length === 0) return
      const previous = current()
      const notBefore = Date.now() + UNDO_WINDOW_MS + 500
      const opIds = items.map((item) =>
        apply({ kind: 'delete', listId, itemId: item.id, notBefore }),
      )
      showUndo({ message, onUndo: () => restore(opIds, previous), duration: UNDO_WINDOW_MS })
    },
    [apply, listId, restore, showUndo],
  )

  const removeRecipe = useCallback(
    (recipeId: string, title: string) => {
      const previous = current()
      const opId = apply({
        kind: 'removeRecipe',
        listId,
        recipeId,
        notBefore: Date.now() + UNDO_WINDOW_MS + 500,
      })
      beforeRemoval.current.set(opId, previous)
      showUndo({
        message: `Removed ${title} and its ingredients`,
        onUndo: () => restore([opId], previous),
        duration: UNDO_WINDOW_MS,
      })
    },
    [apply, listId, restore, showUndo],
  )

  /**
   * Putting a meal back while its removal can still be undone is that Undo.
   * The server still has the meal, so adding it again would be refused and
   * the removal would go through anyway. Returns the list as it was before
   * the removal, or null if there was no removal to undo.
   */
  const undoRemoval = useCallback(
    (recipeId: string): { previous: ListDetail | undefined } | null => {
      const removal = pendingRemoval(listId, recipeId)
      if (!removal) return null
      const previous = beforeRemoval.current.get(removal.opId)
      restore([removal.opId], previous)
      return { previous }
    },
    [listId, restore],
  )

  /** Put a meal on a day, or clear it. Works offline; last write wins. */
  const setDay = useCallback(
    ({
      date,
      recipeId,
      status,
      quick,
      mealText,
    }: {
      date: ISODate
      recipeId: string | null
      status?: DayStatus
      quick?: boolean
      /** A meal typed in, not a recipe. Left out, the day keeps it unless a recipe goes on. */
      mealText?: string | null
    }) => {
      const undone = recipeId ? undoRemoval(recipeId) : null
      // The meal was taken off its days, and planning it now says where it
      // goes instead: the server never saw the removal, so clear them there.
      for (const d of undone?.previous?.days ?? []) {
        if (d.recipe_id === recipeId && d.date !== date) {
          apply({ kind: 'setDay', listId, date: d.date, recipeId: null, status: d.status })
        }
      }
      return apply({ kind: 'setDay', listId, date, recipeId, status: status ?? 'open', quick, mealText })
    },
    [apply, listId, undoRemoval],
  )

  /** Out for the evening, or back in. Keeps whatever meal the day had. */
  const markOut = useCallback(
    (day: PlanDay, out: boolean) =>
      setDay({ date: day.date, recipeId: day.recipe_id, status: out ? 'out' : 'open' }),
    [setDay],
  )

  /** A quick night, or not. Keeps the day's meal and whether it's out. */
  const markQuick = useCallback(
    (day: PlanDay, quick: boolean) =>
      setDay({ date: day.date, recipeId: day.recipe_id, status: day.status, quick }),
    [setDay],
  )

  /**
   * Take a meal off its day at once, with Undo. The meal and its items stay
   * on the list as an any-day meal, so Undo only has to put the day back.
   */
  const clearDay = useCallback(
    (day: PlanDay, title: string) => {
      setDay({ date: day.date, recipeId: null, mealText: null, status: day.status })
      showUndo({
        message: `Took ${title} off ${dayLong(day.date)}`,
        onUndo: () =>
          setDay({ date: day.date, recipeId: day.recipe_id, mealText: day.meal_text ?? null, status: day.status }),
      })
    },
    [setDay, showUndo],
  )

  /**
   * Note down a dinner that isn't a recipe ("Leftovers"). It fills the day
   * and puts nothing on the list; a recipe on the day comes off it and stays
   * on the list as an any-day meal. Blank clears the day, with Undo.
   */
  const typeMeal = useCallback(
    (day: PlanDay, text: string) => {
      const mealText = text.replace(/\s+/g, ' ').trim().slice(0, MEAL_TEXT_MAX)
      if (mealText === (day.meal_text ?? '')) return
      if (!mealText) return clearDay(day, day.meal_text ?? 'the meal')
      setDay({ date: day.date, recipeId: null, mealText, status: 'open' })
    },
    [setDay, clearDay],
  )

  /**
   * Drag a meal from one evening to another: onto an open day it moves, onto
   * a planned day the two swap. Applies at once, with Undo.
   */
  const moveMeal = useCallback(
    (days: PlanDay[], from: ISODate, to: ISODate, titleOf: (recipeId: string) => string) => {
      const changes = planMove(days, from, to)
      if (changes.length === 0) return
      const before = changes.map((c) => days.find((d) => d.date === c.date)!)
      for (const c of changes) setDay(c)
      const [moved, back] = changes
      showUndo({
        message:
          back.recipeId || back.mealText
            ? `Swapped ${dayLong(from)} and ${dayLong(to)}`
            : `Moved ${moved.recipeId ? titleOf(moved.recipeId) : moved.mealText} to ${dayLong(to)}`,
        onUndo: () => {
          for (const d of before)
            setDay({ date: d.date, recipeId: d.recipe_id, mealText: d.meal_text ?? null, status: d.status })
        },
      })
    },
    [setDay, showUndo],
  )

  /**
   * Mark a meal cooked, or not. Works offline; last write wins. Nothing else
   * on the list moves or hides because of it.
   */
  const setCooked = useCallback(
    (recipeId: string, cooked: boolean) => {
      apply({ kind: 'setCooked', listId, recipeId, cooked })
      // Home's copy too, so Cook from your list shows it with no signal.
      queryClient.setQueryData<ListSummary[]>(['lists'], (lists) =>
        lists?.map((l) =>
          l.id !== listId
            ? l
            : { ...l, recipes: l.recipes.map((r) => (r.id === recipeId ? { ...r, cooked } : r)) },
        ),
      )
    },
    [apply, listId, queryClient],
  )

  /** Put a meal and its ingredients on a plain list. Needs signal. */
  const addRecipe = useCallback(
    async (recipeId: string, title: string) => {
      if (undoRemoval(recipeId)) {
        showUndo({ message: `Added ${title}`, onUndo: () => removeRecipe(recipeId, title) })
        return
      }
      try {
        await apiJson(`/api/lists/${listId}/recipes`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ recipe_id: recipeId }),
        })
      } catch (err) {
        // A 400 means it's already on the list, which is what was asked for.
        if (!(err instanceof ApiError && err.status === 400)) {
          showUndo({ message: `Couldn't add ${title}. Check your connection.` })
          return
        }
      }
      await queryClient.invalidateQueries({ queryKey: ['list', listId] })
      void queryClient.invalidateQueries({ queryKey: ['lists'] })
      showUndo({ message: `Added ${title}`, onUndo: () => removeRecipe(recipeId, title) })
    },
    [queryClient, listId, showUndo, removeRecipe, undoRemoval],
  )

  /** Put one aisle's items in this order. Works offline, like every list change. */
  const reorder = useCallback(
    (category: string, itemIds: string[]) => apply({ kind: 'reorder', listId, category, itemIds }),
    [apply, listId],
  )

  /**
   * An item dragged into another aisle: it takes that aisle and lands where it
   * was dropped. Applies at once, with Undo, which puts it back in its old
   * aisle and place.
   */
  const moveToCategory = useCallback(
    (item: ListItem, category: string, orderInCategory: string[]) => {
      const before = current()?.items ?? []
      const from = item.category
      const fromOrder = before.filter((i) => i.category === from).map((i) => i.id)
      apply({ kind: 'patch', listId, itemId: item.id, updates: { category } })
      apply({ kind: 'reorder', listId, category, itemIds: orderInCategory })
      showUndo({
        message: `Moved ${item.name} to ${category}`,
        onUndo: () => {
          apply({ kind: 'patch', listId, itemId: item.id, updates: { category: from } })
          apply({ kind: 'reorder', listId, category: from, itemIds: fromOrder })
        },
      })
    },
    [apply, listId, showUndo],
  )

  return {
    setChecked,
    update,
    addItems,
    removeItems,
    removeRecipe,
    addRecipe,
    setDay,
    markOut,
    markQuick,
    clearDay,
    typeMeal,
    moveMeal,
    setCooked,
    reorder,
    moveToCategory,
  }
}
