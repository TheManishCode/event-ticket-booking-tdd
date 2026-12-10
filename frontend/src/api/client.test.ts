import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, setRefreshHandler, setToken } from './client'

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const expired = { error: { code: 'TOKEN_EXPIRED', message: 'Your session has expired.' } }

describe('api client session handling', () => {
  beforeEach(() => setToken('expired-token'))
  afterEach(() => {
    setToken(null)
    setRefreshHandler(null)
    vi.unstubAllGlobals()
  })

  it('refreshes once and replays the request with the new token', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(401, expired))
      .mockResolvedValueOnce(jsonResponse(200, []))
    vi.stubGlobal('fetch', fetchMock)
    setRefreshHandler(async () => 'fresh-token')

    await expect(api.myBookings()).resolves.toEqual([])

    expect(fetchMock).toHaveBeenCalledTimes(2)
    const headers = new Headers(fetchMock.mock.calls[1][1].headers as HeadersInit)
    expect(headers.get('Authorization')).toBe('Bearer fresh-token')
  })

  it('gives up after one refresh attempt instead of looping', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(401, expired))
    vi.stubGlobal('fetch', fetchMock)
    const handler = vi.fn(async () => 'still-bad')
    setRefreshHandler(handler)

    await expect(api.myBookings()).rejects.toThrow('Your session has expired.')

    expect(handler).toHaveBeenCalledTimes(1)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('sends an event update as a PUT to that event', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, { id: 'e1' }))
    vi.stubGlobal('fetch', fetchMock)

    await api.updateEvent('e1', { name: 'Renamed' })

    expect(fetchMock.mock.calls[0][0]).toContain('/api/events/e1')
    expect(fetchMock.mock.calls[0][1].method).toBe('PUT')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string)).toEqual({ name: 'Renamed' })
  })

  it('reports the server message when no refresh is available', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(401, expired)))

    await expect(api.myBookings()).rejects.toThrow('Your session has expired.')
  })

  it('turns a network failure into a sentence a person can act on', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

    await expect(api.listEvents()).rejects.toThrow(
      'Could not reach the server. Check your connection and try again.',
    )
  })

  it('does not leak a JSON parse error when a proxy returns a page', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response('<html>502 Bad Gateway</html>', {
          status: 502,
          headers: { 'Content-Type': 'text/html' },
        }),
      ),
    )

    await expect(api.listEvents()).rejects.toThrow('The server did not answer as expected. Try again.')
  })
})
