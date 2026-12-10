import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  requestPasswordReset: vi.fn().mockResolvedValue({ status: 'accepted' }),
  confirmPasswordReset: vi.fn().mockResolvedValue(undefined),
}))

vi.mock('../api/client', () => ({
  api: mocks,
  ApiError: class ApiError extends Error {},
}))

import { ForgotPassword } from './ForgotPassword'
import { ResetPassword } from './ResetPassword'

function renderAt(path: string, element: React.ReactNode) {
  return render(<MemoryRouter initialEntries={[path]}>{element}</MemoryRouter>)
}

describe('asking for a reset link', () => {
  it('says the same thing whatever the address is', async () => {
    renderAt('/forgot-password', <ForgotPassword />)

    fireEvent.change(screen.getByLabelText(/email/i), { target: { value: 'anyone@example.com' } })
    fireEvent.click(screen.getByRole('button', { name: /send the link/i }))

    expect(await screen.findByRole('heading', { name: /check your email/i })).toBeInTheDocument()
    expect(screen.getByText(/if that address has an account/i)).toBeInTheDocument()
    expect(screen.queryByText(/no such account|does not exist/i)).not.toBeInTheDocument()
  })
})

describe('spending a reset link', () => {
  it('says the link is incomplete when the token is missing', () => {
    renderAt('/reset', <ResetPassword />)

    expect(screen.getByRole('heading', { name: /that link is incomplete/i })).toBeInTheDocument()
  })

  it('refuses two passwords that do not match without calling the server', () => {
    renderAt('/reset?token=abc', <ResetPassword />)

    fireEvent.change(screen.getByLabelText(/new password/i), { target: { value: 'one long password here' } })
    fireEvent.change(screen.getByLabelText(/type it again/i), { target: { value: 'another long password here' } })
    fireEvent.click(screen.getByRole('button', { name: /set the password/i }))

    expect(screen.getByRole('alert')).toHaveTextContent(/do not match/i)
    expect(mocks.confirmPasswordReset).not.toHaveBeenCalled()
  })

  it('spends the token and says every other session ended', async () => {
    renderAt('/reset?token=abc', <ResetPassword />)

    fireEvent.change(screen.getByLabelText(/new password/i), { target: { value: 'one long password here' } })
    fireEvent.change(screen.getByLabelText(/type it again/i), { target: { value: 'one long password here' } })
    fireEvent.click(screen.getByRole('button', { name: /set the password/i }))

    await waitFor(() =>
      expect(screen.getByRole('heading', { name: /your password is set/i })).toBeInTheDocument(),
    )
    expect(mocks.confirmPasswordReset).toHaveBeenCalledWith('abc', 'one long password here')
    expect(screen.getByText(/every other session/i)).toBeInTheDocument()
  })
})
