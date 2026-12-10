import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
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

function Where() {
  const location = useLocation()
  return <p data-testid="where">{location.search}</p>
}

function renderAt(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route
          path="/"
          element={
            <>
              <Events />
              <Where />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  )
}

describe('filters live in the URL', () => {
  beforeEach(() => {
    listEvents.mockResolvedValue([event])
    searchEvents.mockResolvedValue([event])
  })
  afterEach(() => vi.clearAllMocks())

  it('reads a search from the URL so a shared link opens the same view', async () => {
    renderAt('/?q=kata')

    await waitFor(() => expect(searchEvents).toHaveBeenCalledWith({ name: 'kata' }))
    expect(screen.getByLabelText(/search events by name/i)).toHaveValue('kata')
  })

  it('writes the search into the URL as it is typed', async () => {
    const user = userEvent.setup()
    renderAt('/')
    await screen.findByText('Kata Live')

    await user.type(screen.getByLabelText(/search events by name/i), 'kata')

    await waitFor(() => expect(screen.getByTestId('where').textContent).toContain('q=kata'))
  })

  it('writes an applied filter into the URL and removes it when cleared', async () => {
    const user = userEvent.setup()
    renderAt('/')
    await screen.findByText('Kata Live')

    await user.click(screen.getByRole('button', { name: /filters/i }))
    await user.selectOptions(screen.getByLabelText(/category/i), 'concert')

    await waitFor(() => expect(screen.getByTestId('where').textContent).toContain('category=concert'))

    await user.click(screen.getByRole('button', { name: /concert ×/ }))

    await waitFor(() => expect(screen.getByTestId('where').textContent).not.toContain('category=concert'))
  })
})
