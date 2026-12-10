import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { Event } from '../api/types'
import { BookingDialog } from '../components/BookingDialog'
import { EventCard } from '../components/EventCard'
import { useAuth } from '../auth/AuthContext'

const FILTERS = ['name', 'venue', 'category'] as const

export function Events() {
  const { user } = useAuth()
  const [events, setEvents] = useState<Event[]>([])
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<Event | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    const params = Object.fromEntries(Object.entries(filters).filter(([, value]) => value))
    const call = Object.keys(params).length ? api.searchEvents(params) : api.listEvents()
    call
      .then((result) => !cancelled && setEvents(result))
      .catch((err: Error) => !cancelled && setError(err.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [filters])

  async function book(tickets: number) {
    if (!selected) return
    const key = crypto.randomUUID()
    await api.book(selected.id, tickets, key)
    setNotice(`Booked ${tickets} ticket(s) for ${selected.name}.`)
    setEvents(await api.listEvents())
  }

  return (
    <section>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Upcoming events</h1>
          <p className="text-sm text-slate-600">Search by name, venue or category, then book a seat.</p>
        </div>
        <div className="flex w-full flex-wrap gap-2 sm:w-auto">
          {FILTERS.map((field) => (
            <input
              key={field}
              aria-label={`Filter by ${field}`}
              placeholder={field}
              value={filters[field] ?? ''}
              onChange={(e) => setFilters((current) => ({ ...current, [field]: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm sm:w-36"
            />
          ))}
        </div>
      </div>

      {notice && <p className="mt-4 rounded-lg bg-green-50 px-4 py-3 text-sm text-green-800" role="status">{notice}</p>}
      {error && <p className="mt-4 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">{error}</p>}
      {loading ? (
        <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((key) => (
            <div key={key} className="h-40 animate-pulse rounded-card bg-slate-200" />
          ))}
        </div>
      ) : events.length === 0 ? (
        <p className="mt-6 rounded-card border border-dashed border-slate-300 bg-white p-6 text-sm text-slate-600">
          No events match those filters.
        </p>
      ) : (
        <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {events.map((event) => (
            <EventCard key={event.id} event={event} onBook={user ? setSelected : undefined} />
          ))}
        </div>
      )}
      {!user && <p className="mt-6 text-sm text-slate-600">Sign in to book tickets.</p>}
      {selected && (
        <BookingDialog event={selected} onClose={() => setSelected(null)} onConfirm={book} />
      )}
    </section>
  )
}
