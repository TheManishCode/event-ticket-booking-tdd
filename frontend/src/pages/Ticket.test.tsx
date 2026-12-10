import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api } from '../api/client'
import { Ticket } from './Ticket'

const shown = {
  booking_id: 'b1c2d3e4-0000-0000-0000-000000000000',
  event_name: 'Kata Live',
  venue: 'Bengaluru',
  timezone: 'Asia/Kolkata',
  starts_at: '2030-01-01T18:30:00+00:00',
  tickets: 2,
  status: 'confirmed',
  admitted: false,
}

function renderTicket() {
  return render(
    <MemoryRouter initialEntries={['/tickets/tok-123']}>
      <Routes>
        <Route path="/tickets/:token" element={<Ticket />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('the admission page', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows the pass without spending it', async () => {
    const describeTicket = vi.spyOn(api, 'describeTicket').mockResolvedValue(shown)
    const admitTicket = vi.spyOn(api, 'admitTicket')

    renderTicket()

    expect(await screen.findByText('Kata Live')).toBeInTheDocument()
    expect(screen.getByText('Ready to admit')).toBeInTheDocument()
    expect(describeTicket).toHaveBeenCalledWith('tok-123')
    expect(admitTicket).not.toHaveBeenCalled()
  })

  it('spends the link only when the button is pressed', async () => {
    vi.spyOn(api, 'describeTicket').mockResolvedValue(shown)
    const admitTicket = vi.spyOn(api, 'admitTicket').mockResolvedValue({ ...shown, admitted: true })

    renderTicket()
    await screen.findByText('Kata Live')

    await userEvent.click(screen.getByRole('button', { name: 'Use this ticket' }))

    expect(admitTicket).toHaveBeenCalledWith('tok-123')
    expect(await screen.findByText('Admitted')).toBeInTheDocument()
    expect(screen.getByText(/will not admit anyone again/)).toBeInTheDocument()
  })

  it('says plainly when a link has already been used', async () => {
    vi.spyOn(api, 'describeTicket').mockResolvedValue({ ...shown, admitted: true })

    renderTicket()

    expect(await screen.findByText('Admitted')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Use this ticket' })).not.toBeInTheDocument()
  })
  it('says a cancelled booking cannot admit anyone, and offers no button', async () => {
    vi.spyOn(api, 'describeTicket').mockResolvedValue({ ...shown, status: 'cancelled' })

    renderTicket()

    expect(await screen.findByText('Booking cancelled')).toBeInTheDocument()
    expect(screen.getByText(/cannot admit anyone/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Use this ticket' })).not.toBeInTheDocument()
  })

  it('says the event has started rather than offering to admit', async () => {
    vi.spyOn(api, 'describeTicket').mockResolvedValue({
      ...shown,
      starts_at: '2020-01-01T18:30:00+00:00',
    })

    renderTicket()

    expect(await screen.findByText('Event started')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Use this ticket' })).not.toBeInTheDocument()
  })

  it('shows the server refusal when the door says the booking was cancelled', async () => {
    vi.spyOn(api, 'describeTicket').mockResolvedValue(shown)
    vi.spyOn(api, 'admitTicket').mockRejectedValue(
      new ApiError(409, 'booking_cancelled', 'This booking was cancelled, so it cannot admit anyone.'),
    )

    renderTicket()
    await userEvent.click(await screen.findByRole('button', { name: 'Use this ticket' }))

    expect(await screen.findByText('This booking was cancelled')).toBeInTheDocument()
    expect(screen.getByText('Nobody can be admitted with this ticket.')).toBeInTheDocument()
  })
})
