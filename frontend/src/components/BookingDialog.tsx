import { useEffect, useRef, useState } from 'react'
import type { Event } from '../api/types'
import { clampTickets, formatMoney } from '../lib/rules'

interface Props {
  event: Event
  onClose: () => void
  onConfirm: (tickets: number) => Promise<void>
}

export function BookingDialog({ event, onClose, onConfirm }: Props) {
  const [tickets, setTickets] = useState(1)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ticketsInput = useRef<HTMLInputElement>(null)
  const maxTickets = Math.min(event.seats_available, 20)

  // A dialog opened from the keyboard should receive the keyboard, and Escape is
  // the expected way out without hunting for the Cancel button.
  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null
    ticketsInput.current?.focus()
    function onKeyDown(keyEvent: KeyboardEvent) {
      if (keyEvent.key === 'Escape') {
        keyEvent.stopPropagation()
        onClose()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      previouslyFocused?.focus?.()
    }
  }, [onClose])

  async function confirm() {
    setBusy(true)
    setError(null)
    try {
      await onConfirm(clampTickets(tickets, event.seats_available))
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not book those seats.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-10 flex items-center justify-center bg-slate-900/40 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Book tickets for ${event.name}`}
        className="w-full max-w-sm rounded-card bg-white p-6 shadow-xl"
      >
        <h2 className="text-lg font-semibold">Book tickets</h2>
        <p className="mt-1 text-sm text-slate-600">
          {event.name} · {formatMoney(event.ticket_price)} per ticket
        </p>
        <label className="mt-4 block text-sm font-medium" htmlFor="tickets">
          Tickets (max {maxTickets})
        </label>
        <input
          id="tickets"
          ref={ticketsInput}
          type="number"
          min={1}
          max={maxTickets}
          value={tickets}
          onChange={(changeEvent) =>
            setTickets(clampTickets(Number(changeEvent.target.value), event.seats_available))
          }
          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
        />
        <p className="mt-2 text-sm text-slate-700">
          Total {formatMoney(Number(event.ticket_price) * clampTickets(tickets, event.seats_available))}
        </p>
        {error && (
          <p className="mt-2 text-sm text-red-600" role="alert">
            {error}
          </p>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-lg border border-slate-300 px-4 py-2 text-sm">
            Cancel
          </button>
          <button
            type="button"
            onClick={confirm}
            disabled={busy}
            className="rounded-lg bg-brand-500 px-4 py-2 text-sm font-medium text-white disabled:bg-slate-300"
          >
            {busy ? 'Booking…' : 'Confirm booking'}
          </button>
        </div>
      </div>
    </div>
  )
}
