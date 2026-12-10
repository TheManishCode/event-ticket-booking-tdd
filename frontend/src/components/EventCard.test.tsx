import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Event } from '../api/types'
import { EventCard } from './EventCard'

const baseEvent: Event = {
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

const now = new Date('2026-12-10T12:00:00+00:00')

describe('EventCard', () => {
  it('enables the Book button when seats are available', () => {
    render(<EventCard event={baseEvent} now={now} />)

    expect(screen.getByRole('button', { name: /book tickets for kata live/i })).toBeEnabled()
  })

  it('shows how few seats are left only when it is nearly gone', () => {
    render(<EventCard event={{ ...baseEvent, seats_available: 1 }} now={now} />)

    expect(screen.getByText('1 seat left')).toBeInTheDocument()
  })

  it('says seats, plural, when there is more than one', () => {
    render(<EventCard event={{ ...baseEvent, seats_available: 2 }} now={now} />)

    expect(screen.getByText('2 seats left')).toBeInTheDocument()
  })

  it('stays quiet about the seat count when the event is comfortable', () => {
    render(<EventCard event={baseEvent} now={now} />)

    expect(screen.queryByText(/seats left/)).not.toBeInTheDocument()
  })

  it('disables the Book button and explains a sold out event', () => {
    render(<EventCard event={{ ...baseEvent, seats_available: 0 }} now={now} />)

    expect(screen.getByRole('button', { name: /sold out/i })).toBeDisabled()
    expect(screen.getByTestId('seat-note')).toHaveTextContent('Sold out.')
  })
})
