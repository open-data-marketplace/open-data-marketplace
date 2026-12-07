import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  commitExcelImport,
  downloadGlossaryExcel,
  getExcelImport,
  GlossaryExcelError,
  stageGlossaryExcel,
} from './glossaryExcel'

afterEach(() => {
  // Blob cleanup timers and mocked browser globals never escape their transport test.
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
describe('Glossary Excel transport', () => {
  it('uploads multipart with CSRF intent and retains the session ETag', async () => {
    // Staging is one upload request, with no automatic commit or manual multipart content type.
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ id: 'import', row_version: 3, summary: {}, rows: [] }), {
        headers: { ETag: '"3"' },
      }),
    )
    vi.stubGlobal('fetch', fetcher)
    const result = await stageGlossaryExcel(12, new File(['xlsx'], 'terms.xlsx'))
    expect(result.etag).toBe('"3"')
    expect(result.session.summary.invalid).toBe(0)
    expect(fetcher).toHaveBeenCalledWith(
      '/api/glossaries/12/excel-imports',
      expect.objectContaining({
        method: 'POST',
        body: expect.any(FormData),
        credentials: 'same-origin',
        headers: { 'X-Marketplace-CSRF': '1' },
      }),
    )
    expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('downloads the whole workbook with its API filename and releases the blob URL', async () => {
    // Exports never inherit local pagination or search filters from the visible Terms table.
    vi.useFakeTimers()
    const fetcher = vi.fn().mockResolvedValue(
      new Response('xlsx', {
        headers: { 'Content-Disposition': 'attachment; filename="Customer-glossary.xlsx"' },
      }),
    )
    vi.stubGlobal('fetch', fetcher)
    const revokeURL = vi.fn()
    vi.stubGlobal(
      'URL',
      class extends URL {
        static createObjectURL = vi.fn().mockReturnValue('blob:excel')
        static revokeObjectURL = revokeURL
      },
    )
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      expect(this.download).toBe('Customer-glossary.xlsx')
    })
    try {
      await downloadGlossaryExcel(12, 'export')
    } finally {
      click.mockRestore()
    }
    expect(fetcher).toHaveBeenCalledWith(
      '/api/glossaries/12/export/excel',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(revokeURL).not.toHaveBeenCalled()
    vi.runAllTimers()
    expect(revokeURL).toHaveBeenCalledWith('blob:excel')
  })
  it('retains structured error status for expiry and permission recovery', async () => {
    // JSON failures cannot be mistaken for downloadable Excel workbooks.
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: { code: 'import_expired', message: 'Upload a new workbook.' },
          }),
          { status: 410 },
        ),
      ),
    )
    await expect(getExcelImport(12, 'expired')).rejects.toMatchObject({
      message: 'Upload a new workbook.',
      status: 410,
    })
  })
  it('sends the exact review version for commit and rejects failed requests', async () => {
    // Retrying this path uses the same import identity and preserves backend idempotency.
    const fetcher = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ detail: 'A term changed.' }), { status: 409 }),
      )
    vi.stubGlobal('fetch', fetcher)
    await expect(commitExcelImport(12, 'import', '"7"')).rejects.toBeInstanceOf(GlossaryExcelError)
    expect(fetcher).toHaveBeenCalledWith(
      '/api/glossaries/12/excel-imports/import/commit',
      expect.objectContaining({ headers: { 'If-Match': '"7"', 'X-Marketplace-CSRF': '1' } }),
    )
  })
})
