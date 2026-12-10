import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { EventBookings } from './EventBookings'
import type { Event } from '../api/types'

const event: Event = {
  id: 'e1',
  event_code: 'KATA-1',
  name: 'Invariant Night',
  venue: 'Mysuru',
  timezone: 'Asia/Kolkata',
  category: 'concert',
  starts_at: '2026-12-20T18:30:00Z',
  ticket_price: '500.00',
  seats_total: 10,
  seats_available: 8,
}

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const bookings = [
  {
    id: 'b1',
    user_email: 'asha@example.com',
    tickets: 2,
    total_price: '1000.00',
    status: 'confirmed',
    booked_at: '2026-12-11T09:00:00Z',
    cancelled_at: null,
    cancelled_by: null,
    admitted_at: '2026-12-20T18:35:00Z',
  },
  {
    id: 'b2',
    user_email: 'ravi@example.com',
    tickets: 1,
    total_price: '500.00',
    status: 'cancelled',
    booked_at: '2026-12-10T09:00:00Z',
    cancelled_at: '2026-12-11T10:00:00Z',
    cancelled_by: 'admin@example.com',
    admitted_at: null,
  },
]

describe('the bookings panel an organiser uses', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('answers what happened to each booking in one row', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(200, bookings)))

    render(<EventBookings event={event} onClose={() => {}} />)

    expect(await screen.findByText('asha@example.com')).toBeInTheDocument()
    expect(screen.getByText('Confirmed (2)')).toBeInTheDocument()
    expect(screen.getByText('Cancelled (1)')).toBeInTheDocument()
    // Who cancelled it is the question a support conversation turns on.
    expect(screen.getByText(/by admin@example.com/)).toBeInTheDocument()
    expect(screen.queryByText(/by the customer/)).not.toBeInTheDocument()
    // And whether it was ever used.
    expect(screen.getByText('not yet')).toBeInTheDocument()
  })

  it('cancels with a reason and says what it returned', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, bookings))
      .mockResolvedValueOnce(json(200, { ...bookings[0], status: 'cancelled' }))
      .mockResolvedValueOnce(json(200, [{ ...bookings[0], status: 'cancelled', cancelled_by: 'admin@example.com' }]))
    vi.stubGlobal('fetch', fetchMock)

    render(<EventBookings event={event} onClose={() => {}} />)
    await screen.findByText('asha@example.com')

    const user = userEvent.setup()
    await user.type(screen.getByLabelText(/Reason for a cancellation/i), 'customer rang the box office')
    await user.click(screen.getByRole('button', { name: 'Cancel booking' }))

    expect(await screen.findByRole('status')).toHaveTextContent('returned 2 seat(s)')
    const [path, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit]
    expect(path).toBe('/api/admin/bookings/b1/cancel')
    expect(JSON.parse(String(init.body))).toEqual({ reason: 'customer rang the box office' })
  })

  it('will not cancel without a reason, because the log would not explain it', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(200, bookings)))

    render(<EventBookings event={event} onClose={() => {}} />)
    await screen.findByText('asha@example.com')

    expect(screen.getByRole('button', { name: 'Cancel booking' })).toBeDisabled()
  })

  it('shows a repair as repaired', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, bookings))
      .mockResolvedValueOnce(json(200, { changed: true, available: 10, before: 4 }))
    vi.stubGlobal('fetch', fetchMock)

    render(<EventBookings event={event} onClose={() => {}} />)
    await screen.findByText('asha@example.com')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Check seats' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Seats repaired: 4 available became 10.')
  })

  it('shows a healthy count as nothing to do, which is a different answer', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, bookings))
      .mockResolvedValueOnce(json(200, { changed: false, available: 8, before: 8 }))
    vi.stubGlobal('fetch', fetchMock)

    render(<EventBookings event={event} onClose={() => {}} />)
    await screen.findByText('asha@example.com')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Check seats' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'The seat count already matches the bookings: 8 available.',
    )
  })

  it('passes on the refusal in the words that say the rows disagree', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, bookings))
      .mockResolvedValueOnce(
        json(409, {
          error: {
            code: 'SEATS_DISAGREE',
            message:
              'The bookings and holds for this event account for 3 more seats than the event says it has (5). Nothing was changed.',
          },
        }),
      )
    vi.stubGlobal('fetch', fetchMock)

    render(<EventBookings event={event} onClose={() => {}} />)
    await screen.findByText('asha@example.com')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Check seats' }))

    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('account for 3 more seats than the event says it has'),
    )
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })
})
