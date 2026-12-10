import { act, render, screen, waitFor } from '@testing-library/react'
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

  it('does not tell a first-time visitor their session ended', async () => {
    // A cold visit has no cookie and nothing to restore. The events page is the
    // first screen a stranger sees, and it must not open with an apology.
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify({ error: { code: 'INVALID_TOKEN', message: 'no' } }), {
            status: 401,
          }),
      ),
    )

    renderApp()

    expect(await screen.findByTestId('restoring')).toHaveTextContent('false')
    expect(screen.getByTestId('ended')).toHaveTextContent('false')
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

describe('a session that ends elsewhere', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('signs this tab out on its next request instead of retrying forever', async () => {
    const fetchMock = vi
      .fn()
      // first load: the session is alive
      .mockResolvedValueOnce(new Response(JSON.stringify(session), { status: 200 }))
      // the next request: the session was revoked in another tab or by an admin
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: { code: 'SESSION_REVOKED', message: 'Your session has ended. Please sign in again.' },
          }),
          { status: 401 },
        ),
      )
      // the refresh that follows: the cookie is dead too
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ error: { code: 'INVALID_TOKEN', message: 'no' } }), {
          status: 401,
        }),
      )
    vi.stubGlobal('fetch', fetchMock)

    renderApp()
    expect(await screen.findByText('asha@example.com')).toBeInTheDocument()

    const { api } = await import('../api/client')
    await expect(api.myBookings()).rejects.toBeInstanceOf(Error)

    expect(await screen.findByTestId('user')).toHaveTextContent('none')
    expect(screen.getByTestId('ended')).toHaveTextContent('true')
    // One refresh attempt, not a loop: a revoked session cannot be refreshed.
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })
})

function SignOutProbe() {
  const { user, signOut, signOutFailed } = useAuth()
  return (
    <div>
      <span data-testid="user">{user?.email ?? 'none'}</span>
      <span data-testid="failed">{String(signOutFailed)}</span>
      <button type="button" onClick={() => void signOut()}>
        Sign out
      </button>
    </div>
  )
}

describe('signing out', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('ends the session the page was using, so the captured token stops working', async () => {
    // A server that ends a session only when the request names it: a bearer, a
    // body token, or the cookie. A call with none of the three ends nothing,
    // which is exactly the bug: the interface signed out and the session did not.
    const live = new Set(['access-1'])
    const calls: { url: string; init: RequestInit }[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        calls.push({ url, init })
        const bearer = new Headers(init.headers).get('authorization')?.replace('Bearer ', '')
        if (url === '/api/auth/refresh') {
          return new Response(JSON.stringify(session), { status: 200 })
        }
        if (url === '/api/auth/logout') {
          if (bearer) live.delete(bearer)
          return new Response(null, { status: 204 })
        }
        if (url === '/api/auth/me') {
          if (bearer && live.has(bearer)) {
            return new Response(JSON.stringify(session.user), { status: 200 })
          }
          return new Response(
            JSON.stringify({
              error: { code: 'SESSION_REVOKED', message: 'That session has ended.' },
            }),
            { status: 401 },
          )
        }
        return new Response('{}', { status: 200 })
      }),
    )

    render(
      <AuthProvider refreshChannelFactory={soloTab}>
        <SignOutProbe />
      </AuthProvider>,
    )
    expect(await screen.findByText('asha@example.com')).toBeInTheDocument()

    await act(async () => {
      screen.getByRole('button', { name: /sign out/i }).click()
    })
    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('none'))

    const logout = calls.find((call) => call.url === '/api/auth/logout')
    expect(logout).toBeDefined()
    // The token has to be attached while the request goes out, and the cookie has
    // to ride along as the backstop for a client that no longer has one.
    expect(new Headers(logout!.init.headers).get('authorization')).toBe('Bearer access-1')
    expect(logout!.init.credentials).toBe('include')

    // The auditor's move: keep the token the page was using and replay it.
    const replayed = await fetch('/api/auth/me', {
      headers: { Authorization: 'Bearer access-1' },
      credentials: 'include',
    })
    expect(replayed.status).toBe(401)
    expect((await replayed.json()).error.code).toBe('SESSION_REVOKED')
  })

  it('keeps the person signed in and says so when signing out does not reach the server', async () => {
    let logouts = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url === '/api/auth/refresh') {
          return new Response(JSON.stringify(session), { status: 200 })
        }
        if (url === '/api/auth/logout') {
          logouts += 1
          throw new TypeError('Failed to fetch')
        }
        return new Response('{}', { status: 200 })
      }),
    )

    render(
      <AuthProvider refreshChannelFactory={soloTab}>
        <SignOutProbe />
      </AuthProvider>,
    )
    expect(await screen.findByText('asha@example.com')).toBeInTheDocument()

    await act(async () => {
      screen.getByRole('button', { name: /sign out/i }).click()
    })

    // Retried once, then honest: a signed-out page over a live session is the lie.
    await waitFor(() => expect(screen.getByTestId('failed')).toHaveTextContent('true'))
    expect(logouts).toBe(2)
    expect(screen.getByTestId('user')).toHaveTextContent('asha@example.com')
  })
})
