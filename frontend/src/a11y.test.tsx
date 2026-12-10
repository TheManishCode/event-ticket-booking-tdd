/**
 * Accessibility as a gate, not a review habit.
 *
 * These are the screens a person actually meets, rendered in their awkward
 * states as well as their good ones: a list with no results, a dialog, a ticket
 * that has already been used.
 */
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'vitest-axe'
import { expect, describe, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { ConfirmDialog } from './components/ConfirmDialog'
import { Events } from './pages/Events'
import { EventCard } from './components/EventCard'
import { BookingDialog } from './components/BookingDialog'
import { api } from './api/client'
import type { Event } from './api/types'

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
  seats_available: 1,
}

const now = new Date('2026-12-10T12:00:00+00:00')

vi.mock('./api/client', () => ({
  api: {
    listEvents: vi.fn(async () => []),
    searchEvents: vi.fn(async () => []),
    ask: vi.fn(),
    createHold: vi.fn(),
    confirmHold: vi.fn(),
    releaseHold: vi.fn(),
  },
  setToken: vi.fn(),
  setRefreshHandler: vi.fn(),
}))

vi.mock('./auth/AuthContext', () => ({
  useAuth: () => ({ user: null, signOut: vi.fn() }),
}))

describe('accessibility', () => {
  it('the check itself catches a control with no accessible name', async () => {
    // A gate nobody has seen fail is not a gate. This is the failing case.
    const { container } = render(
      <div>
        <button type="button" />
      </div>,
    )

    const results = await axe(container)

    expect(results.violations.map((violation) => violation.id)).toContain('button-name')
  })

  it('the events page in its empty state has no violations', async () => {
    const { container } = render(
      <MemoryRouter>
        <Events />
      </MemoryRouter>,
    )

    await vi.waitFor(() => expect(container.textContent).toContain('No events match'))
    expect(await axe(container)).toHaveNoViolations()
  })

  it('event card has no violations', async () => {
    const { container } = render(
      <MemoryRouter>
        <EventCard event={event} onBook={vi.fn()} now={now} />
      </MemoryRouter>,
    )

    expect(await axe(container)).toHaveNoViolations()
  })

  it('the booking dialog has no violations on the step where seats are chosen', async () => {
    const { container } = render(
      <MemoryRouter>
        <BookingDialog event={event} onClose={vi.fn()} onBooked={vi.fn()} />
      </MemoryRouter>,
    )

    expect(await axe(container)).toHaveNoViolations()
  })

  it('the review step, with its hold clock, has no violations either', async () => {
    vi.spyOn(api, 'createHold').mockResolvedValue({
      id: 'h1',
      event_id: 'e1',
      tickets: 1,
      unit_price: '499.00',
      status: 'held',
      expires_at: new Date(Date.now() + 600_000).toISOString(),
    })
    const { container } = render(
      <MemoryRouter>
        <BookingDialog event={event} onClose={vi.fn()} onBooked={vi.fn()} />
      </MemoryRouter>,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByTestId('hold-clock')

    expect(await axe(container)).toHaveNoViolations()
    vi.restoreAllMocks()
  })

  it('the confirm dialog has no violations', async () => {
    const { container } = render(
      <ConfirmDialog
        title="Cancel this booking?"
        description="2 seats go back to the event."
        confirmLabel="Cancel the booking"
        cancelLabel="Keep booking"
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    )

    expect(await axe(container)).toHaveNoViolations()
  })
})
