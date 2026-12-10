import { useState } from 'react'
import { api } from '../api/client'
import type { AskAnswer } from '../api/types'

/**
 * A question box for the things the cards cannot answer: the policies behind
 * them. The answer is a quotation with its source, and when the app does not
 * know it says so instead of inventing a policy.
 */
export function AskPanel() {
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<AskAnswer | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(submitEvent: React.FormEvent) {
    submitEvent.preventDefault()
    const trimmed = question.trim()
    if (!trimmed) return
    setBusy(true)
    setError(null)
    try {
      setResult(await api.ask(trimmed))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not answer that just now.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="ask-heading" className="rounded-card border border-line bg-surface p-5">
      <h2 id="ask-heading" className="text-base font-semibold">
        Questions about booking?
      </h2>
      <p className="mt-1 text-sm text-muted">
        Ask about cancellations, holds, prices or access. Answers quote the policy they come from.
      </p>
      <form onSubmit={submit} className="mt-3 flex flex-col gap-2 sm:flex-row">
        <label className="sr-only" htmlFor="ask-question">
          Your question
        </label>
        <input
          id="ask-question"
          value={question}
          onChange={(changeEvent) => setQuestion(changeEvent.target.value)}
          placeholder="How long do you hold seats for?"
          maxLength={200}
          className="w-full rounded-lg border border-line px-3 py-2 text-sm"
        />
        <button
          type="submit"
          disabled={busy || !question.trim()}
          className="rounded-lg border border-accent px-4 py-2 text-sm font-medium text-accent hover:bg-accent-soft disabled:border-line disabled:text-muted"
        >
          {busy ? 'Looking…' : 'Ask'}
        </button>
      </form>

      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger">
          {error}
        </p>
      )}

      {result && (
        <div className="mt-4" aria-live="polite">
          <p className={`text-sm ${result.refused ? 'text-muted' : 'text-ink'}`}>{result.answer}</p>
          {result.citations.length > 0 && (
            <ul className="mt-3 space-y-2">
              {result.citations.map((citation) => (
                <li key={`${citation.source}-${citation.snippet.slice(0, 24)}`} className="rounded-lg bg-paper px-3 py-2">
                  <p className="text-xs font-medium uppercase tracking-[0.08em] text-accent">
                    {citation.title}
                  </p>
                  <p className="mt-1 text-sm text-ink-soft">{citation.snippet}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}
