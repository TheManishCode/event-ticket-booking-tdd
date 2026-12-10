import type { ReactNode } from 'react'
import { Link, NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth/AuthContext'
import { Admin } from './pages/Admin'
import { Events } from './pages/Events'
import { ForgotPassword } from './pages/ForgotPassword'
import { Login } from './pages/Login'
import { MyBookings } from './pages/MyBookings'
import { Register } from './pages/Register'
import { ResetPassword } from './pages/ResetPassword'
import { Security } from './pages/Security'
import { Ticket } from './pages/Ticket'

function navClass({ isActive }: { isActive: boolean }) {
  return `rounded-lg px-3 py-1.5 text-sm ${isActive ? 'bg-accent-soft text-accent-strong' : 'text-ink-soft hover:text-ink'}`
}

function Navigation() {
  const { user, signOut } = useAuth()
  return (
    <>
      <header className="sticky top-0 z-10 border-b border-line bg-paper/95 backdrop-blur">
        <nav className="mx-auto flex max-w-5xl items-center justify-between gap-3 px-4 py-3">
          <Link to="/" className="text-base font-semibold tracking-tight text-ink">
            Kata Tickets
          </Link>
          <div className="hidden items-center gap-1 sm:flex">
            <NavLink to="/" end className={navClass}>
              Events
            </NavLink>
            {/* An admin account is for managing events, so the booking page is
                not offered in its navigation. The route stays: an administrator
                who also buys a ticket can still open it and see their own. */}
            {user && user.role !== 'admin' && (
              <NavLink to="/bookings" className={navClass}>
                My bookings
              </NavLink>
            )}
            {user?.role === 'admin' && (
              <NavLink to="/admin" className={navClass}>
                Admin
              </NavLink>
            )}
            {user && (
              <NavLink to="/security" className={navClass}>
                Security
              </NavLink>
            )}
          </div>
          <div className="flex items-center gap-2">
            {user ? (
              <>
                <span className="hidden text-xs text-muted sm:inline">{user.email}</span>
                <button
                  type="button"
                  onClick={() => {
                    void signOut()
                  }}
                  className="rounded-lg border border-line px-3 py-1.5 text-sm"
                >
                  Sign out
                </button>
              </>
            ) : (
              <Link to="/login" className="rounded-lg bg-accent px-3 py-1.5 text-sm text-white hover:bg-accent-strong">
                Sign in
              </Link>
            )}
          </div>
        </nav>
      </header>

      {/* On a phone the navigation moves to where a thumb is. With a single
          destination there is nothing to navigate between, so it stays hidden. */}
      {user && (
      <nav
        aria-label="Primary"
        className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-paper sm:hidden"
      >
        <ul className="mx-auto flex max-w-md items-stretch justify-around px-2 py-1 text-xs">
          <li className="flex-1">
            <NavLink
              to="/"
              end
              className={({ isActive }) =>
                `flex flex-col items-center gap-0.5 rounded-lg py-2 ${isActive ? 'text-accent' : 'text-muted'}`
              }
            >
              <span aria-hidden="true">◆</span>
              Events
            </NavLink>
          </li>
          {user && user.role !== 'admin' && (
            <li className="flex-1">
              <NavLink
                to="/bookings"
                className={({ isActive }) =>
                  `flex flex-col items-center gap-0.5 rounded-lg py-2 ${isActive ? 'text-accent' : 'text-muted'}`
                }
              >
                <span aria-hidden="true">▤</span>
                Bookings
              </NavLink>
            </li>
          )}
          {user?.role === 'admin' && (
            <li className="flex-1">
              <NavLink
                to="/admin"
                className={({ isActive }) =>
                  `flex flex-col items-center gap-0.5 rounded-lg py-2 ${isActive ? 'text-accent' : 'text-muted'}`
                }
              >
                <span aria-hidden="true">⚙</span>
                Admin
              </NavLink>
            </li>
          )}
        </ul>
      </nav>
      )}
    </>
  )
}

/**
 * A page that needs a session.
 *
 * The first thing the app does after a reload is ask the server to restore the
 * session, and that takes a moment. Deciding before it resolves sends a signed-in
 * customer to the sign-in form with their own email still in the header, which is
 * what a bookmark to My bookings used to do. While restoring, say so and wait.
 */
function RequireSession({ children, adminOnly = false }: { children: ReactNode; adminOnly?: boolean }) {
  const { user, restoring } = useAuth()
  if (restoring) {
    return (
      <p role="status" className="mx-auto mt-16 max-w-sm text-sm text-muted">
        Restoring your session…
      </p>
    )
  }
  if (!user) return <Navigate to="/login" replace />
  if (adminOnly && user.role !== 'admin') return <Navigate to="/" replace />
  return <>{children}</>
}

/** A URL that matches no route: say so instead of rendering an empty page. */
function NotFound() {
  return (
    <div className="mx-auto mt-16 max-w-sm text-center">
      <h1 className="text-xl font-semibold">That page does not exist</h1>
      <p className="mt-2 text-sm text-muted">
        The address may be mistyped, or the link may be incomplete.
      </p>
      <Link to="/" className="mt-4 inline-block text-sm font-medium text-accent underline">
        Back to events
      </Link>
    </div>
  )
}

export default function App() {
  const { sessionEnded, signOutFailed } = useAuth()
  return (
    <div className="min-h-screen">
      <Navigation />
      <main className="mx-auto max-w-5xl px-4 py-6 pb-24 sm:py-8 sm:pb-10">
        {/* A session can end while someone is in the middle of something: the
            refresh token was revoked elsewhere, or it simply ran out. Say so
            instead of dropping them on a sign-in page with no explanation. */}
        {/* A failed sign-out must not look like a successful one: the session is
            still alive on the server, so say that instead of showing a signed-out
            page over it. */}
        {signOutFailed && (
          <p role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            Signing out did not complete, so you are still signed in. Try again.
          </p>
        )}
        {sessionEnded && (
          <p role="status" className="mb-4 rounded-lg border border-line bg-accent-soft px-3 py-2 text-sm text-ink">
            Your session ended. Sign in again to carry on where you left off.{' '}
            <Link to="/login" className="font-medium underline">
              Sign in
            </Link>
          </p>
        )}
        <Routes>
          <Route path="/" element={<Events />} />
          <Route path="/login" element={<Login />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset" element={<ResetPassword />} />
          <Route path="/register" element={<Register />} />
          <Route path="/tickets/:token" element={<Ticket />} />
          <Route
            path="/bookings"
            element={
              <RequireSession>
                <MyBookings />
              </RequireSession>
            }
          />
          <Route
            path="/security"
            element={
              <RequireSession>
                <Security />
              </RequireSession>
            }
          />
          <Route
            path="/admin"
            element={
              <RequireSession adminOnly>
                <Admin />
              </RequireSession>
            }
          />
          {/* /tickets/ with no token used to match nothing and render an empty
              page: a visitor who truncated a link saw a blank screen. */}
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </div>
  )
}
