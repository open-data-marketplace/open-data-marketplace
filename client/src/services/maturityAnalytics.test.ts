import { afterEach, describe, expect, it, vi } from 'vitest'
import { request } from './auth'
import { getMaturityOverlap, getMaturitySources, getContractDiagnostics } from './maturityAnalytics'
import { overlap, sources, diagnostics } from '../../e2e/fixtures/maturity-analytics'

vi.mock('./auth', () => ({ request: vi.fn() }))
afterEach(() => vi.clearAllMocks())
describe('deterministic analytical pagination', () => {
  it('posts typed selection to checked read-only operations without invoking the assistant', async () => {
    const signal = new AbortController().signal
    await getMaturityOverlap(overlap.request, signal)
    expect(request).toHaveBeenLastCalledWith(
      '/data-management-maturity/analysis/overlap',
      'POST',
      overlap.request,
      undefined,
      signal,
    )
    await getMaturitySources(sources.request, signal)
    expect(request).toHaveBeenLastCalledWith(
      '/data-management-maturity/analysis/sources',
      'POST',
      sources.request,
      undefined,
      signal,
    )
    await getContractDiagnostics(diagnostics.request, signal)
    expect(request).toHaveBeenLastCalledWith(
      '/data-management-maturity/analysis/contract-diagnostics',
      'POST',
      diagnostics.request,
      undefined,
      signal,
    )
  })
})
