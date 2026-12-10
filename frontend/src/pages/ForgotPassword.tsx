import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'

/**
 * Asking for a reset link.
 *
 * The page says the same thing whatever the server was told, because the server
 * answers the same thing whether or not the address has an account: a page that
 * said "no such account" would hand back the lookup the API refuses to give.
 */
export function ForgotPassword() {
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.requestPasswordReset(email)
      setSent(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send that just now.')
    } finally {
      setBusy(false)
    }
  }

  if (sent) {
    return (
      <section className="mx-auto mt-16 w-full max-w-sm rounded-card border border-line bg-surface p-6">
        <h1 className="text-xl font-semibold">Check your email</h1>
        <p className="mt-2 text-sm text-ink-soft">
          If that address has an account, a reset link is on its way. The link works once and
          expires in 30 minutes.
        </p>
        <Link to="/login" className="mt-4 inline-block text-sm font-medium text-accent underline">
          Back to sign in
        </Link>
      </section>
    )
  }

  return (
    <form onSubmit={submit} className="mx-auto mt-16 w-full max-w-sm rounded-card border border-line bg-surface p-6">
      <h1 className="text-xl font-semibold">Forgot your password?</h1>
      <p className="mt-2 text-sm text-ink-soft">
        Enter the address you signed up with and we will send a link to set a new password.
      </p>
      <label className="mt-4 block text-sm font-medium" htmlFor="email">Email</label>
      <input
        id="email"
        type="email"
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2"
      />
      {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
      <button
        type="submit"
        disabled={busy}
        className="mt-5 w-full rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:bg-line-strong"
      >
        {busy ? 'Sending…' : 'Send the link'}
      </button>
      <p className="mt-4 text-sm text-ink-soft">
        Remembered it? <Link to="/login" className="text-accent underline">Sign in</Link>
      </p>
    </form>
  )
}
