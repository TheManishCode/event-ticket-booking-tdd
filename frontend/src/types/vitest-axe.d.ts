// vitest-axe registers `toHaveNoViolations` at runtime (src/test/setup.ts) and
// augments the legacy `Vi` namespace, which Vitest 5 no longer reads. This is a
// module augmentation, hence the import: without it TypeScript treats the block
// as a replacement and vitest stops exporting anything.
import 'vitest'

declare module 'vitest' {
  interface Assertion<T = unknown> {
    toHaveNoViolations(): T
  }
  interface AsymmetricMatchersContaining {
    toHaveNoViolations(): void
  }
}
