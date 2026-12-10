import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'

/** Spending a reset link: a new password, typed twice, and nothing else on the page. */
export function ResetPassword() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [done, setDone] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (!token) {
    return (
      <section className="mx-auto mt-16 w-full max-w-sm rounded-card border border-line bg-surface p-6">
        <h1 className="text-xl font-semibold">That link is incomplete</h1>
        <p className="mt-2 text-sm text-ink-soft">
          The address is missing its token, which usually means it was cut short when it was
          copied. Ask for a new link.
        </p>
        <Link to="/forgot-password" className="mt-4 inline-block text-sm font-medium text-accent underline">
          Send me a new link
        </Link>
      </section>
    )
  }

  if (done) {
    return (
      <section className="mx-auto mt-16 w-full max-w-sm rounded-card border border-line bg-surface p-6">
        <h1 className="text-xl font-semibold">Your password is set</h1>
        <p className="mt-2 text-sm text-ink-soft">
          Every other session on this account has been signed out. Sign in with the new password.
        </p>
        <Link to="/login" className="mt-4 inline-block text-sm font-medium text-accent underline">
          Sign in
        </Link>
      </section>
    )
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (password !== again) {
      setError('The two passwords do not match.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      await api.confirmPasswordReset(token, password)
      setDone(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That link could not be used.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto mt-16 w-full max-w-sm rounded-card border border-line bg-surface p-6">
      <h1 className="text-xl font-semibold">Set a new password</h1>
      <label className="mt-4 block text-sm font-medium" htmlFor="password">New password</label>
      <input
        id="password"
        type="password"
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2"
      />
      <label className="mt-3 block text-sm font-medium" htmlFor="again">Type it again</label>
      <input
        id="again"
        type="password"
        required
        value={again}
        onChange={(e) => setAgain(e.target.value)}
        className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2"
      />
      {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
      <button
        type="submit"
        disabled={busy}
        className="mt-5 w-full rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:bg-line-strong"
      >
        {busy ? 'Saving…' : 'Set the password'}
      </button>
    </form>
  )
}
