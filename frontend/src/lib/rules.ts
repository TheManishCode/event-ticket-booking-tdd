import type { Booking, Event } from '../api/types'

export interface Verdict {
  allowed: boolean
  reason: string
}

/** Whether a seat can be booked right now, and why not when it cannot. */
export function canBook(event: Event, now: Date = new Date()): Verdict {
  const startsAt = new Date(event.starts_at)
  if (Number.isNaN(startsAt.getTime())) return { allowed: false, reason: 'This event has no valid date.' }
  if (startsAt.getTime() <= now.getTime()) return { allowed: false, reason: 'This event has already started.' }
  if (event.seats_available <= 0) return { allowed: false, reason: 'Sold out.' }
  return { allowed: true, reason: `${event.seats_available} seat(s) available.` }
}

/** Whether a booking can still be cancelled: confirmed, before the event starts. */
export function canCancel(booking: Booking, event: Event | undefined, now: Date = new Date()): Verdict {
  if (booking.status === 'cancelled') return { allowed: false, reason: 'Already cancelled.' }
  if (!event) return { allowed: false, reason: 'Event details unavailable.' }
  const startsAt = new Date(event.starts_at)
  if (Number.isNaN(startsAt.getTime())) return { allowed: false, reason: 'This event has no valid date.' }
  if (startsAt.getTime() <= now.getTime()) return { allowed: false, reason: 'This event has already started.' }
  return { allowed: true, reason: 'Cancelling returns your seats.' }
}

export function formatMoney(value: string | number): string {
  const amount = typeof value === 'number' ? value : Number(value)
  if (Number.isNaN(amount)) return String(value)
  return amount.toLocaleString('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 })
}

/**
 * A moment as the event's own zone reads it, with the zone named.
 *
 * The API sends UTC and the browser renders in whatever zone the viewer happens
 * to sit in, so the same event read one time to a reviewer on a UTC machine and
 * another to a customer in India with nothing saying which was which. The event
 * carries its zone, and every displayed time names it: "13 Dec 2026, 7:30 pm IST".
 */
export const VENUE_TIME_ZONE = 'Asia/Kolkata'

export function formatDateTime(value: string, timeZone: string = VENUE_TIME_ZONE): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('en-IN', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
    timeZone,
  })
}

/** The wall clock of an instant in a zone, as a `datetime-local` value. */
export function toZonedInput(value: string, timeZone: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(date)
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? '00'
  return `${get('year')}-${get('month')}-${get('day')}T${get('hour')}:${get('minute')}`
}

/**
 * A `datetime-local` value read as that zone's wall clock, back to an instant.
 *
 * Read as UTC first, then corrected by the zone's offset at that moment. A wall
 * clock inside a spring-forward gap does not exist; it resolves to the instant
 * the correction lands on, which is the closest honest answer.
 */
export function fromZonedInput(value: string, timeZone: string): string {
  if (!value) return ''
  const asUtc = new Date(`${value}:00Z`)
  if (Number.isNaN(asUtc.getTime())) return ''
  const wall = toZonedInput(asUtc.toISOString(), timeZone)
  const wallAsUtc = new Date(`${wall}:00Z`)
  const offset = wallAsUtc.getTime() - asUtc.getTime()
  return new Date(asUtc.getTime() - offset).toISOString()
}

export function clampTickets(desired: number, available: number): number {
  if (!Number.isFinite(desired)) return 1
  const floor = Math.max(1, Math.floor(desired))
  const ceiling = Math.max(1, Math.min(available, 20))
  return Math.min(floor, ceiling)
}
