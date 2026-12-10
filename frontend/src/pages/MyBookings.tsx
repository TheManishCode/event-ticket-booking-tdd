import { useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type { Booking, Event } from '../api/types'
import { BookingList } from '../components/BookingList'

export function MyBookings() {
  const [bookings, setBookings] = useState<Booking[]>([])
  const [events, setEvents] = useState<Event[]>([])
  const [error, setError] = useState<string | null>(null)

  async function load() {
    try {
      const [mine, all] = await Promise.all([api.myBookings(), api.searchEvents({ only_upcoming: 'false' })])
      setBookings(mine)
      setEvents(all)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load your bookings.')
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const eventsById = useMemo(() => new Map(events.map((event) => [event.id, event])), [events])

  async function cancel(booking: Booking) {
    try {
      await api.cancel(booking.id)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not cancel that booking.')
    }
  }

  return (
    <section>
      <h1 className="text-2xl font-semibold">My bookings</h1>
      <p className="text-sm text-slate-600">Cancel a booking to return its seats to the event.</p>
      {error && <p role="alert" className="mt-4 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
      <div className="mt-6">
        <BookingList bookings={bookings} eventsById={eventsById} onCancel={cancel} />
      </div>
    </section>
  )
}
