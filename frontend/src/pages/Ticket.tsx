import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api, ApiError } from '../api/client'
import type { TicketView } from '../api/types'
import { formatDateTime } from '../lib/rules'

/**
 * The public side of an admission link.
 *
 * Opening the page only reads the pass. Spending it is a separate, deliberate
 * action, because a link pasted into a chat is fetched by that chat's preview
 * before anyone taps it, and a preview must not cost somebody their seat.
 */
export function Ticket() {
  const { token = '' } = useParams()
  const [ticket, setTicket] = useState<TicketView | null>(null)
  const [error, setError] = useState<{ code: string; message: string } | null>(null)
  const [loading, setLoading] = useState(true)
  const [admitting, setAdmitting] = useState(false)

  useEffect(() => {
    let cancelled = false
    api
      .describeTicket(token)
      .then((result) => !cancelled && setTicket(result))
      .catch((err: unknown) => {
        if (cancelled) return
        const apiError = err instanceof ApiError ? err : null
        setError({
          code: apiError?.code ?? 'ticket_link_invalid',
          message: apiError?.message ?? 'That link could not be opened.',
        })
      })
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [token])

  async function admit() {
    setAdmitting(true)
    setError(null)
    try {
      setTicket(await api.admitTicket(token))
    } catch (err) {
      const apiError = err instanceof ApiError ? err : null
      setError({
        code: apiError?.code ?? 'ticket_link_invalid',
        message: apiError?.message ?? 'That link could not be used.',
      })
    } finally {
      setAdmitting(false)
    }
  }

  // The server refuses both of these at the door; the page says so before anyone
  // taps, because a pass that looks valid and then fails at the turnstile is
  // worse than one that explains itself.
  const cancelled = ticket !== null && ticket.status !== 'confirmed'
  const started = ticket !== null && new Date(ticket.starts_at).getTime() <= Date.now()

  return (
    <section className="mx-auto max-w-md">
      <h1 className="text-2xl font-semibold">Admission</h1>
      {loading && <p className="mt-4 text-sm text-muted">Checking the link…</p>}

      {error && (
        <div role="alert" className="mt-4 rounded-card border border-line bg-surface p-5">
          <p className="text-base font-medium">
            {error.code === 'ticket_link_used'
              ? 'This link has already been used'
              : error.code === 'ticket_link_expired'
                ? 'This link has expired'
                : error.code === 'booking_cancelled'
                  ? 'This booking was cancelled'
                  : error.code === 'event_started'
                    ? 'This event has already started'
                    : 'This link is not valid'}
          </p>
          <p className="mt-1 text-sm text-muted">{error.message}</p>
          <p className="mt-3 text-sm text-muted">
            {error.code === 'booking_cancelled' || error.code === 'event_started'
              ? 'Nobody can be admitted with this ticket.'
              : 'Ask the person who booked to create a new link.'}
          </p>
        </div>
      )}

      {ticket && (
        <article className="mt-4 rounded-card border border-line bg-surface">
          <div className="p-5">
            <p className="text-xs font-medium uppercase tracking-[0.08em] text-accent">
              {cancelled
                ? 'Booking cancelled'
                : started
                  ? 'Event started'
                  : ticket.admitted
                    ? 'Admitted'
                    : 'Ready to admit'}
            </p>
            <h2 className="mt-1 text-lg font-semibold">{ticket.event_name}</h2>
            <p className="mt-1 text-sm text-muted">
              {ticket.venue} · {formatDateTime(ticket.starts_at, ticket.timezone)}
            </p>
            <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
              <div>
                <dt className="text-xs uppercase tracking-[0.08em] text-muted">Seats</dt>
                <dd className="font-medium">{ticket.tickets}</dd>
              </div>
              <div>
                <dt className="text-xs uppercase tracking-[0.08em] text-muted">Booking</dt>
                <dd className="font-mono text-xs">{ticket.booking_id.slice(0, 8)}</dd>
              </div>
            </dl>
          </div>
          {cancelled ? (
            <p className="stub-edge px-5 py-3 text-xs text-muted">
              This booking was cancelled, so the ticket cannot admit anyone. If you did not cancel
              it, contact whoever sold you the ticket.
            </p>
          ) : started ? (
            <p className="stub-edge px-5 py-3 text-xs text-muted">
              This event has already started, so the ticket can no longer be admitted here.
            </p>
          ) : ticket.admitted ? (
            <p className="stub-edge px-5 py-3 text-xs text-muted">
              This link has been used and will not admit anyone again.
            </p>
          ) : (
            <div className="stub-edge flex flex-wrap items-center justify-between gap-3 px-5 py-3">
              <p className="text-xs text-muted">Showing this page does not use the link.</p>
              <button
                type="button"
                onClick={admit}
                disabled={admitting}
                className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:bg-line-strong disabled:text-ink-soft"
              >
                {admitting ? 'Admitting…' : 'Use this ticket'}
              </button>
            </div>
          )}
        </article>
      )}
    </section>
  )
}
