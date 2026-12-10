import type { Event } from '../api/types'
import { canBook, formatDateTime, formatMoney } from '../lib/rules'

interface Props {
  event: Event
  onBook?: (event: Event) => void
  now?: Date
}

/**
 * A card answers four questions and no more: what is it, where, when, and what
 * does it cost. Everything else (seat counts, the event code, the long
 * description) is either secondary text or lives behind the booking dialog.
 */
export function EventCard({ event, onBook, now }: Props) {
  const verdict = canBook(event, now)
  const scarce = verdict.allowed && event.seats_available <= Math.max(2, event.seats_total * 0.2)

  return (
    <article className="flex flex-col rounded-card border border-line bg-surface">
      <div className="flex flex-1 flex-col p-5">
        <div className="flex items-center justify-between gap-3">
          <span className="text-xs font-medium uppercase tracking-[0.08em] text-accent">
            {event.category}
          </span>
          <span className="font-mono text-xs text-muted">{event.event_code}</span>
        </div>
        <h3 className="mt-2 text-lg font-semibold leading-snug text-ink">{event.name}</h3>
        <p className="mt-1 text-sm text-ink-soft">{event.venue}</p>
        <p className="mt-3 text-sm text-muted">
          <time dateTime={event.starts_at}>{formatDateTime(event.starts_at, event.timezone)}</time>
        </p>
        {scarce && (
          <p className="mt-2 inline-flex w-fit rounded-full bg-warn-soft px-2.5 py-1 text-xs font-medium text-warn">
            {event.seats_available === 1 ? '1 seat left' : `${event.seats_available} seats left`}
          </p>
        )}
      </div>
      <div className="stub-edge flex items-center justify-between gap-3 px-5 py-4" aria-hidden={false}>
        <p className="text-base font-semibold text-ink">{formatMoney(event.ticket_price)}</p>
        <button
          type="button"
          disabled={!verdict.allowed}
          onClick={() => onBook?.(event)}
          aria-label={verdict.allowed ? `Book tickets for ${event.name}` : `${event.name}: ${verdict.reason}`}
          className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:cursor-not-allowed disabled:bg-line-strong disabled:text-ink-soft"
        >
          Book
        </button>
      </div>
      <p className="sr-only" data-testid="seat-note">
        {verdict.reason}
      </p>
    </article>
  )
}
