import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Booking, Event, Hold } from '../api/types'
import { api } from '../api/client'
import { BookingDialog } from './BookingDialog'

const event: Event = {
  id: 'e1',
  event_code: 'KATA-1',
  name: 'Kata Live',
  venue: 'Bengaluru',
  timezone: 'Asia/Kolkata',
  category: 'concert',
  starts_at: '2030-01-01T18:30:00+00:00',
  ticket_price: '499.00',
  seats_total: 10,
  seats_available: 10,
}

function holdExpiringIn(seconds: number): Hold {
  return {
    id: 'h1',
    event_id: 'e1',
    tickets: 1,
    unit_price: '499.00',
    status: 'held',
    expires_at: new Date(Date.now() + seconds * 1000).toISOString(),
  }
}

const booking: Booking = {
  id: 'b1',
  event_id: 'e1',
  tickets: 1,
  unit_price: '499.00',
  total_price: '499.00',
  status: 'confirmed',
  booked_at: '2026-12-11T01:00:00+00:00',
  cancelled_at: null,
}

beforeEach(() => {
  vi.spyOn(api, 'createHold').mockResolvedValue(holdExpiringIn(600))
  vi.spyOn(api, 'confirmHold').mockResolvedValue(booking)
  vi.spyOn(api, 'releaseHold').mockResolvedValue({ ...holdExpiringIn(600), status: 'released' })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('the checkout dialog', () => {
  it('takes a hold before it asks for confirmation and shows the time left', async () => {
    render(<BookingDialog event={event} onClose={() => {}} onBooked={() => {}} />)

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))

    await waitFor(() => expect(api.createHold).toHaveBeenCalledWith('e1', 1))
    const clock = await screen.findByTestId('hold-clock')
    expect(clock.textContent).toMatch(/Seats held for you: 9:5\d left to confirm\./)
  })

  it('confirms the hold rather than booking blind', async () => {
    const onBooked = vi.fn()
    render(<BookingDialog event={event} onClose={() => {}} onBooked={onBooked} />)

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByTestId('hold-clock')
    await userEvent.click(screen.getByRole('button', { name: 'Confirm booking' }))

    // The card the buyer picked travels with the confirm: it is the demo
    // provider's instrument, and it decides whether the charge succeeds.
    await waitFor(() =>
      expect(api.confirmHold).toHaveBeenCalledWith('h1', '4242424242424242'),
    )
    expect(onBooked).toHaveBeenCalledWith(booking)
    // A confirmed hold is spent, so closing must not try to release it.
    expect(api.releaseHold).not.toHaveBeenCalled()
  })

  it('says the payment is simulated and offers the demo cards', async () => {
    render(<BookingDialog event={event} onClose={() => {}} onBooked={() => {}} />)
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByTestId('hold-clock')

    const cards = screen.getByTestId('demo-card')
    expect(cards.textContent).toContain('declined')
    expect(screen.getByText(/no money moves/i)).toBeTruthy()
  })

  it('puts the seats back when the customer closes the dialog', async () => {
    const onClose = vi.fn()
    render(<BookingDialog event={event} onClose={onClose} onBooked={() => {}} />)

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByTestId('hold-clock')
    await userEvent.click(screen.getByRole('button', { name: 'Close booking dialog' }))

    await waitFor(() => expect(api.releaseHold).toHaveBeenCalledWith('h1'))
    expect(onClose).toHaveBeenCalled()
  })

  it('puts the seats back when the customer goes back to change the quantity', async () => {
    render(<BookingDialog event={event} onClose={() => {}} onBooked={() => {}} />)

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByTestId('hold-clock')
    await userEvent.click(screen.getByRole('button', { name: 'Back' }))

    await waitFor(() => expect(api.releaseHold).toHaveBeenCalledWith('h1'))
    expect(screen.getByRole('button', { name: 'Continue' })).toBeTruthy()
  })

  it('refuses to confirm once the hold has run out and says why', async () => {
    vi.spyOn(api, 'createHold').mockResolvedValue(holdExpiringIn(1))
    render(<BookingDialog event={event} onClose={() => {}} onBooked={() => {}} />)

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    const clock = await screen.findByTestId('hold-clock')
    await waitFor(() => expect(clock.textContent).toMatch(/hold expired/i), { timeout: 4000 })

    expect(screen.getByRole('button', { name: 'Confirm booking' })).toHaveProperty('disabled', true)
    expect(api.confirmHold).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Start again' })).toBeTruthy()
  })
})
