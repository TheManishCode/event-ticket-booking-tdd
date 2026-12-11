import type { ApiErrorBody } from './types'

const BASE = import.meta.env.VITE_API_BASE ?? ''

export class ApiError extends Error {
  code: string
  status: number
  details?: Record<string, unknown>

  constructor(status: number, code: string, message: string, details?: Record<string, unknown>) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

let token: string | null = null
let refreshHandler: (() => Promise<string | null>) | null = null

export function setToken(value: string | null) {
  token = value
}

export function getToken() {
  return token
}

/**
 * Register the callback that trades a refresh token for a new access token.
 * The client uses it once per request when the server reports an expired token.
 */
export function setRefreshHandler(handler: (() => Promise<string | null>) | null) {
  refreshHandler = handler
}

async function request<T>(path: string, init: RequestInit = {}, allowRefresh = true): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  if (init.body) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)

  let response: Response
  try {
    // The refresh token is an HttpOnly cookie on this same origin, so the browser
    // only sends it when the request asks to include credentials.
    response = await fetch(`${BASE}${path}`, { ...init, headers, credentials: 'include' })
  } catch {
    // The browser says "Failed to fetch" here, which tells a visitor nothing.
    throw new ApiError(0, 'NETWORK', 'Could not reach the server. Check your connection and try again.')
  }
  if (response.status === 204) return undefined as T

  if (response.status === 401 && allowRefresh && refreshHandler) {
    const refreshed = await refreshHandler()
    if (refreshed) {
      setToken(refreshed)
      return request<T>(path, init, false)
    }
  }

  const text = await response.text()
  let payload: unknown = null
  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      // A proxy or a crash page answers with HTML; do not surface the parser's message.
      throw new ApiError(
        response.status,
        'NOT_JSON',
        'The server did not answer as expected. Try again.',
      )
    }
  }
  if (!response.ok) {
    const body = payload as ApiErrorBody | null
    throw new ApiError(
      response.status,
      body?.error?.code ?? 'UNKNOWN',
      body?.error?.message ?? 'Something went wrong.',
      body?.error?.details,
    )
  }
  return payload as T
}

export const api = {
  register: (email: string, password: string) =>
    // The sign-up answer carries nothing about the account: the same two fields
    // whether the address is new or already has an account here.
    request<{ status: string }>('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  // A password on an account with two-step on comes back as a receipt to spend
  // rather than a session, so the caller has to look at which one it got.
  login: (email: string, password: string) =>
    request<import('./types').AuthResponse | import('./types').MfaChallenge>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  mfaChallenge: (challengeToken: string, code: string) =>
    request<import('./types').AuthResponse>('/api/auth/mfa/challenge', {
      method: 'POST',
      body: JSON.stringify({ challenge_token: challengeToken, code }),
    }),
  mfaSetup: () =>
    request<{ secret: string; otpauth_uri: string }>('/api/auth/mfa/setup', { method: 'POST' }),
  mfaEnable: (code: string) =>
    request<{ recovery_codes: string[] }>('/api/auth/mfa/enable', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
  mfaDisable: (password: string) =>
    request<void>('/api/auth/mfa/disable', {
      method: 'POST',
      body: JSON.stringify({ password }),
    }),
  // Replacing the set costs a code, so a borrowed session cannot mint itself one.
  mfaNewRecoveryCodes: (code: string) =>
    request<{ recovery_codes: string[] }>('/api/auth/mfa/recovery-codes', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
  mfaRecoveryCodesLeft: () =>
    request<{ remaining: number }>('/api/auth/mfa/recovery-codes'),
  me: () =>
    request<{ id: string; email: string; role: 'user' | 'admin'; mfa_enabled: boolean }>(
      '/api/auth/me',
    ),
  // The refresh token is an HttpOnly cookie, so the page never holds it and the
  // request carries no body at all.
  refresh: () =>
    request<import('./types').AuthResponse>('/api/auth/refresh', { method: 'POST' }, false),
  logout: () => request<void>('/api/auth/logout', { method: 'POST' }, false),
  // The server answers the same whether or not the address has an account, so the
  // page can say one thing and mean it.
  requestPasswordReset: (email: string) =>
    request<{ status: string }>('/api/auth/password-reset/request', {
      method: 'POST',
      body: JSON.stringify({ email }),
    }),
  confirmPasswordReset: (token: string, password: string) =>
    request<void>('/api/auth/password-reset/confirm', {
      method: 'POST',
      body: JSON.stringify({ token, password }),
    }),
  listEvents: () => request<import('./types').Event[]>('/api/events'),
  searchEvents: (params: Record<string, string>) =>
    request<import('./types').Event[]>(`/api/events/search?${new URLSearchParams(params)}`),
  book: (eventId: string, tickets: number, idempotencyKey: string) =>
    request<import('./types').Booking>(`/api/events/${eventId}/book`, {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
      body: JSON.stringify({ tickets }),
    }),
  // Seats are held while the customer checks out, so the last seat cannot be
  // sold twice between choosing it and confirming it.
  createHold: (eventId: string, tickets: number) =>
    request<import('./types').Hold>(`/api/events/${eventId}/hold`, {
      method: 'POST',
      body: JSON.stringify({ tickets }),
    }),
  // The card token goes to the provider, never the card number. In this demo the
  // provider is simulated, and the token is one of its demo cards.
  confirmHold: (holdId: string, paymentMethod?: string) =>
    request<import('./types').Booking>(`/api/holds/${holdId}/confirm`, {
      method: 'POST',
      body: JSON.stringify(paymentMethod ? { payment_method: paymentMethod } : {}),
    }),
  releaseHold: (holdId: string) =>
    request<import('./types').Hold>(`/api/holds/${holdId}/release`, { method: 'POST' }),
  myBookings: () => request<import('./types').Booking[]>('/api/bookings/me'),
  cancel: (bookingId: string) =>
    request<import('./types').Booking>(`/api/bookings/${bookingId}/cancel`, { method: 'POST' }),
  createEvent: (payload: Record<string, unknown>) =>
    request<import('./types').Event>('/api/events', { method: 'POST', body: JSON.stringify(payload) }),
  updateEvent: (eventId: string, payload: Record<string, unknown>) =>
    request<import('./types').Event>(`/api/events/${eventId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  addSeats: (eventId: string, seats: number) =>
    request<import('./types').Event>(`/api/events/${eventId}/add-seats`, {
      method: 'POST',
      body: JSON.stringify({ seats }),
    }),
  deleteEvent: (eventId: string) =>
    request<void>(`/api/events/${eventId}`, { method: 'DELETE' }),
  // Administrator views. Managing someone else's booking is not the same power as
  // making one, so there is deliberately no "book for a customer" call here.
  adminEventBookings: (eventId: string) =>
    request<import('./types').AdminBooking[]>(`/api/admin/events/${eventId}/bookings`),
  adminCancelBooking: (bookingId: string, reason: string) =>
    request<import('./types').Booking>(`/api/admin/bookings/${bookingId}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  reconcileEvent: (eventId: string) =>
    request<import('./types').ReconcileResult>(`/api/admin/events/${eventId}/reconcile`, {
      method: 'POST',
    }),
  ask: (question: string) =>
    request<import('./types').AskAnswer>('/api/ask', {
      method: 'POST',
      body: JSON.stringify({ question }),
    }),
  issueTicketLink: (bookingId: string) =>
    request<import('./types').TicketLink>(`/api/bookings/${bookingId}/ticket-link`, {
      method: 'POST',
    }),
  // Reading a pass never spends it: chat apps unfurl links with GET, and a
  // prefetch must not burn a ticket before its owner opens it.
  describeTicket: (token: string) =>
    request<import('./types').TicketView>(`/api/tickets/${encodeURIComponent(token)}`),
  admitTicket: (token: string) =>
    request<import('./types').TicketView>(`/api/tickets/${encodeURIComponent(token)}/admit`, {
      method: 'POST',
    }),
}
