import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ManualAssetWorkbookDialog from './ManualAssetWorkbookDialog.vue'
import { importManualWorkbook, previewManualWorkbook } from '../../services/manualAssetWorkbook'

vi.mock('../../services/manualAssetWorkbook', () => ({
  importManualWorkbook: vi.fn(),
  previewManualWorkbook: vi.fn(),
}))

const sourceCode = 'legacy_claims'
const preview = {
  rows: [
    {
      row: 2,
      global_asset_name: 'legacy_claims::manual://legacy_claims/Policies/PolicyId',
      asset_type: 'column',
      action: 'update' as const,
      changes: [{ field: 'nullable', before: true, after: false }],
    },
  ],
  issues: [],
  created: 0,
  updated: 1,
  unchanged: 0,
  token: 'workbook-review',
}
let wrapper: ReturnType<typeof mount>

beforeEach(() => {
  // Start each scenario with a clean attachment and review.
  vi.resetAllMocks()
  wrapper = mount(ManualAssetWorkbookDialog, {
    attachTo: document.body,
    props: { sourceCode, sourceName: 'Legacy Claims' },
  })
})
afterEach(() => wrapper.unmount())

async function attach() {
  // Simulate selecting a workbook through the native file input.
  const file = new File(['xlsx'], 'assets.xlsx')
  const input = wrapper.get('input[type="file"]')
  Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
  await input.trigger('change')
  return file
}
function button(label: string) {
  // Use the labels displayed in the dialog footer.
  return wrapper.findAll('button').find((candidate) => candidate.text() === label)
}

describe('Manual Asset workbook', () => {
  it('reviews typed changes and commits only after explicit confirmation', async () => {
    // An explicit FALSE value is visible in the preview.
    vi.mocked(previewManualWorkbook).mockResolvedValue(preview)
    vi.mocked(importManualWorkbook).mockResolvedValue({ updated: 1 })
    const file = await attach()
    await button('Validate file')!.trigger('click')
    await flushPromises()
    expect(previewManualWorkbook).toHaveBeenCalledWith(sourceCode, file)
    expect(importManualWorkbook).not.toHaveBeenCalled()
    expect(wrapper.text()).toMatch(/true\s*→\s*false/)
    await button('Import 1 Asset')!.trigger('click')
    await flushPromises()
    expect(importManualWorkbook).toHaveBeenCalledWith(sourceCode, file, 'workbook-review')
    expect(wrapper.emitted('imported')).toEqual([[{ updated: 1 }]])
  })

  it('blocks confirmation and shows the original Excel row of an invalid parent', async () => {
    // An invalid preview stays in the dialog for correction and revalidation.
    vi.mocked(previewManualWorkbook).mockResolvedValue({
      ...preview,
      token: null,
      issues: [{ row: 7, message: 'Parent Table or View was not found.' }],
    })
    await attach()
    await button('Validate file')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Row 7 · Parent')
    expect(button('Import 1 Asset')).toBeUndefined()
  })

  it('returns a stale confirmation to validation without losing the attachment', async () => {
    // A fresher catalogue version requires a new preview of the same file.
    vi.mocked(previewManualWorkbook).mockResolvedValue(preview)
    vi.mocked(importManualWorkbook).mockRejectedValue(
      new Error('Catalogue changed. Validate again.'),
    )
    await attach()
    await button('Validate file')!.trigger('click')
    await flushPromises()
    await button('Import 1 Asset')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Catalogue changed')
    expect(button('Validate file')?.attributes('disabled')).toBeUndefined()
    expect(wrapper.emitted('imported')).toBeUndefined()
  })
})
