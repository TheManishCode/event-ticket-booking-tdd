import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api, ApiError } from '../api/client'
import type { TicketView } from '../api/types'
import { formatDateTime } from '../lib/rules'

/**
 * The public side of an admission link. Opening it is what uses it up, so the
 * page states that plainly: a link that has been opened once will not open again.
 */
export function Ticket() {
  const { token = '' } = useParams()
  const [ticket, setTicket] = useState<TicketView | null>(null)
  const [error, setError] = useState<{ code: string; message: string } | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    api
      .redeemTicket(token)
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
                : 'This link is not valid'}
          </p>
          <p className="mt-1 text-sm text-muted">{error.message}</p>
          <p className="mt-3 text-sm text-muted">Ask the person who booked to create a new link.</p>
        </div>
      )}

      {ticket && (
        <article className="mt-4 rounded-card border border-line bg-surface">
          <div className="p-5">
            <p className="text-xs font-medium uppercase tracking-[0.08em] text-accent">Admitted</p>
            <h2 className="mt-1 text-lg font-semibold">{ticket.event_name}</h2>
            <p className="mt-1 text-sm text-muted">
              {ticket.venue} · {formatDateTime(ticket.starts_at)}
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
          <p className="stub-edge px-5 py-3 text-xs text-muted">
            This link is single use. Reloading it will not admit you again.
          </p>
        </article>
      )}
    </section>
  )
}
