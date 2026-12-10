import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { Event } from '../api/types'
import { AskPanel } from '../components/AskPanel'
import { BookingDialog } from '../components/BookingDialog'
import { EventCard } from '../components/EventCard'
import { useAuth } from '../auth/AuthContext'

const CATEGORIES = ['concert', 'conference', 'sports', 'theatre'] as const

interface Filters {
  category: string
  venue: string
  dateFrom: string
  maxPrice: string
}

/**
 * One input is the focal point: the search box. Everything else is a filter that
 * stays collapsed until someone wants it, and the result count is always visible
 * so a search that finds nothing looks like a search that found nothing.
 */
export function Events() {
  const { user } = useAuth()
  const [events, setEvents] = useState<Event[]>([])
  // The URL is the state: a filtered view is shareable, survives a reload, and
  // the back button walks back through the searches a person actually made.
  const [searchParams, setSearchParams] = useSearchParams()
  const query = searchParams.get('q') ?? ''
  const category = searchParams.get('category') ?? ''
  const venue = searchParams.get('venue') ?? ''
  const dateFrom = searchParams.get('dateFrom') ?? ''
  const maxPrice = searchParams.get('maxPrice') ?? ''
  const filters: Filters = { category, venue, dateFrom, maxPrice }
  const [settledQuery, setSettledQuery] = useState(query)
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [selected, setSelected] = useState<Event | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  function write(next: { q?: string; filters?: Partial<Filters> }) {
    const params = new URLSearchParams(searchParams)
    if (next.q !== undefined) {
      if (next.q) params.set('q', next.q)
      else params.delete('q')
    }
    for (const [key, value] of Object.entries(next.filters ?? {})) {
      if (value) params.set(key, value)
      else params.delete(key)
    }
    setSearchParams(params, { replace: true })
  }

  // One request per pause in typing, not one per keystroke.
  useEffect(() => {
    const timer = setTimeout(() => setSettledQuery(query), 250)
    return () => clearTimeout(timer)
  }, [query])

  // Depend on the four values, not on the object built from them: an object
  // literal is a new identity every render, and an effect keyed on it refetches
  // forever.
  const activeFilters = useMemo(
    () => Object.entries({ category, venue, dateFrom, maxPrice }).filter(([, value]) => value !== ''),
    [category, venue, dateFrom, maxPrice],
  )

  useEffect(() => {
    let cancelled = false
    const params: Record<string, string> = {}
    if (settledQuery.trim()) params.name = settledQuery.trim()
    if (category) params.category = category
    if (venue) params.venue = venue
    if (dateFrom) params.date_from = new Date(dateFrom).toISOString()
    if (maxPrice) params.max_price = maxPrice

    setLoading(true)
    setError(null)
    const call = Object.keys(params).length ? api.searchEvents(params) : api.listEvents()
    call
      .then((result) => !cancelled && setEvents(result))
      .catch((err: Error) => !cancelled && setError(err.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [settledQuery, category, venue, dateFrom, maxPrice, reloadKey])

  async function book(tickets: number) {
    if (!selected) return
    const key = crypto.randomUUID()
    await api.book(selected.id, tickets, key)
    setNotice(`Booked ${tickets} ticket${tickets === 1 ? '' : 's'} for ${selected.name}.`)
    setEvents(await api.listEvents())
  }

  function clearAll() {
    setSearchParams(new URLSearchParams(), { replace: true })
  }

  const showEmpty = !loading && !error && events.length === 0

  return (
    <div className="space-y-6">
      <section aria-labelledby="events-heading">
        <p className="text-xs font-medium uppercase tracking-[0.08em] text-muted">Event ticket booking</p>
        <h1 id="events-heading" className="mt-1 text-2xl font-semibold sm:text-3xl">
          Events
        </h1>

        <form
          role="search"
          className="mt-4"
          onSubmit={(submitEvent) => submitEvent.preventDefault()}
        >
          <label className="sr-only" htmlFor="event-search">
            Search events by name
          </label>
          <div className="flex items-center gap-2 rounded-card border border-line-strong bg-surface px-4 py-3">
            <svg aria-hidden="true" viewBox="0 0 20 20" className="h-4 w-4 shrink-0 text-muted">
              <path
                d="M8.5 3a5.5 5.5 0 1 0 3.4 9.8l3.2 3.2 1.4-1.4-3.2-3.2A5.5 5.5 0 0 0 8.5 3Zm0 2a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7Z"
                fill="currentColor"
              />
            </svg>
            <input
              id="event-search"
              type="search"
              value={query}
              onChange={(changeEvent) => write({ q: changeEvent.target.value })}
              placeholder="Search events, venues or categories"
              className="w-full bg-transparent text-base outline-none placeholder:text-muted"
            />
            {query && (
              <button
                type="button"
                onClick={() => write({ q: '' })}
                className="rounded px-2 text-sm text-muted hover:text-ink"
              >
                Clear
              </button>
            )}
          </div>
        </form>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted" aria-live="polite">
            {loading ? 'Loading events…' : `${events.length} event${events.length === 1 ? '' : 's'}`}
          </p>
          <button
            type="button"
            onClick={() => setFiltersOpen((open) => !open)}
            aria-expanded={filtersOpen}
            aria-controls="event-filters"
            className="rounded-lg border border-line px-3 py-1.5 text-sm text-ink-soft hover:border-line-strong"
          >
            Filters{activeFilters.length ? ` (${activeFilters.length})` : ''}
          </button>
        </div>

        <div id="event-filters" hidden={!filtersOpen} className="mt-3 rounded-card border border-line bg-surface p-4">
          <div className="grid gap-3 sm:grid-cols-4">
            <label className="text-sm">
              <span className="text-muted">Category</span>
              <select
                value={filters.category}
                onChange={(changeEvent) => write({ filters: { category: changeEvent.target.value } })}
                className="mt-1 w-full rounded-lg border border-line px-3 py-2"
              >
                <option value="">Any</option>
                {CATEGORIES.map((category) => (
                  <option key={category} value={category}>
                    {category}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              <span className="text-muted">Venue</span>
              <input
                value={filters.venue}
                onChange={(changeEvent) => write({ filters: { venue: changeEvent.target.value } })}
                placeholder="Anywhere"
                className="mt-1 w-full rounded-lg border border-line px-3 py-2"
              />
            </label>
            <label className="text-sm">
              <span className="text-muted">From date</span>
              <input
                type="date"
                value={filters.dateFrom}
                onChange={(changeEvent) => write({ filters: { dateFrom: changeEvent.target.value } })}
                className="mt-1 w-full rounded-lg border border-line px-3 py-2"
              />
            </label>
            <label className="text-sm">
              <span className="text-muted">Max price</span>
              <input
                type="number"
                min={0}
                value={filters.maxPrice}
                onChange={(changeEvent) => write({ filters: { maxPrice: changeEvent.target.value } })}
                placeholder="Any"
                className="mt-1 w-full rounded-lg border border-line px-3 py-2"
              />
            </label>
          </div>
        </div>

        {activeFilters.length > 0 && (
          <ul className="mt-3 flex flex-wrap items-center gap-2">
            {activeFilters.map(([key, value]) => (
              <li key={key}>
                <button
                  type="button"
                  onClick={() => write({ filters: { [key]: '' } })}
                  className="rounded-full bg-accent-soft px-3 py-1 text-xs text-accent"
                >
                  {key === 'dateFrom' ? 'from' : key === 'maxPrice' ? 'under' : key}: {value} ×
                </button>
              </li>
            ))}
            <li>
              <button type="button" onClick={clearAll} className="text-xs text-muted underline">
                Clear all
              </button>
            </li>
          </ul>
        )}
      </section>

      {notice && (
        <p role="status" className="rounded-lg bg-accent-soft px-4 py-3 text-sm text-accent-strong">
          {notice}
        </p>
      )}

      {error && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-danger-soft px-4 py-3 text-sm text-danger">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setReloadKey((key) => key + 1)}
            className="rounded-lg border border-danger px-3 py-1.5"
          >
            Try again
          </button>
        </div>
      )}

      {loading && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true" aria-label="Loading events">
          {[0, 1, 2].map((key) => (
            <div key={key} className="h-44 rounded-card border border-line bg-surface p-5">
              <div className="h-3 w-16 rounded bg-line" />
              <div className="mt-3 h-5 w-3/4 rounded bg-line" />
              <div className="mt-2 h-4 w-1/2 rounded bg-line" />
              <div className="mt-6 h-4 w-24 rounded bg-line" />
            </div>
          ))}
        </div>
      )}

      {showEmpty && (
        <div className="rounded-card border border-dashed border-line-strong bg-surface p-8 text-center">
          <p className="text-base font-medium">No events match that search</p>
          <p className="mt-1 text-sm text-muted">Try a shorter word, or clear the filters.</p>
          <button
            type="button"
            onClick={clearAll}
            className="mt-4 rounded-lg border border-line px-4 py-2 text-sm"
          >
            Clear search and filters
          </button>
        </div>
      )}

      {!loading && !error && events.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {events.map((event) => (
            <EventCard key={event.id} event={event} onBook={user ? setSelected : undefined} />
          ))}
        </div>
      )}

      {!user && (
        <p className="text-sm text-muted">
          <a href="/login" className="text-accent underline">
            Sign in
          </a>{' '}
          to book tickets.
        </p>
      )}

      <AskPanel />

      {selected && <BookingDialog event={selected} onClose={() => setSelected(null)} onConfirm={book} />}
    </div>
  )
}
