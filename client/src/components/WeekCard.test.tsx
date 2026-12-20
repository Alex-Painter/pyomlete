// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { UndoProvider } from '@/components/UndoToast'
import type { WeekPlan } from '@/lib/types'
import { WeekCard } from './WeekCard'

vi.mock('@tanstack/react-router', () => ({ useNavigate: () => vi.fn() }))

const meal = (day: string, title: string) => ({
  day,
  title,
  reason: 'Because',
  recipe_id: `r-${title}`,
  is_new: false,
  image_url: null,
  source_url: null,
})

const plan: WeekPlan = {
  id: 'W',
  week_of: '2026-11-29',
  note: 'A good week',
  meals: [
    meal('2026-11-29', 'Tagine'),
    meal('2026-11-30', 'Pasta'),
    meal('2026-12-01', 'Dal'),
  ],
} as WeekPlan

let current: WeekPlan | null = plan
let missed: { week_of: string } | null = null
vi.mock('@/lib/queries', () => ({
  useWeekPlan: () => ({ data: current }),
  useMissedWeek: () => ({ data: missed }),
}))

const fetchMock = vi.fn<typeof fetch>()
const isChecked = (el: HTMLElement) => (el as HTMLInputElement).checked

function renderCard() {
  const queryClient = new QueryClient()
  return render(
    <QueryClientProvider client={queryClient}>
      <UndoProvider>
        <WeekCard />
      </UndoProvider>
    </QueryClientProvider>,
  )
}

const makeCall = () =>
  fetchMock.mock.calls.find(([url]) =>
    String(url).endsWith('/api/weeks/W/make'),
  )

describe('WeekCard', () => {
  beforeEach(() => {
    current = plan
    fetchMock.mockReset()
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ list_id: 'L', name: 'Week of 29 Nov', undo: 'U' }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('starts with every dinner ticked and makes the list from all of them', async () => {
    renderCard()
    for (const box of screen.getAllByRole('checkbox'))
      expect(isChecked(box)).toBe(true)
    expect(screen.queryByTestId('week-chosen-count')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Make the list' }))
    await waitFor(() => expect(makeCall()).toBeDefined())
    // All of them is the request it always was: no body.
    expect(makeCall()![1]?.body).toBeUndefined()
  })

  it('one tap leaves a dinner out, and only the ticked ones are sent', async () => {
    renderCard()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Monday: Pasta' }))
    expect(
      isChecked(screen.getByRole('checkbox', { name: 'Monday: Pasta' })),
    ).toBe(false)
    expect(screen.getByTestId('week-chosen-count').textContent).toBe(
      '2 of 3 dinners',
    )
    fireEvent.click(screen.getByRole('button', { name: 'Make the list' }))
    await waitFor(() => expect(makeCall()).toBeDefined())
    expect(JSON.parse(String(makeCall()![1]?.body))).toEqual({
      days: ['2026-11-29', '2026-12-01'],
    })
  })

  it('a second tap puts it back', () => {
    renderCard()
    const pasta = () => screen.getByRole('checkbox', { name: 'Monday: Pasta' })
    fireEvent.click(pasta())
    fireEvent.click(pasta())
    expect(isChecked(pasta())).toBe(true)
    expect(screen.queryByTestId('week-chosen-count')).toBeNull()
  })

  it('with nothing ticked there is no list to make', () => {
    renderCard()
    for (const box of screen.getAllByRole('checkbox')) fireEvent.click(box)
    expect(
      screen
        .getByRole('button', { name: 'Make the list' })
        .hasAttribute('disabled'),
    ).toBe(true)
    expect(screen.getByTestId('week-chosen-count').textContent).toBe(
      'Tick a dinner to make the list',
    )
  })

  it('a new plan starts with every dinner ticked again', () => {
    const { rerender } = renderCard()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Monday: Pasta' }))
    current = { ...plan, id: 'W2' }
    rerender(
      <QueryClientProvider client={new QueryClient()}>
        <UndoProvider>
          <WeekCard />
        </UndoProvider>
      </QueryClientProvider>,
    )
    for (const box of screen.getAllByRole('checkbox'))
      expect(isChecked(box)).toBe(true)
  })

  it('a week the weekly run missed says so and plans that week', async () => {
    current = null
    missed = { week_of: '2026-12-26' }
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ ...plan, id: 'W3' }), { status: 200 }),
    )
    renderCard()
    expect(
      screen.getByText(/Chef couldn't plan your week from .* on its own\./),
    ).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Plan it now' }))
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([url]) =>
        String(url).endsWith('/api/weeks/plan'),
      )
      expect(JSON.parse(String(call?.[1]?.body))).toEqual({
        week_of: '2026-12-26',
      })
    })
    missed = null
    current = plan
  })
})
