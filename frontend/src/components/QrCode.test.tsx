import jsQR from 'jsqr'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { QrCode, qrModules } from './QrCode'

const URI = 'otpauth://totp/Kata:asha%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=Kata&algorithm=SHA1&digits=6&period=30'

/** Pixels the way a camera sees them, from the modules the encoder produced. */
function decode(rows: boolean[][]): string | null {
  const quiet = 4
  const scale = 4
  const side = (rows.length + quiet * 2) * scale
  const pixels = new Uint8ClampedArray(side * side * 4).fill(255)
  rows.forEach((cells, row) => {
    cells.forEach((dark, col) => {
      if (!dark) return
      for (let y = 0; y < scale; y += 1) {
        for (let x = 0; x < scale; x += 1) {
          const offset = (((row + quiet) * scale + y) * side + (col + quiet) * scale + x) * 4
          pixels[offset] = 0
          pixels[offset + 1] = 0
          pixels[offset + 2] = 0
          pixels[offset + 3] = 255
        }
      }
    })
  })
  // dontInvert: an inverted code still scans, so allowing it here would let a
  // drawing bug pass as a working code.
  return jsQR(pixels, side, side, { inversionAttempts: 'dontInvert' })?.data ?? null
}

/** Where the rendered SVG actually draws its dark modules. */
function drawn(svg: SVGSVGElement) {
  const path = svg.querySelector('path')?.getAttribute('d') ?? ''
  const cells = new Set<string>()
  for (const match of path.matchAll(/M(\d+) (\d+)h1v1h-1z/g)) cells.add(`${match[1]},${match[2]}`)
  const [, , width, height] = (svg.getAttribute('viewBox') ?? '0 0 0 0').split(' ').map(Number)
  return { cells, width, height }
}

describe('the enrolment QR code', () => {
  it('decodes back to exactly the otpauth link it was given', () => {
    expect(decode(qrModules(URI))).toBe(URI)
  })

  it('is square, and an odd number of modules, as every QR version is', () => {
    const rows = qrModules(URI)

    expect(rows.length).toBeGreaterThanOrEqual(21)
    expect((rows.length - 21) % 4).toBe(0)
    expect(rows.every((cells) => cells.length === rows.length)).toBe(true)
  })

  it('draws exactly the modules the encoder produced, and nothing else', () => {
    render(<QrCode value={URI} />)
    const svg = screen.getByRole('img', { name: /qr code for your authenticator app/i }) as unknown as SVGSVGElement
    const rows = qrModules(URI)
    const { cells } = drawn(svg)

    const expected = new Set<string>()
    rows.forEach((rowCells, row) => {
      rowCells.forEach((dark, col) => {
        if (dark) expected.add(`${col + 4},${row + 4}`)
      })
    })
    expect(cells).toEqual(expected)
  })

  it('leaves the quiet zone a scanner needs around the code', () => {
    render(<QrCode value={URI} />)
    const svg = screen.getByRole('img', { name: /qr code for your authenticator app/i }) as unknown as SVGSVGElement
    const { cells, width, height } = drawn(svg)
    const count = qrModules(URI).length
    const columns = [...cells].map((cell) => Number(cell.split(',')[0]))
    const rows = [...cells].map((cell) => Number(cell.split(',')[1]))

    expect(width).toBe(count + 8)
    expect(height).toBe(count + 8)
    expect(Math.min(...columns)).toBe(4)
    expect(Math.min(...rows)).toBe(4)
    expect(Math.max(...columns)).toBe(count + 3)
  })
})
