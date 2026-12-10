import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'

export function Register() {
  const { signUp } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setError(null)
    try {
      await signUp(email, password)
      navigate('/')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create the account.')
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto mt-16 w-full max-w-sm rounded-card border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="text-xl font-semibold">Create an account</h1>
      <label className="mt-4 block text-sm font-medium" htmlFor="email">Email</label>
      <input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2" />
      <label className="mt-3 block text-sm font-medium" htmlFor="password">Password (15+ characters)</label>
      <input id="password" type="password" required minLength={15} value={password} onChange={(e) => setPassword(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2" />
      {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
      <button type="submit" className="mt-5 w-full rounded-lg bg-brand-500 px-4 py-2 text-sm font-medium text-white">Create account</button>
      <p className="mt-4 text-sm text-slate-600">
        Already registered? <Link className="text-brand-600 underline" to="/login">Sign in</Link>
      </p>
    </form>
  )
}
