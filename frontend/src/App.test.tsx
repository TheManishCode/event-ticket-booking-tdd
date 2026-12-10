import { act, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

const auth = {
  user: null as { id: string; email: string; role: 'user' | 'admin' } | null,
  restoring: false,
}

vi.mock('./auth/AuthContext', () => ({
  useAuth: () => ({
    user: auth.user,
    restoring: auth.restoring,
    sessionEnded: false,
    signOutFailed: false,
    signIn: vi.fn(),
    signUp: vi.fn(),
    signOut: vi.fn(),
  }),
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

async function renderApp(path = '/') {
  await act(async () => {
    render(
      <MemoryRouter initialEntries={[path]}>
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

describe('a page that needs a session, opened by a returning customer', () => {
  it('waits for the session to be restored instead of bouncing to the sign-in form', async () => {
    // The hard load a bookmark makes: no user yet, and the refresh has not answered.
    auth.user = null
    auth.restoring = true
    await renderApp('/bookings')

    expect(screen.getByRole('status')).toHaveTextContent(/restoring your session/i)
    expect(screen.queryByRole('heading', { name: /sign in/i })).not.toBeInTheDocument()
  })

  it('shows My bookings once the restored session arrives', async () => {
    auth.user = { id: 'u1', email: 'asha@kata.dev', role: 'user' }
    auth.restoring = false
    await renderApp('/bookings')

    expect(await screen.findByRole('heading', { name: /my bookings/i })).toBeInTheDocument()
  })

  it('still sends a visitor with no session to the sign-in form', async () => {
    auth.user = null
    auth.restoring = false
    await renderApp('/bookings')

    expect(await screen.findByRole('heading', { name: /sign in/i })).toBeInTheDocument()
  })
})

describe('a URL that matches no route', () => {
  it('says the page does not exist instead of rendering nothing', async () => {
    auth.user = null
    auth.restoring = false
    await renderApp('/tickets/')

    expect(await screen.findByRole('heading', { name: /that page does not exist/i })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /back to events/i })).toHaveAttribute('href', '/')
  })
})
