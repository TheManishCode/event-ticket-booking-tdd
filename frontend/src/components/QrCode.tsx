import qrcode from '../vendor/qrcode-generator/qrcode.mjs'

/**
 * The dark and light modules of a QR code for a string.
 *
 * Type 0 lets the encoder pick the smallest version that holds the data, and
 * 'M' recovers from about fifteen percent damage, which is the level the
 * authenticator apps assume. An otpauth link is short enough to stay small.
 */
export function qrModules(value: string): boolean[][] {
  const qr = qrcode(0, 'M')
  qr.addData(value)
  qr.make()
  const count = qr.getModuleCount()
  const rows: boolean[][] = []
  for (let row = 0; row < count; row += 1) {
    const cells: boolean[] = []
    for (let col = 0; col < count; col += 1) cells.push(qr.isDark(row, col))
    rows.push(cells)
  }
  return rows
}

/** Four modules of quiet zone: without it many scanners cannot find the code. */
const QUIET_ZONE = 4

export function QrCode({ value, size = 192 }: { value: string; size?: number }) {
  const rows = qrModules(value)
  const total = rows.length + QUIET_ZONE * 2
  let path = ''
  rows.forEach((cells, row) => {
    cells.forEach((dark, col) => {
      if (dark) path += `M${col + QUIET_ZONE} ${row + QUIET_ZONE}h1v1h-1z`
    })
  })
  return (
    <svg
      role="img"
      aria-label="QR code for your authenticator app"
      viewBox={`0 0 ${total} ${total}`}
      width={size}
      height={size}
      shapeRendering="crispEdges"
      className="mx-auto mt-4 block rounded bg-white p-1"
    >
      <rect width={total} height={total} fill="#ffffff" />
      <path d={path} fill="#000000" />
    </svg>
  )
}
