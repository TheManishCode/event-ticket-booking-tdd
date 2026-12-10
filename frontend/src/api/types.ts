export type Role = 'user' | 'admin'

export interface User {
  id: string
  email: string
  role: Role
  /** Whether a second factor is on for this account. */
  mfa_enabled: boolean
}

/**
 * What a correct password buys on an account with two-step on: a receipt, not a
 * session. There is deliberately no access token here.
 */
export interface MfaChallenge {
  mfa_required: true
  challenge_token: string
}

export interface AuthResponse {
  access_token: string
  token_type: string
  expires_in: number
  user: User
}

export interface Event {
  id: string
  event_code: string
  name: string
  venue: string
  /** The zone every time for this event is shown in. */
  timezone: string
  category: string
  starts_at: string
  ticket_price: string | number
  seats_total: number
  seats_available: number
}

export interface Booking {
  id: string
  event_id: string
  tickets: number
  unit_price: string | number
  total_price: string | number
  status: 'confirmed' | 'cancelled'
  booked_at: string
  cancelled_at: string | null
}

export interface Hold {
  id: string
  event_id: string
  tickets: number
  unit_price: string | number
  status: 'held' | 'confirmed' | 'released' | 'expired'
  expires_at: string
}

export interface ApiErrorBody {
  error: { code: string; message: string; details?: Record<string, unknown> }
}

export interface Citation {
  source: string
  title: string
  snippet: string
  score: number
}

export interface AskAnswer {
  answer: string
  refused: boolean
  citations: Citation[]
}

export interface TicketLink {
  token: string
  expires_at: string
}

export interface TicketView {
  booking_id: string
  event_name: string
  venue: string
  timezone: string
  starts_at: string
  tickets: number
  status: string
  admitted: boolean
}

export interface AdminBooking {
  id: string
  user_email: string
  tickets: number
  total_price: string | number
  status: 'confirmed' | 'cancelled'
  booked_at: string
  cancelled_at: string | null
  /** Set only when an administrator cancelled it; a customer's own cancel needs no name. */
  cancelled_by: string | null
  admitted_at: string | null
}

export interface ReconcileResult {
  changed: boolean
  available: number
  before: number
}
