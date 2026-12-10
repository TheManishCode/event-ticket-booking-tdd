import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Booking, Event } from '../api/types'
import { api } from '../api/client'
import { BookingList } from './BookingList'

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

describe('cancelling asks first', () => {
  it('does not cancel until the confirmation is accepted', async () => {
    const onCancel = vi.fn()
    render(
      <BookingList
        bookings={[booking]}
        eventsById={new Map([['e1', event]])}
        onCancel={onCancel}
        now={now}
      />,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Cancel booking' }))
    expect(onCancel).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog', { name: /cancel this booking/i })).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Keep booking' }))
    expect(onCancel).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('cancels once the confirmation is accepted, and says what it returns', async () => {
    const onCancel = vi.fn()
    render(
      <BookingList
        bookings={[booking]}
        eventsById={new Map([['e1', event]])}
        onCancel={onCancel}
        now={now}
      />,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Cancel booking' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('2 seats go back')

    await userEvent.click(screen.getByRole('button', { name: 'Cancel the booking' }))

    expect(onCancel).toHaveBeenCalledWith(booking)
  })
})

describe('the admission link when the clipboard refuses', () => {
  it('shows the link so it can still be copied by hand', async () => {
    const writeText = vi.fn().mockRejectedValue(new Error('not allowed'))
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    vi.spyOn(api, 'issueTicketLink').mockResolvedValue({ token: 'tok-123', expires_at: '2030-01-01T00:00:00Z' })

    render(
      <BookingList
        bookings={[booking]}
        eventsById={new Map([['e1', event]])}
        onCancel={vi.fn()}
        now={now}
      />,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Copy admission link' }))

    const field = await screen.findByLabelText(/admission link/i)
    expect(field).toHaveValue(`${window.location.origin}/tickets/tok-123`)
  })
})
