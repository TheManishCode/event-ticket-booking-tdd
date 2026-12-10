import { useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type { Booking, Event } from '../api/types'
import { BookingList } from '../components/BookingList'
import { useAuth } from '../auth/AuthContext'

type Tab = 'upcoming' | 'cancelled'

export function MyBookings() {
  const { user } = useAuth()
  const [bookings, setBookings] = useState<Booking[]>([])
  const [events, setEvents] = useState<Event[]>([])
  const [tab, setTab] = useState<Tab>('upcoming')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  async function load() {
    setLoading(true)
    try {
      const [mine, all] = await Promise.all([api.myBookings(), api.searchEvents({ only_upcoming: 'false' })])
      setBookings(mine)
      setEvents(all)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load your bookings.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const eventsById = useMemo(() => new Map(events.map((event) => [event.id, event])), [events])
  const shown = bookings.filter((booking) =>
    tab === 'upcoming' ? booking.status === 'confirmed' : booking.status === 'cancelled',
  )

  async function cancel(booking: Booking) {
    try {
      await api.cancel(booking.id)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not cancel that booking.')
    }
  }

  return (
    <section className="space-y-5">
      <div>
        <p className="text-xs font-medium uppercase tracking-[0.08em] text-muted">Your tickets</p>
        <h1 className="mt-1 text-2xl font-semibold sm:text-3xl">My bookings</h1>
        {user?.role === 'admin' && (
          <p className="mt-2 text-sm text-muted">
            Administrator accounts manage events, so this page is not in their navigation. It lists
            only the tickets you bought yourself.
          </p>
        )}
      </div>

      <div role="tablist" aria-label="Bookings" className="flex gap-1 rounded-card border border-line bg-surface p-1">
        {(
          [
            ['upcoming', 'Upcoming'],
            ['cancelled', 'Cancelled'],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            role="tab"
            aria-selected={tab === value}
            type="button"
            onClick={() => setTab(value)}
            className={`flex-1 rounded-[10px] px-4 py-2 text-sm font-medium ${
              tab === value ? 'bg-accent-soft text-accent-strong' : 'text-muted hover:text-ink'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {error && (
        <p role="alert" className="rounded-lg bg-danger-soft px-4 py-3 text-sm text-danger">
          {error}
        </p>
      )}

      {loading ? (
        <p className="text-sm text-muted" aria-busy="true">
          Loading your bookings…
        </p>
      ) : (
        <BookingList
          bookings={shown}
          eventsById={eventsById}
          onCancel={cancel}
          emptyMessage={
            tab === 'upcoming'
              ? 'No upcoming bookings. Pick an event and book a seat.'
              : 'Nothing cancelled. Cancelled bookings keep their receipt here.'
          }
        />
      )}
    </section>
  )
}
