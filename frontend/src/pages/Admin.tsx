import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { EventBookings } from '../components/EventBookings'
import { fromZonedInput, toZonedInput, VENUE_TIME_ZONE } from '../lib/rules'
import type { Event } from '../api/types'

const emptyForm = {
  event_code: '',
  name: '',
  venue: '',
  timezone: VENUE_TIME_ZONE,
  category: 'concert',
  starts_at: '',
  ticket_price: '499.00',
  seats_total: '100',
}

type FormState = typeof emptyForm

/** Zones offered as suggestions; any IANA zone the server knows is accepted. */
const COMMON_ZONES = [
  'Asia/Kolkata',
  'Asia/Dubai',
  'Asia/Singapore',
  'Europe/London',
  'Europe/Berlin',
  'America/New_York',
  'America/Los_Angeles',
  'Australia/Sydney',
  'UTC',
]

function formFromEvent(event: Event): FormState {
  return {
    event_code: event.event_code,
    name: event.name,
    venue: event.venue,
    timezone: event.timezone,
    category: event.category,
    // The field shows the event's own clock, not the browser's: an administrator
    // on a laptop in another zone must see the same time the customer does.
    starts_at: toZonedInput(event.starts_at, event.timezone),
    ticket_price: String(event.ticket_price),
    seats_total: String(event.seats_total),
  }
}

export function Admin() {
  const [events, setEvents] = useState<Event[]>([])
  const [form, setForm] = useState<FormState>(emptyForm)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  // One event's bookings open at a time: the panel is for answering a support
  // question, not for browsing.
  const [bookingsFor, setBookingsFor] = useState<string | null>(null)

  async function load() {
    setEvents(await api.searchEvents({ only_upcoming: 'false' }))
  }

  useEffect(() => {
    void load().catch((err: Error) => setError(err.message))
  }, [])

  function startEditing(event: Event) {
    setEditingId(event.id)
    setForm(formFromEvent(event))
    setNotice(null)
    setError(null)
  }

  function stopEditing() {
    setEditingId(null)
    setForm(emptyForm)
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    const payload = {
      ...form,
      starts_at: fromZonedInput(form.starts_at, form.timezone),
      ticket_price: form.ticket_price,
      seats_total: Number(form.seats_total),
    }
    try {
      if (editingId) {
        await api.updateEvent(editingId, payload)
        setNotice(`Saved ${form.name}.`)
      } else {
        await api.createEvent(payload)
        setNotice(`Created ${form.name}.`)
      }
      stopEditing()
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the event.')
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
        <p className="text-sm text-slate-600">Create, edit and delete events, and add seats.</p>
      </div>
      {error && <p role="alert" className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="rounded-lg bg-green-50 px-4 py-3 text-sm text-green-800">{notice}</p>}

      <form onSubmit={submit} className="grid gap-3 rounded-card border border-slate-200 bg-white p-5 sm:grid-cols-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500 sm:col-span-2">
          {editingId ? 'Edit event' : 'New event'}
        </h2>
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
          Time zone
          <input
            list="event-timezones"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
            value={form.timezone}
            onChange={(e) => setForm({ ...form, timezone: e.target.value })}
            required
          />
          <datalist id="event-timezones">
            {COMMON_ZONES.map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
        </label>
        <label className="text-sm font-medium">
          Starts at ({form.timezone})
          <input
            type="datetime-local"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
            value={form.starts_at}
            onChange={(e) => setForm({ ...form, starts_at: e.target.value })}
            required
          />
        </label>
        <div className="flex gap-2 sm:col-span-2">
          <button type="submit" className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white">
            {editingId ? 'Save changes' : 'Create event'}
          </button>
          {editingId && (
            <button type="button" onClick={stopEditing} className="rounded-lg border border-slate-300 px-4 py-2 text-sm">
              Cancel
            </button>
          )}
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
              <button
                type="button"
                onClick={() => setBookingsFor(bookingsFor === event.id ? null : event.id)}
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                {bookingsFor === event.id ? 'Hide bookings' : 'Bookings'}
              </button>
              <button type="button" onClick={() => startEditing(event)} className="rounded-lg border border-slate-300 px-3 py-2 text-sm">Edit</button>
              <button type="button" onClick={() => addSeats(event.id)} className="rounded-lg border border-slate-300 px-3 py-2 text-sm">Add 25 seats</button>
              <button type="button" onClick={() => remove(event.id)} className="rounded-lg border border-red-300 px-3 py-2 text-sm text-red-700">Delete</button>
            </div>
            {bookingsFor === event.id && (
              <div className="w-full">
                <EventBookings event={event} onClose={() => setBookingsFor(null)} />
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
