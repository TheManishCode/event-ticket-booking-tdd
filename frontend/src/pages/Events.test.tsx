import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Event } from '../api/types'
import { Events } from './Events'

const listEvents = vi.fn()
const searchEvents = vi.fn()

vi.mock('../api/client', () => ({
  api: {
    listEvents: (...args: unknown[]) => listEvents(...args),
    searchEvents: (...args: unknown[]) => searchEvents(...args),
    ask: vi.fn(),
    book: vi.fn(),
  },
}))

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({ user: null, signOut: vi.fn() }),
}))

const event: Event = {
  id: 'e1',
  event_code: 'KATA-1',
  name: 'Kata Live',
  venue: 'Bengaluru',
  timezone: 'Asia/Kolkata',
  category: 'concert',
  starts_at: '2030-01-01T18:30:00+00:00',
  ticket_price: '499.00',
  seats_total: 10,
  seats_available: 10,
}

function renderEvents() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Events />
    </MemoryRouter>,
  )
}

describe('Events search', () => {
  beforeEach(() => {
    listEvents.mockResolvedValue([event])
    searchEvents.mockResolvedValue([event])
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('waits for a pause in typing before it searches', async () => {
    const user = userEvent.setup()
    renderEvents()
    await screen.findByText('Kata Live')

    await user.type(screen.getByLabelText(/search events by name/i), 'kata')

    // Nothing has been asked of the server yet: one request per keystroke is
    // four requests where one will do.
    expect(searchEvents).not.toHaveBeenCalled()

    await waitFor(() => expect(searchEvents).toHaveBeenCalledTimes(1), { timeout: 2000 })
    expect(searchEvents).toHaveBeenCalledWith({ name: 'kata' })
  })

  it('keeps the result count visible while it searches', async () => {
    const user = userEvent.setup()
    renderEvents()
    await screen.findByText('Kata Live')

    await user.type(screen.getByLabelText(/search events by name/i), 'kata')

    expect(screen.getByText(/1 event/)).toBeInTheDocument()
  })
})

describe('the events page asks once', () => {
  it('does not refetch in a loop after the first load', async () => {
    listEvents.mockResolvedValue([event])
    searchEvents.mockResolvedValue([event])
    renderEvents()

    await screen.findByText('Kata Live')
    await new Promise((resolve) => setTimeout(resolve, 600))

    expect(listEvents).toHaveBeenCalledTimes(1)
    expect(searchEvents).not.toHaveBeenCalled()
  })
})
