import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Booking, Event } from '../api/types'
import { BookingList } from './BookingList'

const event: Event = {
  id: 'e1',
  event_code: 'KATA-1',
  name: 'Kata Live',
  venue: 'Bengaluru',
  category: 'concert',
  starts_at: '2030-01-01T18:30:00+00:00',
  ticket_price: '499.00',
  seats_total: 10,
  seats_available: 10,
}

const booking: Booking = {
  id: 'b1',
  event_id: 'e1',
  tickets: 2,
  unit_price: '499.00',
  total_price: '998.00',
  status: 'confirmed',
  booked_at: '2026-12-10T10:00:00+00:00',
  cancelled_at: null,
}

const now = new Date('2026-12-10T12:00:00+00:00')

describe('BookingList', () => {
  it('offers a cancel action for a confirmed future booking', () => {
    render(
      <BookingList
        bookings={[booking]}
        eventsById={new Map([['e1', event]])}
        onCancel={vi.fn()}
        now={now}
      />,
    )

    expect(screen.getByRole('button', { name: 'Cancel booking' })).toBeInTheDocument()
  })

  it('hides the cancel action once the booking is cancelled and explains why', () => {
    render(
      <BookingList
        bookings={[{ ...booking, status: 'cancelled' }]}
        eventsById={new Map([['e1', event]])}
        onCancel={vi.fn()}
        now={now}
      />,
    )

    expect(screen.queryByRole('button', { name: 'Cancel booking' })).not.toBeInTheDocument()
    expect(screen.getByTestId('cancel-reason')).toHaveTextContent('Already cancelled.')
  })
})
