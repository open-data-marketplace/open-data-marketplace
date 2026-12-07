import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  createCDE,
  updateCDE,
  transitionCDE,
  listCDEs,
  CDEValidationError,
} from './criticalDataElements'
import type { CDE } from './criticalDataElements'
import { ApiError } from './auth'
afterEach(() => vi.unstubAllGlobals())
describe('CDE API contract', () => {
  it('sends null enterprise scope without creating lifecycle metadata', async () => {
    // The frontend represents enterprise scope explicitly with JSON null.
    const fetch = vi.fn().mockResolvedValue(Response.json({ id: 1 }))
    vi.stubGlobal('fetch', fetch)
    await createCDE({
      business_term_id: 2,
      data_domain_id: null,
      criticality: 'CRITICAL',
      justification: 'Reliable reporting.',
    })
    const init = fetch.mock.calls[0][1] as RequestInit
    expect(fetch.mock.calls[0][0]).toBe('/api/critical-data-elements')
    expect(JSON.parse(String(init.body))).toMatchObject({ data_domain_id: null })
    expect(JSON.parse(String(init.body))).not.toHaveProperty('status')
  })
  it('sends the reviewed version on edits and lifecycle decisions', async () => {
    // Every mutation targets exactly the representation reviewed by the user.
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ id: 1 })))
    vi.stubGlobal('fetch', fetch)
    const row = { id: 1, row_version: 7 } as CDE
    await updateCDE(row, { justification: 'Updated reasoning.' })
    await transitionCDE(row, 'approve')
    for (const call of fetch.mock.calls)
      expect((call[1] as RequestInit).headers).toMatchObject({
        'If-Match': '"7"',
        'X-Marketplace-CSRF': '1',
      })
  })
  it('retains field-level FastAPI validation errors', async () => {
    // FastAPI field paths become form errors rather than an opaque generic failure.
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          Response.json(
            { detail: [{ loc: ['body', 'justification'], msg: 'Required' }] },
            { status: 422 },
          ),
        ),
    )
    await expect(
      createCDE({ business_term_id: 2, criticality: 'HIGH', justification: '' }),
    ).rejects.toMatchObject({
      fields: { justification: 'Required' },
    } satisfies Partial<CDEValidationError>)
  })
  it('explains stale record conflicts', async () => {
    // Users retain their draft but must review a current representation before retrying.
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(Response.json({ detail: 'stale' }, { status: 412 })),
    )
    await expect(updateCDE({ id: 1, row_version: 1 } as CDE, {})).rejects.toMatchObject({
      status: 412,
      message: expect.stringContaining('changed since'),
    })
  })
  it('preserves 403 and 409 responses', async () => {
    // Authorization changes and duplicate designations remain deliberate API errors.
    for (const status of [403, 409]) {
      vi.stubGlobal(
        'fetch',
        vi
          .fn()
          .mockResolvedValue(
            Response.json({ detail: 'Governance operation rejected' }, { status }),
          ),
      )
      await expect(
        createCDE({ business_term_id: 2, criticality: 'HIGH', justification: 'Reason' }),
      ).rejects.toBeInstanceOf(ApiError)
    }
  })
  it('sends filters and cancellation through the existing client', async () => {
    // Server pagination and privacy-aware counts remain the source of truth.
    const fetch = vi.fn().mockResolvedValue(Response.json({ items: [], total: 0 }))
    vi.stubGlobal('fetch', fetch)
    const controller = new AbortController()
    await listCDEs(new URLSearchParams({ search: 'Policy', offset: '10' }), controller.signal)
    expect(fetch.mock.calls[0][0]).toContain('search=Policy&offset=10')
    expect(fetch.mock.calls[0][1].signal).toBe(controller.signal)
  })
})
