/**
 * One tab refreshes, the others borrow the result.
 *
 * The server rotates the refresh token on every use and treats a second use of a
 * rotated token as theft: it ends the session rather than issuing another pair.
 * That rule is right, but it means two tabs refreshing at the same moment would
 * sign the user out for having two tabs open. So the browser coordinates before
 * it asks: one leader per browser profile is the only caller of refresh, the
 * other tabs wait on its result and adopt the access token it hands back, and a
 * tab takes over when the channel says the leader is gone.
 */

export interface ChannelLike {
  postMessage(message: unknown): void
  close(): void
  onmessage: ((event: { data: unknown }) => void) | null
}

export interface RefreshCoordinatorOptions {
  /** The one call that actually hits `/api/auth/refresh`. */
  performRefresh: () => Promise<string | null>
  /** How long a follower waits for the leader before taking over. */
  leaderWaitMs?: number
  /** How long a new tab listens for competing claims before calling itself leader. */
  claimSettleMs?: number
  /** The access token this tab is holding, so a leader can tell a stale ask from a fresh one. */
  currentToken?: () => string | null
  /** Injected in tests; the browser uses a BroadcastChannel. */
  channelFactory?: () => ChannelLike | null
}

export interface RefreshCoordinator {
  refresh: () => Promise<string | null>
  isLeader: () => boolean
  close: () => void
}

type Message =
  | { type: 'claim'; id: string }
  | { type: 'leader'; id: string }
  | { type: 'ask'; id: string; requestId: string; token: string | null }
  | { type: 'answer'; id: string; requestId: string; token: string | null }
  | { type: 'bye'; id: string }

type Outcome = { token: string | null } | 'takeover'

const DEFAULT_LEADER_WAIT_MS = 2000
const DEFAULT_CLAIM_SETTLE_MS = 30
/** How long a finished refresh answer is reused for a tab that asks just after it. */
const ASK_REUSE_MS = 5000

function newId(): string {
  return Math.random().toString(36).slice(2, 10)
}

export function createRefreshCoordinator(options: RefreshCoordinatorOptions): RefreshCoordinator {
  const leaderWaitMs = options.leaderWaitMs ?? DEFAULT_LEADER_WAIT_MS
  const claimSettleMs = options.claimSettleMs ?? DEFAULT_CLAIM_SETTLE_MS
  const id = newId()

  const channel =
    options.channelFactory !== undefined
      ? options.channelFactory()
      : typeof BroadcastChannel === 'undefined'
        ? null
        : (new BroadcastChannel('kata-auth-refresh') as unknown as ChannelLike)

  // No channel (a browser without BroadcastChannel, or a single tab in a test) is
  // a group of one, so the tab is its own leader.
  let leader = channel === null
  let closed = false
  let electing = false
  let inFlight: Promise<string | null> | null = null
  let heardClaims: string[] = []
  /** The leader another tab told us about while we were deciding whether to lead. */
  let liveLeaderId: string | null = null
  /** When the last refresh finished, and how it went, so a late ask reuses the answer. */
  let lastOutcome: string | null = null
  let lastOutcomeAt: number | null = null
  const waiting = new Map<string, (outcome: Outcome) => void>()

  function post(message: Message) {
    channel?.postMessage(message)
  }

  function leaderRefresh(): Promise<string | null> {
    if (inFlight) return inFlight
    const run = (async () => {
      try {
        const token = await options.performRefresh()
        lastOutcome = token
        lastOutcomeAt = Date.now()
        return token
      } finally {
        inFlight = null
      }
    })()
    inFlight = run
    return run
  }

  function askLeader(): Promise<string | null> {
    const requestId = newId()
    const outcome = new Promise<Outcome>((resolve) => {
      const timer = window.setTimeout(() => {
        waiting.delete(requestId)
        resolve('takeover')
      }, leaderWaitMs)
      waiting.set(requestId, (result) => {
        window.clearTimeout(timer)
        resolve(result)
      })
      post({ type: 'ask', id, requestId, token: options.currentToken?.() ?? null })
    })
    return outcome.then((result) => {
      if (result !== 'takeover') return result.token
      // The leader never answered, so it closed mid-refresh or the channel is
      // broken. This tab takes over rather than leaving the user signed out.
      leader = true
      post({ type: 'leader', id })
      return leaderRefresh()
    })
  }

  async function electThenRefresh(): Promise<string | null> {
    electing = true
    heardClaims = []
    liveLeaderId = null
    post({ type: 'claim', id })
    await new Promise<void>((resolve) => window.setTimeout(resolve, claimSettleMs))
    electing = false
    // A leader that answered the claim keeps the job: two fresh tabs break the tie
    // by the lowest id, so both reach the same answer without another round.
    if (liveLeaderId !== null || [id, ...heardClaims].sort()[0] !== id) {
      leader = false
      return askLeader()
    }
    leader = true
    post({ type: 'leader', id })
    return leaderRefresh()
  }

  if (channel) {
    channel.onmessage = (event) => {
      const message = event.data as Message
      if (!message || closed || message.id === id) return
      switch (message.type) {
        case 'claim':
          heardClaims.push(message.id)
          // Answer a claim so a tab that has just opened learns the job is taken
          // instead of electing itself and refreshing a second time.
          if (leader) post({ type: 'leader', id })
          return
        case 'leader':
          if (electing) liveLeaderId = message.id
          leader = false
          // Our ask may have arrived while that tab was still deciding whether it
          // was the leader, in which case it ignored it. Now that it has said so,
          // ask again rather than waiting out the takeover timeout.
          for (const requestId of waiting.keys()) {
            post({ type: 'ask', id, requestId, token: options.currentToken?.() ?? null })
          }
          return
        case 'bye':
          // The leader is gone: whoever is waiting stops waiting and takes over.
          leader = false
          for (const [requestId, resolve] of waiting) {
            waiting.delete(requestId)
            resolve('takeover')
          }
          return
        case 'ask': {
          // Only the leader answers, and it answers with the single refresh it may
          // have in flight, so the group still makes exactly one call. If it already
          // holds a newer token than the asker, it hands that over instead of
          // refreshing again: a follower arriving a moment late is not a second use
          // of a rotated token, and the server would read a second use as theft.
          if (!leader) return
          const fresh = lastOutcomeAt !== null && Date.now() - lastOutcomeAt < ASK_REUSE_MS
          // A failure is an answer too: retrying it here would mean the group asks
          // twice for the same result, and after a successful rotation that second
          // ask is what the server reads as a stolen token.
          if (fresh && (lastOutcome === null || lastOutcome !== message.token)) {
            post({ type: 'answer', id, requestId: message.requestId, token: lastOutcome })
            return
          }
          void leaderRefresh().then((token) =>
            post({ type: 'answer', id, requestId: message.requestId, token }),
          )
          return
        }
        case 'answer': {
          const resolve = waiting.get(message.requestId)
          if (resolve) {
            waiting.delete(message.requestId)
            resolve({ token: message.token })
          }
          return
        }
      }
    }
  }

  return {
    isLeader: () => leader,
    async refresh() {
      if (closed) return null
      if (inFlight) return inFlight
      if (channel === null || leader) return leaderRefresh()
      if (electing) return askLeader()
      return electThenRefresh()
    },
    close() {
      if (closed) return
      closed = true
      post({ type: 'bye', id })
      for (const [requestId, resolve] of waiting) {
        waiting.delete(requestId)
        resolve({ token: null })
      }
      channel?.close()
    },
  }
}
