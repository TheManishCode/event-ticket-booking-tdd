import { describe, expect, it } from 'vitest'
import type { Booking, Event } from '../api/types'
import {
  canBook,
  canCancel,
  clampTickets,
  formatDateTime,
  fromZonedInput,
  toZonedInput,
} from './rules'

const event = (overrides: Partial<Event> = {}): Event => ({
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
  ...overrides,
})

const booking = (overrides: Partial<Booking> = {}): Booking => ({
  id: 'b1',
  event_id: 'e1',
  tickets: 2,
  unit_price: '499.00',
  total_price: '998.00',
  status: 'confirmed',
  booked_at: '2026-12-10T10:00:00+00:00',
  cancelled_at: null,
  ...overrides,
})

const now = new Date('2026-12-10T12:00:00+00:00')

describe('canBook', () => {
  it('allows booking when seats remain and the event is in the future', () => {
    expect(canBook(event(), now)).toEqual({ allowed: true, reason: '10 seat(s) available.' })
  })

  it('refuses a sold out event and says why', () => {
    expect(canBook(event({ seats_available: 0 }), now)).toEqual({ allowed: false, reason: 'Sold out.' })
  })

  it('refuses an event that already started', () => {
    expect(canBook(event({ starts_at: '2026-12-09T18:30:00+00:00' }), now).reason).toBe(
      'This event has already started.',
    )
  })
})

describe('canCancel', () => {
  it('allows cancelling a confirmed booking before the event', () => {
    expect(canCancel(booking(), event(), now).allowed).toBe(true)
  })

  it('refuses a booking that is already cancelled', () => {
    expect(canCancel(booking({ status: 'cancelled' }), event(), now).reason).toBe('Already cancelled.')
  })

  it('refuses cancellation once the event has started', () => {
    expect(canCancel(booking(), event({ starts_at: '2026-12-01T10:00:00+00:00' }), now).reason).toBe(
      'This event has already started.',
    )
  })
})

describe('clampTickets', () => {
  it('keeps the request between one and the seats available', () => {
    expect(clampTickets(0, 5)).toBe(1)
    expect(clampTickets(9, 5)).toBe(5)
    expect(clampTickets(3, 5)).toBe(3)
    expect(clampTickets(50, 100)).toBe(20)
  })
})

describe('formatDateTime', () => {
  it('shows the venue time and names the zone, whatever zone the viewer is in', () => {
    // 19:30 in India is 14:00 UTC; a reviewer on a UTC machine used to read 2:00 pm
    // with nothing saying the venue's clock said 7:30 pm.
    expect(formatDateTime('2026-12-13T14:00:00Z')).toBe('13 Dec 2026, 7:30 pm IST')
  })

  it('returns the value unchanged when it is not a date', () => {
    expect(formatDateTime('not a date')).toBe('not a date')
  })
})

describe('the event zone', () => {
  it('renders an instant in the zone the event named', () => {
    expect(formatDateTime('2026-12-13T14:00:00Z', 'Europe/London')).toBe('13 Dec 2026, 2:00 pm GMT')
    expect(formatDateTime('2026-12-13T14:00:00Z', 'Asia/Kolkata')).toBe('13 Dec 2026, 7:30 pm IST')
  })

  it('round-trips a wall clock through the zone it was typed in', () => {
    for (const zone of ['Asia/Kolkata', 'Europe/London', 'America/New_York']) {
      const typed = '2027-03-01T19:30'
      expect(toZonedInput(fromZonedInput(typed, zone), zone)).toBe(typed)
    }
  })

  it('reads a wall clock as the zone it was typed in, not as the browser zone', () => {
    expect(fromZonedInput('2027-03-01T19:30', 'Asia/Kolkata')).toBe('2027-03-01T14:00:00.000Z')
    expect(fromZonedInput('2027-03-01T19:30', 'Europe/London')).toBe('2027-03-01T19:30:00.000Z')
  })
})
