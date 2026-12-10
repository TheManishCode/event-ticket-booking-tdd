import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Event } from '../api/types'
import { BookingDialog } from './BookingDialog'

const event: Event = {
  id: 'e1',
  event_code: 'KATA-1',
  name: 'Kata Live',
  venue: 'Bengaluru',
  category: 'concert',
  starts_at: '2030-01-01T18:30:00+00:00',
  ticket_price: '499.00',
  seats_total: 10,
  seats_available: 10,
}

describe('BookingDialog', () => {
  it('puts the keyboard on the ticket field when it opens', () => {
    render(<BookingDialog event={event} onClose={vi.fn()} onConfirm={vi.fn()} />)

    expect(screen.getByRole('spinbutton', { name: /tickets/i })).toHaveFocus()
  })

  it('closes on Escape so a keyboard user is not trapped', async () => {
    const onClose = vi.fn()
    render(<BookingDialog event={event} onClose={onClose} onConfirm={vi.fn()} />)

    await userEvent.keyboard('{Escape}')

    expect(onClose).toHaveBeenCalled()
  })

  it('keeps the confirm button disabled while a booking is in flight', async () => {
    let release: () => void = () => {}
    const onConfirm = vi.fn(() => new Promise<void>((resolve) => { release = resolve }))
    render(<BookingDialog event={event} onClose={vi.fn()} onConfirm={onConfirm} />)

    await userEvent.click(screen.getByRole('button', { name: /continue/i }))
    const confirm = screen.getByRole('button', { name: /confirm booking/i })
    await userEvent.click(confirm)
    await userEvent.click(confirm)

    expect(onConfirm).toHaveBeenCalledTimes(1)
    release()
  })
})

describe('BookingDialog steps', () => {
  it('shows the running total before asking for confirmation', async () => {
    render(<BookingDialog event={event} onClose={vi.fn()} onConfirm={vi.fn()} />)

    await userEvent.click(screen.getByRole('button', { name: 'One more ticket' }))

    expect(screen.getByTestId('running-total')).toHaveTextContent('2 seats')
    expect(screen.getByTestId('running-total')).toHaveTextContent('₹998.00')
    expect(screen.getByText('Step 1 of 2')).toBeInTheDocument()
  })

  it('moves to a review step and back without losing the seat count', async () => {
    render(<BookingDialog event={event} onClose={vi.fn()} onConfirm={vi.fn()} />)

    await userEvent.click(screen.getByRole('button', { name: 'One more ticket' }))
    await userEvent.click(screen.getByRole('button', { name: /continue/i }))

    expect(screen.getByText('Step 2 of 2')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /confirm booking/i })).toHaveFocus()

    await userEvent.click(screen.getByRole('button', { name: /back/i }))

    expect(screen.getByRole('spinbutton', { name: /tickets/i })).toHaveValue(2)
  })
})
