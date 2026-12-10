import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  me: vi.fn(),
  mfaSetup: vi.fn(),
  mfaEnable: vi.fn(),
  mfaDisable: vi.fn(),
  mfaNewRecoveryCodes: vi.fn(),
  mfaRecoveryCodesLeft: vi.fn(),
}))

vi.mock('../api/client', () => ({
  api: mocks,
  ApiError: class ApiError extends Error {},
}))

import { Security } from './Security'

const CODES = ['ABCDE-FGHJK', 'LMNPQ-RSTUV', 'WXYZ2-34567']

describe('two-step sign-in on the security page', () => {
  const writeText = vi.fn().mockResolvedValue(undefined)

  beforeEach(() => {
    vi.clearAllMocks()
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    mocks.mfaRecoveryCodesLeft.mockResolvedValue({ remaining: 0 })
  })

  it('says at enrolment that a lost phone and lost codes means no way back', async () => {
    mocks.me.mockResolvedValue({ id: 'u1', email: 'asha@example.com', role: 'user', mfa_enabled: false })

    render(<Security />)

    expect(await screen.findByText(/no way back into this account/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /set up two-step sign-in/i })).toBeInTheDocument()
  })

  it('shows the codes once, says the same warning again, and copies them', async () => {
    mocks.me.mockResolvedValue({ id: 'u1', email: 'asha@example.com', role: 'user', mfa_enabled: false })
    mocks.mfaSetup.mockResolvedValue({ secret: 'JBSWY3DPEHPK3PXP', otpauth_uri: 'otpauth://totp/Kata:asha?secret=JBSWY3DPEHPK3PXP' })
    mocks.mfaEnable.mockResolvedValue({ recovery_codes: CODES })

    render(<Security />)
    fireEvent.click(await screen.findByRole('button', { name: /set up two-step sign-in/i }))
    expect(await screen.findByText('JBSWY3DPEHPK3PXP')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/code from the app/i), { target: { value: '123456' } })
    fireEvent.click(screen.getByRole('button', { name: /^turn it on$/i }))

    expect(await screen.findByRole('heading', { name: /save these recovery codes/i })).toBeInTheDocument()
    for (const code of CODES) {
      expect(screen.getByText(code)).toBeInTheDocument()
    }
    expect(screen.getByText(/no way back into this account/i)).toBeInTheDocument()
    expect(mocks.mfaEnable).toHaveBeenCalledWith('123456')

    fireEvent.click(screen.getByRole('button', { name: /copy all codes/i }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(CODES.join('\n')))
    expect(await screen.findByRole('button', { name: /^copied$/i })).toBeInTheDocument()
  })

  it('says the codes could not be copied rather than pretending they were', async () => {
    writeText.mockRejectedValueOnce(new Error('denied'))
    mocks.me.mockResolvedValue({ id: 'u1', email: 'asha@example.com', role: 'user', mfa_enabled: false })
    mocks.mfaSetup.mockResolvedValue({ secret: 'JBSWY3DPEHPK3PXP', otpauth_uri: 'otpauth://x' })
    mocks.mfaEnable.mockResolvedValue({ recovery_codes: CODES })

    render(<Security />)
    fireEvent.click(await screen.findByRole('button', { name: /set up two-step sign-in/i }))
    fireEvent.change(await screen.findByLabelText(/code from the app/i), { target: { value: '123456' } })
    fireEvent.click(screen.getByRole('button', { name: /^turn it on$/i }))
    fireEvent.click(await screen.findByRole('button', { name: /copy all codes/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/copy them yourself/i)
  })

  it('shows how many codes are left and asks for the password to turn it off', async () => {
    mocks.me.mockResolvedValue({ id: 'u1', email: 'asha@example.com', role: 'user', mfa_enabled: true })
    mocks.mfaRecoveryCodesLeft.mockResolvedValue({ remaining: 7 })
    mocks.mfaDisable.mockResolvedValue(undefined)

    render(<Security />)

    expect(await screen.findByText(/7 recovery codes left/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /turn two-step sign-in off/i }))
    fireEvent.change(screen.getByLabelText(/^password$/i), { target: { value: 'correct horse battery' } })
    fireEvent.click(screen.getByRole('button', { name: /^turn it off$/i }))

    await waitFor(() => expect(mocks.mfaDisable).toHaveBeenCalledWith('correct horse battery'))
    expect(await screen.findByText(/your password is the only thing/i)).toBeInTheDocument()
  })
})
