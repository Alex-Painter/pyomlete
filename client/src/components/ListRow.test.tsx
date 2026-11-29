// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { ListItem } from '@/lib/types'
import { ListRow } from './ListRow'

const item: ListItem = {
  id: 'i1',
  name: 'halloumi cheese',
  amount: 450,
  unit: 'g',
  category: 'Dairy',
  checked: false,
  sources: [],
}

afterEach(cleanup)

describe('ListRow quick delete', () => {
  it('deletes in one tap in Plan without editing or checking', () => {
    const onDelete = vi.fn()
    const onEdit = vi.fn()
    const onToggle = vi.fn()
    render(<ListRow item={item} onToggle={onToggle} onEdit={onEdit} onDelete={onDelete} />)

    fireEvent.click(screen.getByRole('button', { name: 'Delete halloumi cheese' }))

    expect(onDelete).toHaveBeenCalledTimes(1)
    expect(onEdit).not.toHaveBeenCalled()
    expect(onToggle).not.toHaveBeenCalled()
  })

  it('still edits on a tap on the rest of the row', () => {
    const onDelete = vi.fn()
    const onEdit = vi.fn()
    render(<ListRow item={item} onToggle={vi.fn()} onEdit={onEdit} onDelete={onDelete} />)

    fireEvent.click(screen.getByRole('button', { name: 'Edit halloumi cheese' }))

    expect(onEdit).toHaveBeenCalledTimes(1)
    expect(onDelete).not.toHaveBeenCalled()
  })

  it('has no bin in Shop, where rows are only checked off', () => {
    render(<ListRow item={item} onToggle={vi.fn()} />)
    expect(screen.queryByRole('button', { name: /Delete/ })).toBeNull()
  })
})
