import { useCallback, useEffect, useState } from 'react'
import { ApiError, api } from '../api/client'
import type { AdminBooking, Event } from '../api/types'

/** A date and time a person can read, in their own zone. */
function when(value: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

/**
 * One event's bookings, for the support conversation that starts with "what
 * happened to my booking". Status, when it was made, when it was cancelled and by
 * whom, and whether the ticket was ever admitted: five answers in one row.
 *
 * The organiser can return a no-show's seat, which a customer cannot do after the
 * doors open. There is no way to create a booking here, because managing someone
 * else's booking and making one are different powers and only the first belongs
 * in an admin tool.
 */
export function EventBookings({ event, onClose }: { event: Event; onClose: () => void }) {
  const [rows, setRows] = useState<AdminBooking[]>([])
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    setRows(await api.adminEventBookings(event.id))
  }, [event.id])

  useEffect(() => {
    void load().catch((err: Error) => setError(err.message))
  }, [load])

  async function cancel(booking: AdminBooking) {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await api.adminCancelBooking(booking.id, reason.trim())
      setNotice(`Cancelled ${booking.user_email}'s booking and returned ${booking.tickets} seat(s).`)
      setReason('')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not cancel that booking.')
    } finally {
      setBusy(false)
    }
  }

  async function checkSeats() {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const result = await api.reconcileEvent(event.id)
      setNotice(
        result.changed
          ? `Seats repaired: ${result.before} available became ${result.available}.`
          : `The seat count already matches the bookings: ${result.available} available.`,
      )
    } catch (err) {
      // A refusal here is not a bug in the tool: the rows disagree with each
      // other, and the server's sentence says which way and by how much.
      if (err instanceof ApiError && err.code === 'SEATS_DISAGREE') {
        setError(err.message)
      } else {
        setError(err instanceof Error ? err.message : 'Could not check the seats.')
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label={`Bookings for ${event.name}`} className="mt-3 rounded-xl border border-line p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">Bookings for {event.name}</h3>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void checkSeats()}
            disabled={busy}
            className="rounded-lg border border-line px-2 py-1 text-xs"
          >
            Check seats
          </button>
          <button type="button" onClick={onClose} className="rounded-lg border border-line px-2 py-1 text-xs">
            Close
          </button>
        </div>
      </div>

      <label className="mt-3 block text-xs text-muted" htmlFor={`reason-${event.id}`}>
        Reason for a cancellation, kept in the change log
      </label>
      <input
        id={`reason-${event.id}`}
        value={reason}
        onChange={(event_) => setReason(event_.target.value)}
        placeholder="customer rang the box office"
        className="mt-1 w-full rounded-lg border border-line px-2 py-1 text-sm"
      />

      {notice && (
        <p role="status" className="mt-2 rounded-lg bg-accent-soft px-2 py-1 text-xs text-ink">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-2 rounded-lg border border-line px-2 py-1 text-xs text-ink">
          {error}
        </p>
      )}

      {rows.length === 0 ? (
        <p className="mt-3 text-xs text-muted">No bookings for this event yet.</p>
      ) : (
        <table className="mt-3 w-full text-left text-xs">
          <thead>
            <tr className="text-muted">
              <th scope="col" className="py-1">Who</th>
              <th scope="col" className="py-1">Status</th>
              <th scope="col" className="py-1">Booked</th>
              <th scope="col" className="py-1">Cancelled</th>
              <th scope="col" className="py-1">Admitted</th>
              <th scope="col" className="py-1">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className="border-t border-line">
                <td className="py-1">{row.user_email}</td>
                <td className="py-1">
                  {row.status === 'cancelled' ? 'Cancelled' : 'Confirmed'} ({row.tickets})
                </td>
                <td className="py-1">{when(row.booked_at)}</td>
                <td className="py-1">
                  {row.cancelled_at
                    ? `${when(row.cancelled_at)}${row.cancelled_by ? ` by ${row.cancelled_by}` : ' by the customer'}`
                    : '—'}
                </td>
                <td className="py-1">{row.admitted_at ? when(row.admitted_at) : 'not yet'}</td>
                <td className="py-1">
                  {row.status === 'confirmed' && (
                    <button
                      type="button"
                      onClick={() => void cancel(row)}
                      disabled={busy || reason.trim().length < 3}
                      className="rounded-lg border border-line px-2 py-1"
                    >
                      Cancel booking
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
