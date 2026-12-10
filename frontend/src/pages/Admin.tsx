import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { Event } from '../api/types'

const emptyForm = {
  event_code: '',
  name: '',
  venue: '',
  category: 'concert',
  starts_at: '',
  ticket_price: '499.00',
  seats_total: '100',
}

export function Admin() {
  const [events, setEvents] = useState<Event[]>([])
  const [form, setForm] = useState(emptyForm)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  async function load() {
    setEvents(await api.searchEvents({ only_upcoming: 'false' }))
  }

  useEffect(() => {
    void load().catch((err: Error) => setError(err.message))
  }, [])

  async function create(event: React.FormEvent) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    try {
      await api.createEvent({
        ...form,
        starts_at: new Date(form.starts_at).toISOString(),
        ticket_price: form.ticket_price,
        seats_total: Number(form.seats_total),
      })
      setNotice(`Created ${form.name}.`)
      setForm(emptyForm)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create the event.')
    }
  }

  async function addSeats(eventId: string) {
    try {
      await api.addSeats(eventId, 25)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not add seats.')
    }
  }

  async function remove(eventId: string) {
    try {
      await api.deleteEvent(eventId)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete the event.')
    }
  }

  return (
    <section className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Administration</h1>
        <p className="text-sm text-slate-600">Create events, add seats, remove events without bookings.</p>
      </div>
      {error && <p role="alert" className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="rounded-lg bg-green-50 px-4 py-3 text-sm text-green-800">{notice}</p>}

      <form onSubmit={create} className="grid gap-3 rounded-card border border-slate-200 bg-white p-5 sm:grid-cols-2">
        {(
          [
            ['event_code', 'Event code'],
            ['name', 'Name'],
            ['venue', 'Venue'],
            ['ticket_price', 'Ticket price'],
            ['seats_total', 'Seats'],
          ] as const
        ).map(([field, label]) => (
          <label key={field} className="text-sm font-medium">
            {label}
            <input
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
              value={form[field]}
              onChange={(e) => setForm({ ...form, [field]: e.target.value })}
              required
            />
          </label>
        ))}
        <label className="text-sm font-medium">
          Category
          <select
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
            value={form.category}
            onChange={(e) => setForm({ ...form, category: e.target.value })}
          >
            {['concert', 'conference', 'sports', 'theatre', 'other'].map((option) => (
              <option key={option} value={option}>{option}</option>
            ))}
          </select>
        </label>
        <label className="text-sm font-medium">
          Starts at
          <input
            type="datetime-local"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
            value={form.starts_at}
            onChange={(e) => setForm({ ...form, starts_at: e.target.value })}
            required
          />
        </label>
        <div className="sm:col-span-2">
          <button type="submit" className="rounded-lg bg-brand-500 px-4 py-2 text-sm font-medium text-white">Create event</button>
        </div>
      </form>

      <ul className="space-y-2">
        {events.map((event) => (
          <li key={event.id} className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-slate-200 bg-white p-4">
            <div>
              <p className="font-medium">{event.name}</p>
              <p className="text-sm text-slate-600">
                {event.event_code} · {event.seats_available}/{event.seats_total} seats
              </p>
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={() => addSeats(event.id)} className="rounded-lg border border-slate-300 px-3 py-2 text-sm">Add 25 seats</button>
              <button type="button" onClick={() => remove(event.id)} className="rounded-lg border border-red-300 px-3 py-2 text-sm text-red-700">Delete</button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
