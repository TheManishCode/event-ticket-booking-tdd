import { createContext, useContext, useMemo, useState, type ReactNode } from 'react'
import { api, setToken } from '../api/client'
import type { User } from '../api/types'

interface AuthState {
  user: User | null
  signIn: (email: string, password: string) => Promise<void>
  signUp: (email: string, password: string) => Promise<void>
  signOut: () => void
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)

  const value = useMemo<AuthState>(
    () => ({
      user,
      async signIn(email, password) {
        const result = await api.login(email, password)
        setToken(result.access_token)
        setUser(result.user)
      },
      async signUp(email, password) {
        await api.register(email, password)
        const result = await api.login(email, password)
        setToken(result.access_token)
        setUser(result.user)
      },
      signOut() {
        setToken(null)
        setUser(null)
      },
    }),
    [user],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}
