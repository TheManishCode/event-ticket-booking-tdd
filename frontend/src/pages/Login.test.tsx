import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  login: vi.fn(),
  mfaChallenge: vi.fn(),
  refresh: vi.fn(),
  logout: vi.fn(),
}))

vi.mock('../api/client', () => ({
  api: mocks,
  ApiError: class ApiError extends Error {},
  getToken: () => null,
  setToken: () => {},
  setRefreshHandler: () => {},
}))

import { AuthProvider } from '../auth/AuthContext'
import { Login } from './Login'

const session = {
  access_token: 'access',
  token_type: 'bearer',
  expires_in: 900,
  user: { id: 'u1', email: 'asha@example.com', role: 'user' as const, mfa_enabled: true },
}

function renderLogin() {
  return render(
    <AuthProvider refreshChannelFactory={() => null}>
      <MemoryRouter initialEntries={['/login']}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/" element={<p>the events page</p>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  )
}

function signIn() {
  fireEvent.change(screen.getByLabelText(/email/i), { target: { value: 'asha@example.com' } })
  fireEvent.change(screen.getByLabelText(/password/i), { target: { value: 'correct horse battery' } })
  fireEvent.click(screen.getByRole('button', { name: /sign in/i }))
}

describe('signing in with two-step on', () => {
  beforeEach(() => {
    mocks.refresh.mockRejectedValue(new Error('no session'))
    mocks.login.mockReset()
    mocks.mfaChallenge.mockReset()
  })

  it('asks for the code instead of signing in on the password alone', async () => {
    mocks.login.mockResolvedValue({ mfa_required: true, challenge_token: 'receipt-1' })

    renderLogin()
    signIn()

    expect(await screen.findByRole('heading', { name: /one more step/i })).toBeInTheDocument()
    expect(screen.queryByText('the events page')).not.toBeInTheDocument()
    expect(mocks.mfaChallenge).not.toHaveBeenCalled()
  })

  it('finishes the sign-in with a code and goes to the events page', async () => {
    mocks.login.mockResolvedValue({ mfa_required: true, challenge_token: 'receipt-1' })
    mocks.mfaChallenge.mockResolvedValue(session)

    renderLogin()
    signIn()
    fireEvent.change(await screen.findByLabelText(/^code$/i), { target: { value: '123456' } })
    fireEvent.click(screen.getByRole('button', { name: /finish signing in/i }))

    expect(await screen.findByText('the events page')).toBeInTheDocument()
    expect(mocks.mfaChallenge).toHaveBeenCalledWith('receipt-1', '123456')
  })

  it('says so when the code is not accepted, and does not sign in', async () => {
    mocks.login.mockResolvedValue({ mfa_required: true, challenge_token: 'receipt-1' })
    mocks.mfaChallenge.mockRejectedValue(new Error('That code is not right. Check the code in your app and try again.'))

    renderLogin()
    signIn()
    fireEvent.change(await screen.findByLabelText(/^code$/i), { target: { value: '000000' } })
    fireEvent.click(screen.getByRole('button', { name: /finish signing in/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/not right/i)
    expect(screen.queryByText('the events page')).not.toBeInTheDocument()
  })

  it('signs in on the password alone when there is no second factor', async () => {
    mocks.login.mockResolvedValue({ ...session, user: { ...session.user, mfa_enabled: false } })

    renderLogin()
    signIn()

    expect(await screen.findByText('the events page')).toBeInTheDocument()
    expect(mocks.mfaChallenge).not.toHaveBeenCalled()
  })
})
