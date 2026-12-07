import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { request } from './auth'
import { setAnonymousVisitor } from './accessState'
import { lineageWriteAccess } from './customLineage'

vi.mock('./auth', () => ({ request: vi.fn() }))
beforeEach(() => {
  // Each visitor starts with an independent identity and transport history.
  setAnonymousVisitor(false)
  vi.mocked(request).mockReset()
})
afterEach(() => {
  // Anonymous mode must not leak into other feature tests.
  setAnonymousVisitor(false)
})
it('denies anonymous lineage management without requesting a privileged endpoint', async () => {
  // Ordinary public graph reads should not generate permission-probe errors or login prompts.
  setAnonymousVisitor(true)
  await expect(lineageWriteAccess(42)).resolves.toBe(false)
  expect(request).not.toHaveBeenCalled()
})
it.each([true, false])('retains the authenticated server write decision: %s', async (allowed) => {
  // Signed-in access remains authoritative on the server, including its negative decisions.
  vi.mocked(request).mockResolvedValue(allowed)
  await expect(lineageWriteAccess(42)).resolves.toBe(allowed)
  expect(request).toHaveBeenCalledWith('/assets/42/lineage/write-access', 'GET')
})
