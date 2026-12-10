import '@testing-library/jest-dom/vitest'

// Accessibility assertions are part of the suite: a component that fails axe
// fails CI, the same way a failing test does.
import * as axeMatchers from 'vitest-axe/matchers'
import { expect } from 'vitest'

expect.extend(axeMatchers)
