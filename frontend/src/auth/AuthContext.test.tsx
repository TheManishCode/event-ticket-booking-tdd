import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider, useAuth } from './AuthContext'

/** One tab, no channel: the real refresh path, with no coordination to observe. */
const soloTab = () => null

function Probe() {
  const { user, sessionEnded, restoring } = useAuth()
  return (
    <div>
      <span data-testid="user">{user?.email ?? 'none'}</span>
      <span data-testid="ended">{String(sessionEnded)}</span>
      <span data-testid="restoring">{String(restoring)}</span>
    </div>
  )
}

function renderApp(refreshChannelFactory = soloTab) {
  return render(
    <AuthProvider refreshChannelFactory={refreshChannelFactory}>
      <Probe />
    </AuthProvider>,
  )
}

const session = {
  access_token: 'access-1',
  token_type: 'bearer',
  expires_in: 900,
  user: { id: 'u1', email: 'asha@example.com', role: 'user' },
}

describe('restoring a session on load', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('signs the user back in from the cookie without them doing anything', async () => {
    // The refresh token is an HttpOnly cookie the page cannot read, so the only
    // way to know a session exists after a reload is to ask the server.
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(session), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    renderApp()

    expect(await screen.findByText('asha@example.com')).toBeInTheDocument()
    expect(screen.getByTestId('restoring')).toHaveTextContent('false')
    const [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(path).toBe('/api/auth/refresh')
    expect(init.body).toBeUndefined()
  })

  it('lands on signed out with an explanation when the session cannot be restored', async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ error: { code: 'INVALID_TOKEN', message: 'no' } }), {
          status: 401,
        }),
    )
    vi.stubGlobal('fetch', fetchMock)

    renderApp()

    expect(await screen.findByTestId('user')).toHaveTextContent('none')
    expect(screen.getByTestId('restoring')).toHaveTextContent('false')
  })

  it('finishes restoring even when the network is gone, rather than spinning', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )

    renderApp()

    expect(await screen.findByTestId('restoring')).toHaveTextContent('false')
    expect(screen.getByTestId('user')).toHaveTextContent('none')
  })
})
