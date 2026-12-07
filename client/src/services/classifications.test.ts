import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  classificationHref,
  getEffectiveClassifications,
  removeClassification,
  updateClassification,
  type AssignmentResponse,
} from './classifications'

afterEach(() => vi.unstubAllGlobals())

describe('classification API integration', () => {
  it('deduplicates visible targets and keeps requests within the backend limit', async () => {
    // Large callers reuse the supported batch contract without one request per Asset.
    const fetch = vi.fn(
      async (_url, init) =>
        new Response(
          JSON.stringify(
            JSON.parse(init.body).targets.map((target: object) => ({
              ...target,
              effective_classification: { code: 'UNCLASSIFIED', rank: null },
            })),
          ),
        ),
    )
    vi.stubGlobal('fetch', fetch)
    const targets = Array.from({ length: 101 }, (_, index) => ({
      target_type: 'DATA_ASSET' as const,
      target_id: index + 1,
    }))
    const rows = await getEffectiveClassifications([...targets, targets[0]])
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(rows).toHaveLength(101)
    expect(JSON.parse(fetch.mock.calls[0][1].body).targets).toHaveLength(100)
  })
  it('sends reviewed row versions for changes and removal', async () => {
    // Both mutations must preserve the existing If-Match protection.
    const fetch = vi.fn().mockImplementation(async () => new Response('{}'))
    vi.stubGlobal('fetch', fetch)
    const row = { id: 9, row_version: 7 } as AssignmentResponse
    await updateClassification(row, { classification_id: 2 })
    await removeClassification(row)
    for (const call of fetch.mock.calls) expect(call[1].headers['If-Match']).toBe('"7"')
  })
  it('links every supported classification target to its existing detail route', () => {
    // Reusable components do not invent separate classification entity pages.
    expect(classificationHref({ target_type: 'DATA_ASSET', target_id: 4 })).toBe('#assets/4')
    expect(classificationHref({ target_type: 'CRITICAL_DATA_ELEMENT', target_id: 4 })).toBe(
      '#critical-data-elements/4',
    )
    expect(classificationHref({ target_type: 'DATA_PRODUCT', target_id: 4 })).toBe('#products/4')
    expect(classificationHref({ target_type: 'TAG', target_id: 4 })).toBe('#tags/4')
  })
})
