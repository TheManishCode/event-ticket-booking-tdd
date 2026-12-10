import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, getToken, setRefreshHandler, setToken } from '../api/client'
import type { AuthResponse, User } from '../api/types'
import {
  createRefreshCoordinator,
  type ChannelLike,
  type RefreshCoordinator,
} from './refreshLeader'

interface AuthState {
  user: User | null
  /** True once a session that existed has ended, so the UI can say why. */
  sessionEnded: boolean
  /** True until the first attempt to restore a session has finished. */
  restoring: boolean
  signIn: (email: string, password: string) => Promise<void>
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
      async signIn(email, password) {
        adopt(await api.login(email, password))
      },
      async signUp(email, password) {
        await api.register(email, password)
        adopt(await api.login(email, password))
      },
      signOut() {
        setToken(null)
        setUser(null)
        hadSession.current = false
        setSessionEnded(false)
        if (timer.current) window.clearTimeout(timer.current)
        // Best effort: the cookie is cleared by the server, and a failure here must
        // not leave the page thinking it is still signed in.
        void api.logout().catch(() => {})
      },
    }),
    [adopt, restoring, sessionEnded, user],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}
