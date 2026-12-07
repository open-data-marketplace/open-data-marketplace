import { describe, expect, it } from 'vitest'
import { ApiError } from './auth'
import { revisionError } from './ducRevisions'
describe('revision validation diagnostics', () => {
  it('renders structured field messages without rejected inputs or private exception context', () => {
    // The owner gets an actionable Asset path while transport details remain outside the visible error.
    const issue = {
      layer: 'marketplace',
      code: 'FILTER_VALUE',
      path: 'row_filters/one',
      message: 'Expected a numeric value',
      input: 'private input',
      ctx: { internal: 'private context' },
    }
    expect(revisionError(new ApiError('Generic', 422, [issue]), 'Fallback')).toBe(
      'row_filters/one: Expected a numeric value',
    )
    expect(revisionError(new ApiError('Forbidden', 403), 'Fallback')).toBe('Forbidden')
    expect(revisionError(null, 'Fallback')).toBe('Fallback')
  })
})
