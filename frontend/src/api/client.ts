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

export function setToken(value: string | null) {
  token = value
}

export function getToken() {
  return token
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  if (init.body) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(`${BASE}${path}`, { ...init, headers })
  if (response.status === 204) return undefined as T

  const text = await response.text()
  const payload = text ? JSON.parse(text) : null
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
    request<{ id: string; email: string; role: string }>('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  login: (email: string, password: string) =>
    request<{ access_token: string; user: { id: string; email: string; role: 'user' | 'admin' } }>(
      '/api/auth/login',
      { method: 'POST', body: JSON.stringify({ email, password }) },
    ),
  me: () => request<{ id: string; email: string; role: 'user' | 'admin' }>('/api/auth/me'),
  listEvents: () => request<import('./types').Event[]>('/api/events'),
  searchEvents: (params: Record<string, string>) =>
    request<import('./types').Event[]>(`/api/events/search?${new URLSearchParams(params)}`),
  book: (eventId: string, tickets: number, idempotencyKey: string) =>
    request<import('./types').Booking>(`/api/events/${eventId}/book`, {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
      body: JSON.stringify({ tickets }),
    }),
  myBookings: () => request<import('./types').Booking[]>('/api/bookings/me'),
  cancel: (bookingId: string) =>
    request<import('./types').Booking>(`/api/bookings/${bookingId}/cancel`, { method: 'POST' }),
  createEvent: (payload: Record<string, unknown>) =>
    request<import('./types').Event>('/api/events', { method: 'POST', body: JSON.stringify(payload) }),
  addSeats: (eventId: string, seats: number) =>
    request<import('./types').Event>(`/api/events/${eventId}/add-seats`, {
      method: 'POST',
      body: JSON.stringify({ seats }),
    }),
  deleteEvent: (eventId: string) =>
    request<void>(`/api/events/${eventId}`, { method: 'DELETE' }),
}
