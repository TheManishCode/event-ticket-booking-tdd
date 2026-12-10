import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'

export function Login() {
  const { signIn, signInSecondFactor } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [challenge, setChallenge] = useState<string | null>(null)
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const outcome = await signIn(email, password)
      if (outcome.mfaRequired) {
        // The password was right and a second factor is still owed. Nothing about
        // the account is being kept from them here: they have already proved the
        // password, and this step is the point of two-step sign-in.
        setChallenge(outcome.challengeToken)
        return
      }
      navigate('/')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not sign in.')
    } finally {
      setBusy(false)
    }
  }

  async function submitCode(event: React.FormEvent) {
    event.preventDefault()
    if (!challenge) return
    setBusy(true)
    setError(null)
    try {
      await signInSecondFactor(challenge, code)
      navigate('/')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That code was not accepted.')
      setCode('')
    } finally {
      setBusy(false)
    }
  }

  if (challenge) {
    return (
      <form onSubmit={submitCode} className="mx-auto mt-16 w-full max-w-sm rounded-card border border-line bg-surface p-6">
        <h1 className="text-xl font-semibold">One more step</h1>
        <p className="mt-2 text-sm text-ink-soft">
          Enter the six-digit code from your authenticator app. If your phone is not to hand,
          use one of the recovery codes you saved.
        </p>
        <label className="mt-4 block text-sm font-medium" htmlFor="code">
          Code
        </label>
        <input
          id="code"
          autoFocus
          autoComplete="one-time-code"
          inputMode="text"
          required
          value={code}
          onChange={(e) => setCode(e.target.value)}
          className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2 tracking-widest"
        />
        {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
        <button
          type="submit"
          disabled={busy}
          className="mt-5 w-full rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:bg-line-strong"
        >
          {busy ? 'Checking…' : 'Finish signing in'}
        </button>
        <button
          type="button"
          onClick={() => {
            setChallenge(null)
            setCode('')
            setError(null)
          }}
          className="mt-3 w-full text-sm text-ink-soft underline"
        >
          Use a different account
        </button>
      </form>
    )
  }

  return (
    <form onSubmit={submit} className="mx-auto mt-16 w-full max-w-sm rounded-card border border-line bg-surface p-6">
      <h1 className="text-xl font-semibold">Sign in</h1>
      <label className="mt-4 block text-sm font-medium" htmlFor="email">Email</label>
      <input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2" />
      <label className="mt-3 block text-sm font-medium" htmlFor="password">Password</label>
      <input id="password" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2" />
      {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
      <button type="submit" disabled={busy} className="mt-5 w-full rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:bg-line-strong disabled:text-white">
        {busy ? 'Signing in…' : 'Sign in'}
      </button>
      <p className="mt-4 text-sm text-ink-soft">
        <Link className="text-accent underline" to="/forgot-password">Forgot your password?</Link>
      </p>
      <p className="mt-2 text-sm text-ink-soft">
        New here? <Link className="text-accent underline" to="/register">Create an account</Link>
      </p>
    </form>
  )
}
