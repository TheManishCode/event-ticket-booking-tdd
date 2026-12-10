import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, setRefreshHandler, setToken } from '../api/client'
import type { User } from '../api/types'

interface AuthState {
  user: User | null
  signIn: (email: string, password: string) => Promise<void>
  signUp: (email: string, password: string) => Promise<void>
  signOut: () => void
}

const AuthContext = createContext<AuthState | null>(null)

/** Refresh a little before the access token expires so a session does not drop mid-task. */
const REFRESH_LEAD_SECONDS = 60

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const refreshToken = useRef<string | null>(null)
  const timer = useRef<number | null>(null)

  const applySession = useCallback((session: { access_token: string; refresh_token: string; expires_in: number; user: User }) => {
    setToken(session.access_token)
    refreshToken.current = session.refresh_token
    setUser(session.user)
    if (timer.current) window.clearTimeout(timer.current)
    const delay = Math.max(session.expires_in - REFRESH_LEAD_SECONDS, 30) * 1000
    timer.current = window.setTimeout(() => {
      void refreshSession()
    }, delay)
  }, [])

  const refreshSession = useCallback(async (): Promise<string | null> => {
    const current = refreshToken.current
    if (!current) return null
    try {
      const session = await api.refresh(current)
      applySession(session)
      return session.access_token
    } catch {
      setToken(null)
      refreshToken.current = null
      setUser(null)
      return null
    }
  }, [applySession])

  useEffect(() => {
    setRefreshHandler(refreshSession)
    return () => {
      setRefreshHandler(null)
      if (timer.current) window.clearTimeout(timer.current)
    }
  }, [refreshSession])

  const value = useMemo<AuthState>(
    () => ({
      user,
      async signIn(email, password) {
        applySession(await api.login(email, password))
      },
      async signUp(email, password) {
        await api.register(email, password)
        applySession(await api.login(email, password))
      },
      signOut() {
        setToken(null)
        refreshToken.current = null
        if (timer.current) window.clearTimeout(timer.current)
        setUser(null)
      },
    }),
    [applySession, user],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}
