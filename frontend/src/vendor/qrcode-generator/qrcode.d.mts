/** The typed surface of the vendored encoder: the part this app calls. */
declare function qrcode(
  typeNumber: number,
  errorCorrectionLevel: 'L' | 'M' | 'Q' | 'H',
): {
  addData(data: string): void
  make(): void
  getModuleCount(): number
  isDark(row: number, col: number): boolean
}

export default qrcode
