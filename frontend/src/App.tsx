import { Link, Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth/AuthContext'
import { Admin } from './pages/Admin'
import { Events } from './pages/Events'
import { Login } from './pages/Login'
import { MyBookings } from './pages/MyBookings'
import { Register } from './pages/Register'

function Navigation() {
  const { user, signOut } = useAuth()
  return (
    <header className="border-b border-slate-200 bg-white">
      <nav className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        <Link to="/" className="text-lg font-semibold text-brand-900">Kata Tickets</Link>
        <div className="flex items-center gap-4 text-sm">
          <Link to="/" className="hover:text-brand-600">Events</Link>
          {user && <Link to="/bookings" className="hover:text-brand-600">My bookings</Link>}
          {user?.role === 'admin' && <Link to="/admin" className="hover:text-brand-600">Admin</Link>}
          {user ? (
            <button type="button" onClick={signOut} className="rounded-lg border border-slate-300 px-3 py-1.5">
              Sign out ({user.email})
            </button>
          ) : (
            <Link to="/login" className="rounded-lg bg-brand-500 px-3 py-1.5 text-white">Sign in</Link>
          )}
        </div>
      </nav>
    </header>
  )
}

export default function App() {
  const { user } = useAuth()
  return (
    <div className="min-h-screen">
      <Navigation />
      <main className="mx-auto max-w-5xl px-4 py-8">
        <Routes>
          <Route path="/" element={<Events />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/bookings" element={user ? <MyBookings /> : <Navigate to="/login" />} />
          <Route path="/admin" element={user?.role === 'admin' ? <Admin /> : <Navigate to="/" />} />
        </Routes>
      </main>
    </div>
  )
}
