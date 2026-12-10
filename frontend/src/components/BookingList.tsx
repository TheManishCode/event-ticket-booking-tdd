import type { Booking, Event } from '../api/types'
import { canCancel, formatDateTime, formatMoney } from '../lib/rules'

interface Props {
  bookings: Booking[]
  eventsById: Map<string, Event>
  onCancel: (booking: Booking) => Promise<void>
  now?: Date
}

export function BookingList({ bookings, eventsById, onCancel, now }: Props) {
  if (bookings.length === 0) {
    return (
      <p className="rounded-card border border-dashed border-slate-300 bg-white p-6 text-sm text-slate-600">
        No bookings yet. Pick an event and book a seat.
      </p>
    )
  }
  return (
    <ul className="space-y-3">
      {bookings.map((booking) => {
        const event = eventsById.get(booking.event_id)
        const verdict = canCancel(booking, event, now)
        return (
          <li
            key={booking.id}
            className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-slate-200 bg-white p-4"
          >
            <div>
              <p className="font-medium">{event?.name ?? 'Event removed'}</p>
              <p className="text-sm text-slate-600">
                {booking.tickets} ticket(s) · {formatMoney(booking.total_price)} · booked{' '}
                {formatDateTime(booking.booked_at)}
              </p>
              <p className="text-xs uppercase tracking-wide text-slate-500">{booking.status}</p>
            </div>
            {verdict.allowed ? (
              <button
                type="button"
                onClick={() => onCancel(booking)}
                className="rounded-lg border border-red-300 px-3 py-2 text-sm text-red-700"
              >
                Cancel booking
              </button>
            ) : (
              <span className="text-xs text-slate-500" data-testid="cancel-reason">
                {verdict.reason}
              </span>
            )}
          </li>
        )
      })}
    </ul>
  )
}
