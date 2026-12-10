import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// A colour utility whose name is not in the theme compiles to nothing, so the
// element keeps its default colour. On a filled button that means white text on
// white: present in the DOM, invisible on the screen. This test is the guard.
const TAILWIND_PALETTES = new Set([
  'slate', 'gray', 'zinc', 'neutral', 'stone', 'red', 'orange', 'amber', 'yellow',
  'lime', 'green', 'emerald', 'teal', 'cyan', 'sky', 'blue', 'indigo', 'violet',
  'purple', 'fuchsia', 'pink', 'rose', 'white', 'black', 'transparent',
  'current', 'inherit', 'none', 'auto',
])

function sourceFiles(dir: string, found: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry)
    if (statSync(path).isDirectory()) sourceFiles(path, found)
    else if (/\.(tsx|ts)$/.test(path) && !path.endsWith('.test.ts')) found.push(path)
  }
  return found
}

const theme = readFileSync(join(__dirname, 'index.css'), 'utf8')
const themeColours = new Set([...theme.matchAll(/--color-([a-z0-9-]+):/g)].map((m) => m[1]))

const PREFIXES = 'bg|text|border|ring|from|to|via|fill|stroke|outline|divide|decoration'

describe('theme tokens', () => {
  it('defines every colour name the components ask for', () => {
    const unknown = new Map<string, string[]>()
    for (const file of sourceFiles(__dirname)) {
      const source = readFileSync(file, 'utf8')
      // Only scaled colour utilities are checked. A step such as -500 or -600
      // names a palette entry; utilities like border-b or text-base do not.
      for (const match of source.matchAll(new RegExp(`\\b(?:${PREFIXES})-([a-z][a-z0-9-]*?)-(\\d{2,3})\\b`, 'g'))) {
        const [token, base] = match
        if (TAILWIND_PALETTES.has(base) || themeColours.has(base)) continue
        const where = unknown.get(token) ?? []
        where.push(file.replace(`${__dirname}/`, ''))
        unknown.set(token, where)
      }
    }
    expect(Object.fromEntries(unknown)).toEqual({})
  })
})
