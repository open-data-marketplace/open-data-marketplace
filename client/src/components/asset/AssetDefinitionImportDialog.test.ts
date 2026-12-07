import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AssetDefinitionImportDialog from './AssetDefinitionImportDialog.vue'
import { importAssetDefinitions, previewAssetDefinitions } from '../../services/assetDefinitions'

vi.mock('../../services/assetDefinitions', () => ({
  importAssetDefinitions: vi.fn(),
  previewAssetDefinitions: vi.fn(),
}))
const valid = {
  rows: [
    {
      row: 2,
      global_asset_name: 'warehouse::customer.id',
      current_description: 'Old meaning',
      description: 'New meaning',
      action: 'changed' as const,
    },
  ],
  issues: [],
  changed: 1,
  unchanged: 0,
  blank: 0,
  token: 'review-token',
}
let wrapper: ReturnType<typeof mount>

beforeEach(() => {
  // Each dialog starts with an independent attachment and review, as in the real Asset Actions menu.
  vi.resetAllMocks()
  wrapper = mount(AssetDefinitionImportDialog, {
    attachTo: document.body,
    props: { assetId: 5, assetName: 'customer' },
  })
})
afterEach(() => {
  // Restore modal inertness and focus so later component tests receive normal keyboard input.
  wrapper.unmount()
})
async function attach(name = 'definitions.xlsx') {
  // Simulate the native single-file picker without reaching into the component's private state.
  const file = new File(['xlsx'], name)
  const input = wrapper.get('input[type="file"]')
  Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
  await input.trigger('change')
  return file
}
function button(label: string) {
  // Locate actions by the text a steward sees, including the reviewed update count.
  return wrapper.findAll('button').find((candidate) => candidate.text() === label)!
}
describe('Asset definition import', () => {
  it('has one file picker and never saves before explicit review confirmation', async () => {
    // The original upload remains read-only until the steward accepts the displayed definitions.
    expect(wrapper.findAll('input')).toHaveLength(1)
    expect(button('Validate file').attributes('disabled')).toBeDefined()
    vi.mocked(previewAssetDefinitions).mockResolvedValue(valid)
    vi.mocked(importAssetDefinitions).mockResolvedValue({ updated: 1 })
    const file = await attach()
    await button('Validate file').trigger('click')
    await flushPromises()
    expect(previewAssetDefinitions).toHaveBeenCalledWith(5, file)
    expect(importAssetDefinitions).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Old meaning')
    expect(wrapper.text()).toContain('New meaning')
    await button('Import 1 definitions').trigger('click')
    await flushPromises()
    expect(importAssetDefinitions).toHaveBeenCalledWith(5, file, 'review-token')
    expect(wrapper.emitted('imported')).toEqual([[1]])
  })
  it('shows row errors and does not offer confirmation for a rejected workbook', async () => {
    // A single invalid name blocks the entire file, with the original Excel row retained.
    vi.mocked(previewAssetDefinitions).mockResolvedValue({
      ...valid,
      token: null,
      issues: [{ row: 4, message: 'Unknown global Asset name.' }],
    })
    await attach()
    await button('Validate file').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Row 4: Unknown global Asset name.')
    expect(wrapper.text()).toContain('no changes saved')
    expect(button('Import 1 definitions')).toBeUndefined()
    expect(importAssetDefinitions).not.toHaveBeenCalled()
  })
  it('invalidates a review when a different file is selected and rejects non-Excel files', async () => {
    // Previously approved wording cannot be reused for a replacement attachment.
    vi.mocked(previewAssetDefinitions).mockResolvedValue(valid)
    await attach()
    await button('Validate file').trigger('click')
    await flushPromises()
    await attach('wrong.csv')
    expect(wrapper.text()).not.toContain('Review definitions')
    await button('Validate file').trigger('click')
    expect(wrapper.get('[role="alert"]').text()).toContain('Choose an .xlsx workbook')
    expect(previewAssetDefinitions).toHaveBeenCalledTimes(1)
  })
  it('discards a stale confirmation and requires validation again', async () => {
    // An intervening Asset edit keeps its wording and sends the user back to a fresh preview.
    vi.mocked(previewAssetDefinitions).mockResolvedValue(valid)
    vi.mocked(importAssetDefinitions).mockRejectedValue(
      new Error('Assets changed. Validate the file again.'),
    )
    await attach()
    await button('Validate file').trigger('click')
    await flushPromises()
    await button('Import 1 definitions').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Assets changed')
    expect(button('Validate file')).toBeDefined()
    expect(wrapper.emitted('imported')).toBeUndefined()
  })
  it('disables all changes and dismissal while validation is pending', async () => {
    // Closing a pending operation cannot misleadingly suggest that its request was cancelled.
    vi.mocked(previewAssetDefinitions).mockReturnValue(new Promise(() => {}))
    await attach()
    await button('Validate file').trigger('click')
    expect(button('Cancel').attributes('disabled')).toBeDefined()
    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('close')).toBeUndefined()
  })
})
