import { act, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

const auth = { user: null as { id: string; email: string; role: 'user' | 'admin' } | null }

vi.mock('./auth/AuthContext', () => ({
  useAuth: () => ({ user: auth.user, signIn: vi.fn(), signUp: vi.fn(), signOut: vi.fn() }),
}))

vi.mock('./api/client', () => ({
  api: {
    listEvents: vi.fn().mockResolvedValue([]),
    searchEvents: vi.fn().mockResolvedValue([]),
    myBookings: vi.fn().mockResolvedValue([]),
    ask: vi.fn(),
  },
  setToken: vi.fn(),
  setRefreshHandler: vi.fn(),
}))

import App from './App'

async function renderApp() {
  await act(async () => {
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    )
  })
}

describe('the navigation', () => {
  it('does not offer My bookings to an administrator', async () => {
    auth.user = { id: 'a1', email: 'admin@kata.dev', role: 'admin' }
    await renderApp()

    expect(screen.queryAllByRole('link', { name: /my bookings/i })).toHaveLength(0)
    expect(screen.queryAllByRole('link', { name: /bookings/i })).toHaveLength(0)
    expect(screen.getAllByRole('link', { name: /admin/i }).length).toBeGreaterThan(0)
  })

  it('offers My bookings to a buyer and not the admin pages', async () => {
    auth.user = { id: 'u1', email: 'asha@kata.dev', role: 'user' }
    await renderApp()

    expect(screen.getAllByRole('link', { name: /my bookings|bookings/i }).length).toBeGreaterThan(0)
    expect(screen.queryAllByRole('link', { name: /^admin$/i })).toHaveLength(0)
  })

  it('shows neither when nobody is signed in', async () => {
    auth.user = null
    await renderApp()

    expect(screen.queryAllByRole('link', { name: /bookings/i })).toHaveLength(0)
  })
})
