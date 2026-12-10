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

export function formatDateTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}

export function clampTickets(desired: number, available: number): number {
  if (!Number.isFinite(desired)) return 1
  const floor = Math.max(1, Math.floor(desired))
  const ceiling = Math.max(1, Math.min(available, 20))
  return Math.min(floor, ceiling)
}
