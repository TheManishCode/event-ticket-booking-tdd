import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { QrCode } from '../components/QrCode'

/** What the page is showing: the state, or one of the things that changes it. */
type Step = 'idle' | 'setup' | 'codes' | 'rotate' | 'disable'

/**
 * Two-step sign-in, for the signed-in account.
 *
 * The page is deliberately blunt about the trade: a second factor protects the
 * account, and losing both the phone and the codes is the one way to be locked
 * out for good. That sentence belongs at enrolment, before the button that turns
 * it on, not in a help page afterwards.
 */
export function Security() {
  const [step, setStep] = useState<Step>('idle')
  const [enabled, setEnabled] = useState<boolean | null>(null)
  const [remaining, setRemaining] = useState<number | null>(null)
  const [secret, setSecret] = useState<string>('')
  const [otpauth, setOtpauth] = useState<string>('')
  const [codes, setCodes] = useState<string[]>([])
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    let alive = true
    api
      .me()
      .then((me) => {
        if (alive) setEnabled(me.mfa_enabled)
      })
      .catch(() => {
        if (alive) setEnabled(null)
      })
    api
      .mfaRecoveryCodesLeft()
      .then((result) => {
        if (alive) setRemaining(result.remaining)
      })
      .catch(() => {
        if (alive) setRemaining(null)
      })
    return () => {
      alive = false
    }
  }, [])

  function reset() {
    setStep('idle')
    setCode('')
    setPassword('')
    setError(null)
    setCopied(false)
  }

  async function startSetup() {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const result = await api.mfaSetup()
      setSecret(result.secret)
      setOtpauth(result.otpauth_uri)
      setStep('setup')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start setting it up.')
    } finally {
      setBusy(false)
    }
  }

  async function turnOn(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const result = await api.mfaEnable(code)
      setCodes(result.recovery_codes)
      setRemaining(result.recovery_codes.length)
      setEnabled(true)
      setStep('codes')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That code was not accepted.')
    } finally {
      setBusy(false)
    }
  }

  async function replaceCodes(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const result = await api.mfaNewRecoveryCodes(code)
      setCodes(result.recovery_codes)
      setRemaining(result.recovery_codes.length)
      setStep('codes')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That code was not accepted.')
    } finally {
      setBusy(false)
    }
  }

  async function turnOff(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.mfaDisable(password)
      setEnabled(false)
      setRemaining(0)
      setNotice('Two-step sign-in is off. Your recovery codes have been thrown away.')
      reset()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not turn it off.')
    } finally {
      setBusy(false)
    }
  }

  async function copyCodes() {
    const text = codes.join('\n')
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      // A browser that refuses the clipboard still has selectable text on the page.
      setError('Could not copy. Select the codes and copy them yourself.')
    }
  }

  if (step === 'codes') {
    return (
      <section className="mx-auto mt-16 w-full max-w-md rounded-card border border-line bg-surface p-6">
        <h1 className="text-xl font-semibold">Save these recovery codes</h1>
        <p className="mt-2 text-sm text-ink-soft">
          Each one signs you in once, when your phone is not to hand. This is the only time
          they are shown: they are not in any email and nobody here can read them back to you.
        </p>
        <p className="mt-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          If you lose your phone and these codes, there is no way back into this account. Not a
          password reset, not us. Keep them somewhere you will still have them in a year.
        </p>
        <ol className="mt-4 grid grid-cols-2 gap-2 font-mono text-sm">
          {codes.map((recoveryCode) => (
            <li key={recoveryCode} className="rounded border border-line px-2 py-1">
              {recoveryCode}
            </li>
          ))}
        </ol>
        <button
          type="button"
          onClick={() => void copyCodes()}
          className="mt-4 w-full rounded-lg border border-line px-4 py-2 text-sm font-medium"
        >
          {copied ? 'Copied' : 'Copy all codes'}
        </button>
        {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
        <button
          type="button"
          onClick={reset}
          className="mt-3 w-full rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white"
        >
          I have saved them
        </button>
      </section>
    )
  }

  return (
    <section className="mx-auto mt-16 w-full max-w-md rounded-card border border-line bg-surface p-6">
      <h1 className="text-xl font-semibold">Two-step sign-in</h1>
      {enabled === null && <p className="mt-2 text-sm text-ink-soft">Checking your account…</p>}
      {enabled === true && (
        <p className="mt-2 text-sm text-ink-soft">
          On. Signing in asks for a code from your authenticator app after your password.
          {remaining !== null && ` ${remaining} recovery ${remaining === 1 ? 'code' : 'codes'} left.`}
        </p>
      )}
      {enabled === false && (
        <p className="mt-2 text-sm text-ink-soft">
          Off. Your password is the only thing between someone and this account.
        </p>
      )}
      {notice && <p role="status" className="mt-3 rounded-lg bg-accent-soft px-3 py-2 text-sm">{notice}</p>}

      {step === 'idle' && enabled === false && (
        <>
          <p className="mt-4 text-sm text-ink-soft">
            You will need an authenticator app on your phone, and a pen or a password manager
            for the recovery codes it gives you.
          </p>
          <p className="mt-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
            If you lose your phone and your recovery codes, there is no way back into this
            account. Not a password reset, not us.
          </p>
          <button
            type="button"
            onClick={() => void startSetup()}
            disabled={busy}
            className="mt-4 w-full rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:bg-line-strong"
          >
            {busy ? 'Starting…' : 'Set up two-step sign-in'}
          </button>
        </>
      )}

      {step === 'idle' && enabled === true && (
        <div className="mt-4 space-y-3">
          <button
            type="button"
            onClick={() => {
              setStep('rotate')
              setError(null)
            }}
            className="w-full rounded-lg border border-line px-4 py-2 text-sm font-medium"
          >
            Replace my recovery codes
          </button>
          <button
            type="button"
            onClick={() => {
              setStep('disable')
              setError(null)
            }}
            className="w-full rounded-lg border border-line px-4 py-2 text-sm font-medium"
          >
            Turn two-step sign-in off
          </button>
        </div>
      )}

      {step === 'setup' && (
        <form onSubmit={turnOn} className="mt-4">
          <p className="text-sm text-ink-soft">
            Add this account to your authenticator app, then type the six-digit code it shows.
          </p>
          <QrCode value={otpauth} />
          <p className="mt-3 rounded-lg border border-line bg-paper px-3 py-2 font-mono text-sm break-all">
            {secret}
          </p>
          <p className="mt-2 text-xs text-muted">
            Scan the code above, or type the secret into your app, or open{' '}
            <a className="underline" href={otpauth}>
              this address
            </a>{' '}
            on the phone the app is installed on.
          </p>
          <label className="mt-4 block text-sm font-medium" htmlFor="enable-code">
            Code from the app
          </label>
          <input
            id="enable-code"
            required
            inputMode="numeric"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2 tracking-widest"
          />
          {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
          <button
            type="submit"
            disabled={busy}
            className="mt-4 w-full rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:bg-line-strong"
          >
            {busy ? 'Turning it on…' : 'Turn it on'}
          </button>
          <button type="button" onClick={reset} className="mt-3 w-full text-sm text-ink-soft underline">
            Cancel
          </button>
        </form>
      )}

      {step === 'rotate' && (
        <form onSubmit={replaceCodes} className="mt-4">
          <p className="text-sm text-ink-soft">
            Replacing the codes retires the ones you have, so the old set stops working. Confirm
            it with a code from your app.
          </p>
          <label className="mt-4 block text-sm font-medium" htmlFor="rotate-code">
            Code from the app
          </label>
          <input
            id="rotate-code"
            required
            inputMode="numeric"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2 tracking-widest"
          />
          {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
          <button
            type="submit"
            disabled={busy}
            className="mt-4 w-full rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:bg-line-strong"
          >
            {busy ? 'Replacing…' : 'Replace the codes'}
          </button>
          <button type="button" onClick={reset} className="mt-3 w-full text-sm text-ink-soft underline">
            Cancel
          </button>
        </form>
      )}

      {step === 'disable' && (
        <form onSubmit={turnOff} className="mt-4">
          <p className="text-sm text-ink-soft">
            Your password is needed, because a signed-in browser someone else got hold of is
            exactly what this would be used for.
          </p>
          <label className="mt-4 block text-sm font-medium" htmlFor="disable-password">
            Password
          </label>
          <input
            id="disable-password"
            type="password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1 w-full rounded-lg border border-line-strong px-3 py-2"
          />
          {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
          <button
            type="submit"
            disabled={busy}
            className="mt-4 w-full rounded-lg border border-red-300 bg-red-50 px-4 py-2 text-sm font-medium text-red-700 disabled:opacity-60"
          >
            {busy ? 'Turning it off…' : 'Turn it off'}
          </button>
          <button type="button" onClick={reset} className="mt-3 w-full text-sm text-ink-soft underline">
            Keep it on
          </button>
        </form>
      )}
    </section>
  )
}
