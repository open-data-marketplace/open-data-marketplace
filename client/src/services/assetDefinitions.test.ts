import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  exportAssetDefinitions,
  importAssetDefinitions,
  previewAssetDefinitions,
} from './assetDefinitions'

afterEach(() => {
  // Release transport and browser mocks between independent workbook requests.
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})
describe('Asset definition transport', () => {
  it('uploads the attachment with session and CSRF handling, and confirms separately', async () => {
    // Multipart boundaries belong to the browser; preview never automatically imports the file.
    const fetcher = vi
      .fn()
      .mockImplementation(async () => new Response(JSON.stringify({ token: 'proof', updated: 2 })))
    vi.stubGlobal('fetch', fetcher)
    const file = new File(['xlsx'], 'definitions.xlsx')
    await previewAssetDefinitions(5, file)
    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(fetcher).toHaveBeenCalledWith(
      '/api/assets/5/definitions/preview',
      expect.objectContaining({
        method: 'POST',
        credentials: 'same-origin',
        body: expect.any(FormData),
        headers: { 'X-Marketplace-CSRF': '1' },
      }),
    )
    await importAssetDefinitions(5, file, 'proof')
    const confirmation = fetcher.mock.calls[1][1] as RequestInit
    expect((confirmation.body as FormData).get('token')).toBe('proof')
    expect(fetcher.mock.calls[1][0]).toBe('/api/assets/5/definitions/import')
  })
  it('downloads immediately and releases its blob after the browser starts consuming it', async () => {
    // One menu action creates an Excel download, independently of the detail page's visible children.
    vi.useFakeTimers()
    const fetcher = vi.fn().mockResolvedValue(new Response('xlsx'))
    vi.stubGlobal('fetch', fetcher)
    const revoke = vi.fn()
    vi.stubGlobal(
      'URL',
      class extends URL {
        static createObjectURL = vi.fn().mockReturnValue('blob:definitions')
        static revokeObjectURL = revoke
      },
    )
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      expect(this.download).toBe('asset-5-definitions.xlsx')
    })
    await exportAssetDefinitions(5)
    expect(click).toHaveBeenCalledOnce()
    expect(revoke).not.toHaveBeenCalled()
    vi.runAllTimers()
    expect(revoke).toHaveBeenCalledWith('blob:definitions')
  })
  it('keeps server rejection text and status for the modal', async () => {
    // Failed requests cannot be mistaken for successful imports or workbook downloads.
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          new Response(JSON.stringify({ detail: 'The preview expired.' }), { status: 409 }),
        ),
    )
    await expect(
      importAssetDefinitions(5, new File(['xlsx'], 'file.xlsx'), 'expired'),
    ).rejects.toMatchObject({ status: 409, message: 'The preview expired.' })
  })
})
