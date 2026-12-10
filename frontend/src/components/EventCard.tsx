import type { Event } from '../api/types'
import { canBook, formatDateTime, formatMoney } from '../lib/rules'

interface Props {
  event: Event
  onBook?: (event: Event) => void
  now?: Date
}

export function EventCard({ event, onBook, now }: Props) {
  const verdict = canBook(event, now)
  return (
    <article className="flex flex-col justify-between rounded-card border border-slate-200 bg-white p-5 shadow-sm">
      <header>
        <div className="flex items-center justify-between gap-2">
          <span className="rounded-full bg-brand-50 px-2.5 py-1 text-xs font-medium uppercase tracking-wide text-brand-600">
            {event.category}
          </span>
          <span className="text-xs text-slate-500">{event.event_code}</span>
        </div>
        <h3 className="mt-3 text-lg font-semibold text-slate-900">{event.name}</h3>
        <p className="mt-1 text-sm text-slate-600">
          {event.venue} · {formatDateTime(event.starts_at)}
        </p>
      </header>
      <div className="mt-4 flex items-end justify-between">
        <div>
          <p className="text-base font-semibold text-slate-900">{formatMoney(event.ticket_price)}</p>
          <p className="text-xs text-slate-500" data-testid="seat-note">
            {verdict.reason}
          </p>
        </div>
        <button
          type="button"
          disabled={!verdict.allowed}
          onClick={() => onBook?.(event)}
          className="rounded-lg bg-brand-500 px-4 py-2 text-sm font-medium text-white transition hover:bg-brand-600 disabled:cursor-not-allowed disabled:bg-slate-300"
        >
          Book
        </button>
      </div>
    </article>
  )
}
