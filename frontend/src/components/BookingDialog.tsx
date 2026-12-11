import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type { Booking, Event, Hold } from '../api/types'
import { clampTickets, formatMoney } from '../lib/rules'

interface Props {
  event: Event
  onClose: () => void
  onBooked: (booking: Booking) => void
}

/**
 * The cards the simulated provider knows, in the order the dialog offers them.
 * The outcome is decided by the card, never at random, so a demo is repeatable
 * and a screenshot means something.
 */
const DEMO_CARDS = [
  { number: '4242424242424242', label: '4242 4242 4242 4242 — pays' },
  { number: '4000000000000002', label: '4000 0000 0000 0002 — declined' },
  { number: '4000000000009995', label: '4000 0000 0000 9995 — no funds' },
  { number: '4000000000000069', label: '4000 0000 0000 0069 — expired' },
]

/** Seconds left on a hold, floored at zero. */
function secondsLeft(hold: Hold): number {
  return Math.max(0, Math.floor((new Date(hold.expires_at).getTime() - Date.now()) / 1000))
}

function clock(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  return `${minutes}:${String(rest).padStart(2, '0')}`
}

/**
 * Two steps, because there are exactly two decisions: how many seats, and
 * whether to pay for them. The running total and the seat count stay in the
 * footer of both steps so nobody has to remember what they chose.
 *
 * Continuing to step two takes a hold, so the seats are out of inventory while
 * the customer decides to pay: the countdown says how long they have, and
 * closing, going back or running out of time puts the seats back.
 */
export function BookingDialog({ event, onClose, onBooked }: Props) {
  const [step, setStep] = useState<1 | 2>(1)
  const [tickets, setTickets] = useState(1)
  const [hold, setHold] = useState<Hold | null>(null)
  const [remaining, setRemaining] = useState(0)
  const [busy, setBusy] = useState(false)
  // Which demo card the buyer picked. The provider is simulated, so the choice
  // decides the outcome and nothing else: no number is typed, nothing is sent.
  const [card, setCard] = useState(DEMO_CARDS[0].number)
  const [error, setError] = useState<string | null>(null)
  const ticketsInput = useRef<HTMLInputElement>(null)
  const confirmButton = useRef<HTMLButtonElement>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const maxTickets = Math.min(event.seats_available, 20)
  const seats = clampTickets(tickets, event.seats_available)
  const total = formatMoney(Number(event.ticket_price) * seats)
  const expired = hold !== null && remaining === 0

  function release() {
    if (hold && hold.status === 'held') {
      // Best effort: an unreleased hold expires on its own.
      void api.releaseHold(hold.id).catch(() => {})
    }
  }

  function close() {
    release()
    onClose()
  }

  // A dialog opened from the keyboard should receive the keyboard, Escape is the
  // expected way out, and focus goes back where it came from on close.
  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null
    ticketsInput.current?.focus()
    function onKeyDown(keyEvent: KeyboardEvent) {
      if (keyEvent.key === 'Escape') {
        keyEvent.stopPropagation()
        close()
        return
      }
      if (keyEvent.key !== 'Tab' || !dialog.current) return
      // Keep Tab inside the dialog: a modal that lets focus escape behind the
      // overlay is a modal only visually.
      const focusable = dialog.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), a[href]',
      )
      if (focusable.length === 0) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (!keyEvent.shiftKey && document.activeElement === last) {
        keyEvent.preventDefault()
        first.focus()
      } else if (keyEvent.shiftKey && document.activeElement === first) {
        keyEvent.preventDefault()
        last.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      previouslyFocused?.focus?.()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onClose, hold])

  useEffect(() => {
    if (step === 2) confirmButton.current?.focus()
  }, [step])

  // The clock is read from the hold's own expiry, not counted down locally, so a
  // backgrounded tab shows the truth when it comes back.
  useEffect(() => {
    if (!hold) return
    setRemaining(secondsLeft(hold))
    const timer = window.setInterval(() => setRemaining(secondsLeft(hold)), 1000)
    return () => window.clearInterval(timer)
  }, [hold])

  async function startCheckout() {
    setBusy(true)
    setError(null)
    try {
      const created = await api.createHold(event.id, seats)
      setHold(created)
      setStep(2)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not hold those seats.')
    } finally {
      setBusy(false)
    }
  }

  async function confirm() {
    if (!hold) return
    setBusy(true)
    setError(null)
    try {
      const booking = await api.confirmHold(hold.id, card)
      onBooked(booking)
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not book those seats.')
    } finally {
      setBusy(false)
    }
  }

  function back() {
    release()
    setHold(null)
    setStep(1)
  }

  return (
    <div className="fixed inset-0 z-20 flex items-end justify-center bg-ink/50 p-0 sm:items-center sm:p-4">
      <div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="booking-title"
        className="w-full max-w-md rounded-t-card bg-surface sm:rounded-card"
      >
        <div className="border-b border-line px-5 pb-4 pt-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.08em] text-muted">
                Step {step} of 2
              </p>
              <h2 id="booking-title" className="mt-1 text-lg font-semibold">
                {step === 1 ? 'Choose seats' : 'Review booking'}
              </h2>
            </div>
            <button
              type="button"
              onClick={close}
              className="rounded-lg px-2 py-1 text-sm text-muted hover:text-ink"
              aria-label="Close booking dialog"
            >
              Close
            </button>
          </div>
          <div className="mt-3 flex gap-1.5" aria-hidden="true">
            <span className="h-1 flex-1 rounded-full bg-accent" />
            <span className={`h-1 flex-1 rounded-full ${step === 2 ? 'bg-accent' : 'bg-line'}`} />
          </div>
        </div>

        <div className="px-5 py-4">
          <p className="text-sm font-medium text-ink">{event.name}</p>
          <p className="mt-0.5 text-sm text-muted">
            {event.venue} · {formatMoney(event.ticket_price)} per ticket
          </p>

          {step === 1 ? (
            <div className="mt-4">
              <label className="block text-sm font-medium" htmlFor="tickets">
                Tickets (max {maxTickets})
              </label>
              <div className="mt-2 flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setTickets((current) => clampTickets(current - 1, event.seats_available))}
                  className="h-10 w-10 rounded-lg border border-line text-lg leading-none"
                  aria-label="One fewer ticket"
                >
                  −
                </button>
                <input
                  id="tickets"
                  ref={ticketsInput}
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={maxTickets}
                  value={tickets}
                  onChange={(changeEvent) =>
                    setTickets(clampTickets(Number(changeEvent.target.value), event.seats_available))
                  }
                  className="h-10 w-16 rounded-lg border border-line px-3 text-center"
                />
                <button
                  type="button"
                  onClick={() => setTickets((current) => clampTickets(current + 1, event.seats_available))}
                  className="h-10 w-10 rounded-lg border border-line text-lg leading-none"
                  aria-label="One more ticket"
                >
                  +
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="mt-4 rounded-lg border border-dashed border-line-strong px-3 py-2">
                <label className="block text-sm">
                  <span className="font-medium text-ink">Payment</span>
                  <span className="text-muted"> · simulated, no money moves</span>
                  <select
                    value={card}
                    onChange={(changeEvent) => setCard(changeEvent.target.value)}
                    className="mt-1 w-full rounded-lg border border-line px-2 py-1 text-sm"
                    data-testid="demo-card"
                  >
                    {DEMO_CARDS.map((option) => (
                      <option key={option.number} value={option.number}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
                <p className="mt-1 text-xs text-muted">
                  This demo has no payment provider. Nothing is charged and no card details are
                  collected; the card you pick decides the outcome so a decline can be seen.
                </p>
              </div>
              <dl className="mt-4 divide-y divide-line rounded-lg border border-line">
                <div className="flex justify-between px-3 py-2 text-sm">
                  <dt className="text-muted">Seats</dt>
                  <dd className="font-medium">{seats}</dd>
                </div>
                <div className="flex justify-between px-3 py-2 text-sm">
                  <dt className="text-muted">Price each</dt>
                  <dd className="font-medium">{formatMoney(event.ticket_price)}</dd>
                </div>
                <div className="flex justify-between px-3 py-2 text-sm">
                  <dt className="text-muted">Total</dt>
                  <dd className="font-semibold">{total}</dd>
                </div>
              </dl>
              <p
                className={`mt-3 rounded-lg px-3 py-2 text-sm ${expired ? 'bg-line/50 text-ink' : 'bg-accent-soft text-accent-strong'}`}
                role="status"
                aria-live="polite"
                data-testid="hold-clock"
              >
                {expired
                  ? 'That hold expired and the seats went back. Start again to reserve them.'
                  : `Seats held for you: ${clock(remaining)} left to confirm.`}
              </p>
            </>
          )}

          {error && (
            <p className="mt-3 rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger" role="alert">
              {error}
            </p>
          )}
        </div>

        <div className="flex items-center justify-between gap-3 border-t border-line px-5 py-4">
          <p className="text-sm text-muted" aria-live="polite" data-testid="running-total">
            <span className="font-semibold text-ink">{seats}</span> seat{seats === 1 ? '' : 's'} ·{' '}
            <span className="font-semibold text-ink">{total}</span>
          </p>
          <div className="flex gap-2">
            {step === 2 && (
              <button
                type="button"
                onClick={back}
                className="rounded-lg border border-line px-4 py-2 text-sm"
              >
                {expired ? 'Start again' : 'Back'}
              </button>
            )}
            {step === 1 ? (
              <button
                type="button"
                onClick={startCheckout}
                disabled={busy}
                className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:bg-line-strong disabled:text-ink-soft"
              >
                {busy ? 'Holding seats…' : 'Continue'}
              </button>
            ) : (
              <button
                ref={confirmButton}
                type="button"
                onClick={confirm}
                disabled={busy || expired}
                className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:bg-line-strong disabled:text-ink-soft"
              >
                {busy ? 'Booking…' : 'Confirm booking'}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
