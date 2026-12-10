import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, getToken, setRefreshHandler, setToken } from '../api/client'
import type { AuthResponse, User } from '../api/types'
import {
  createRefreshCoordinator,
  type ChannelLike,
  type RefreshCoordinator,
} from './refreshLeader'

/** Whether a sign-in finished, or still owes a second factor. */
export interface SignInOutcome {
  mfaRequired: boolean
  challengeToken: string
}

interface AuthState {
  user: User | null
  /** True once a session that existed has ended, so the UI can say why. */
  sessionEnded: boolean
  /** True until the first attempt to restore a session has finished. */
  restoring: boolean
  /** True when signing out did not reach the server, so the session is still live. */
  signOutFailed: boolean
  /**
   * Sign in. A correct password on an account with two-step on does not sign in
   * yet: it comes back with a receipt, and the second factor finishes the job.
   */
  signIn: (email: string, password: string) => Promise<SignInOutcome>
  signInSecondFactor: (challengeToken: string, code: string) => Promise<void>
  signUp: (email: string, password: string) => Promise<void>
  signOut: () => void
}

const AuthContext = createContext<AuthState | null>(null)

/** Refresh a little before the access token expires so a session does not drop mid-task. */
const REFRESH_LEAD_SECONDS = 60

export function AuthProvider({
  children,
  refreshChannelFactory,
}: {
  children: ReactNode
  /** Injected in tests so a test never depends on a real BroadcastChannel. */
  refreshChannelFactory?: () => ChannelLike | null
}) {
  const [user, setUser] = useState<User | null>(null)
  const [sessionEnded, setSessionEnded] = useState(false)
  const [restoring, setRestoring] = useState(true)
  const [signOutFailed, setSignOutFailed] = useState(false)
  const timer = useRef<number | null>(null)
  const coordinator = useRef<RefreshCoordinator | null>(null)
  // One refresh at a time per tab: a second caller joins the one in flight rather
  // than asking again, which is the other half of not tripping the replay rule.
  const inFlight = useRef<Promise<string | null> | null>(null)
  // Whether this tab ever had a session. A failed bootstrap refresh on a cold
  // visit is not a session that ended, and must not be reported as one.
  const hadSession = useRef(false)

  const adopt = useCallback((session: AuthResponse) => {
    setToken(session.access_token)
    setUser(session.user)
    hadSession.current = true
    setSessionEnded(false)
    if (timer.current) window.clearTimeout(timer.current)
    const delay = Math.max(session.expires_in - REFRESH_LEAD_SECONDS, 30) * 1000
    timer.current = window.setTimeout(() => {
      void refresh()
    }, delay)
  }, [])

  const endSession = useCallback(() => {
    setToken(null)
    setUser(null)
    // Only a session this tab actually had can end. A first visit has nothing to
    // explain, and telling a stranger their session ended is a lie on the first
    // screen they see.
    setSessionEnded(hadSession.current)
    hadSession.current = false
    if (timer.current) window.clearTimeout(timer.current)
  }, [])

  const refresh = useCallback((): Promise<string | null> => {
    if (inFlight.current) return inFlight.current
    const run = (async () => {
      const token = await (coordinator.current?.refresh() ?? Promise.resolve(null))
      if (token) {
        // A follower adopts the leader's token; the user is already known to the
        // page, so only the token needs to change.
        setToken(token)
        return token
      }
      endSession()
      return null
    })().finally(() => {
      inFlight.current = null
    })
    inFlight.current = run
    return run
  }, [endSession])

  useEffect(() => {
    const made = createRefreshCoordinator({
      performRefresh: async () => {
        try {
          const session = await api.refresh()
          adopt(session)
          return session.access_token
        } catch {
          return null
        }
      },
      currentToken: () => getToken(),
      channelFactory: refreshChannelFactory,
    })
    coordinator.current = made
    setRefreshHandler(refresh)
    // A reload has no access token and no user, but the refresh cookie is still
    // there, so the first thing the app does is try to restore the session.
    void refresh().finally(() => setRestoring(false))
    return () => {
      setRefreshHandler(null)
      made.close()
      coordinator.current = null
      if (timer.current) window.clearTimeout(timer.current)
    }
  }, [adopt, refresh, refreshChannelFactory])

  const value = useMemo<AuthState>(
    () => ({
      user,
      sessionEnded,
      restoring,
      signOutFailed,
      async signIn(email, password) {
        const result = await api.login(email, password)
        if ('mfa_required' in result) {
          return { mfaRequired: true, challengeToken: result.challenge_token }
        }
        adopt(result)
        return { mfaRequired: false, challengeToken: '' }
      },
      async signInSecondFactor(challengeToken, code) {
        adopt(await api.mfaChallenge(challengeToken, code))
      },
      async signUp(email, password) {
        await api.register(email, password)
        const result = await api.login(email, password)
        // A brand new account has no second factor, so this is a session; the
        // check is here so the type stays honest rather than being asserted away.
        if (!('mfa_required' in result)) adopt(result)
      },
      async signOut() {
        setSignOutFailed(false)
        // The token has to still be attached while this request goes out: the
        // server revokes the session that token names, and a request sent with no
        // bearer, no body and no cookie ends nothing. Clearing state first is what
        // used to leave a live session behind a signed-out page.
        let ended = false
        for (let attempt = 0; attempt < 2 && !ended; attempt += 1) {
          try {
            await api.logout()
            ended = true
          } catch {
            // Retried once below: a single dropped request must not leave the
            // session alive.
          }
        }
        if (!ended) {
          // Never show a signed-out page over a session that is still live. Say
          // what happened and keep the state truthful.
          setSignOutFailed(true)
          return
        }
        setToken(null)
        setUser(null)
        hadSession.current = false
        setSessionEnded(false)
        if (timer.current) window.clearTimeout(timer.current)
      },
    }),
    [adopt, restoring, sessionEnded, signOutFailed, user],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}
