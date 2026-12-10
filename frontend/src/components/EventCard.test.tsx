import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Event } from '../api/types'
import { EventCard } from './EventCard'

const baseEvent: Event = {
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

const now = new Date('2026-12-10T12:00:00+00:00')

describe('EventCard', () => {
  it('enables the Book button when seats are available', () => {
    render(<EventCard event={baseEvent} now={now} />)

    expect(screen.getByRole('button', { name: 'Book' })).toBeEnabled()
  })

  it('disables the Book button and explains a sold out event', () => {
    render(<EventCard event={{ ...baseEvent, seats_available: 0 }} now={now} />)

    expect(screen.getByRole('button', { name: 'Book' })).toBeDisabled()
    expect(screen.getByTestId('seat-note')).toHaveTextContent('Sold out.')
  })
})
