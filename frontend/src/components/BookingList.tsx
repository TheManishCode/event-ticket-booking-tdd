import { useState } from 'react'
import { api } from '../api/client'
import type { Booking, Event } from '../api/types'
import { canCancel, formatDateTime, formatMoney } from '../lib/rules'
import { ConfirmDialog } from './ConfirmDialog'

interface Props {
  bookings: Booking[]
  eventsById: Map<string, Event>
  onCancel: (booking: Booking) => Promise<void>
  now?: Date
  emptyMessage?: string
}

/**
 * One booking reads like a ticket: the facts in a label/value grid, then the two
 * things you can do with it. The admission link is minted on demand, because a
 * link that exists is a link that can be forwarded.
 */
export function BookingList({ bookings, eventsById, onCancel, now, emptyMessage }: Props) {
  const [linkFor, setLinkFor] = useState<string | null>(null)
  const [linkError, setLinkError] = useState<string | null>(null)
  const [copied, setCopied] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<Booking | null>(null)
  const [manualLink, setManualLink] = useState<string | null>(null)

  if (bookings.length === 0) {
    return (
      <p className="rounded-card border border-dashed border-line-strong bg-surface p-6 text-sm text-muted">
        {emptyMessage ?? 'No bookings yet. Pick an event and book a seat.'}
      </p>
    )
  }

  async function copyLink(booking: Booking) {
    setLinkError(null)
    setManualLink(null)
    try {
      const link = await api.issueTicketLink(booking.id)
      const url = `${window.location.origin}/tickets/${link.token}`
      setLinkFor(booking.id)
      setManualLink(url)
      try {
        await navigator.clipboard.writeText(url)
        setCopied(booking.id)
      } catch {
        // A browser can refuse the clipboard (insecure context, no permission).
        // The link is on screen either way, so nothing is lost.
        setCopied(null)
      }
    } catch (err) {
      setLinkError(err instanceof Error ? err.message : 'Could not create an admission link.')
    }
  }

  return (
    <div className="space-y-3">
      {manualLink && (
        <div className="rounded-lg border border-line bg-surface p-3">
          <label className="text-xs uppercase tracking-[0.08em] text-muted" htmlFor="manual-link">
            Admission link
          </label>
          <input
            id="manual-link"
            readOnly
            value={manualLink}
            onFocus={(focusEvent) => focusEvent.currentTarget.select()}
            className="mt-1 w-full rounded-lg border border-line px-3 py-2 font-mono text-xs"
          />
          <p className="mt-1 text-xs text-muted">
            {copied ? 'Copied to the clipboard. ' : 'Copy it by hand. '}
            It works once and then expires.
          </p>
        </div>
      )}
      {linkError && (
        <p role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger">
          {linkError}
        </p>
      )}
      <ul className="space-y-3">
        {bookings.map((booking) => {
          const event = eventsById.get(booking.event_id)
          const verdict = canCancel(booking, event, now)
          return (
            <li key={booking.id} className="rounded-card border border-line bg-surface">
              <div className="p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h3 className="text-base font-semibold">{event?.name ?? 'Event removed'}</h3>
                  <span
                    className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                      booking.status === 'confirmed'
                        ? 'bg-accent-soft text-accent-strong'
                        : 'bg-line text-ink-soft'
                    }`}
                  >
                    {booking.status}
                  </span>
                </div>
                <dl className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
                  <div>
                    <dt className="text-xs uppercase tracking-[0.08em] text-muted">Seats</dt>
                    <dd className="font-medium">{booking.tickets}</dd>
                  </div>
                  <div>
                    <dt className="text-xs uppercase tracking-[0.08em] text-muted">Total</dt>
                    <dd className="font-medium">{formatMoney(booking.total_price)}</dd>
                  </div>
                  <div>
                    <dt className="text-xs uppercase tracking-[0.08em] text-muted">Booked</dt>
                    <dd className="font-medium">{formatDateTime(booking.booked_at)}</dd>
                  </div>
                  <div>
                    <dt className="text-xs uppercase tracking-[0.08em] text-muted">Venue</dt>
                    <dd className="font-medium">{event?.venue ?? '—'}</dd>
                  </div>
                </dl>
              </div>
              <div className="stub-edge flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                <p className="text-xs text-muted" aria-live="polite">
                  {copied === booking.id
                    ? 'Admission link copied. It works once.'
                    : linkFor === booking.id
                      ? 'Admission link created.'
                      : 'Admission links work once and expire.'}
                </p>
                <div className="flex flex-wrap gap-2">
                  {booking.status === 'confirmed' && (
                    <button
                      type="button"
                      onClick={() => copyLink(booking)}
                      className="rounded-lg border border-line px-3 py-2 text-sm"
                    >
                      Copy admission link
                    </button>
                  )}
                  {verdict.allowed ? (
                    <button
                      type="button"
                      onClick={() => setConfirming(booking)}
                      className="rounded-lg border border-danger px-3 py-2 text-sm text-danger"
                    >
                      Cancel booking
                    </button>
                  ) : (
                    <span className="self-center text-xs text-muted" data-testid="cancel-reason">
                      {verdict.reason}
                    </span>
                  )}
                </div>
              </div>
            </li>
          )
        })}
      </ul>
      {confirming && (
        <ConfirmDialog
          title="Cancel this booking?"
          description={`${confirming.tickets} seat${confirming.tickets === 1 ? '' : 's'} go back to the event and cannot be rebooked at this price.`}
          confirmLabel="Cancel the booking"
          cancelLabel="Keep booking"
          onConfirm={() => {
            const booking = confirming
            setConfirming(null)
            void onCancel(booking)
          }}
          onCancel={() => setConfirming(null)}
        />
      )}
    </div>
  )
}
