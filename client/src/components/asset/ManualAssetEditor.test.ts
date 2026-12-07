import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { loadManualAssetEditor, saveManualAssetEditor } from '../../services/manualAssetEditor'
import type { ManualAssetEditorRow } from '../../services/generated/manual_asset_editor_row'
import { resolveUnsavedDecision, unsavedDecision } from '../../composables/useUnsavedChanges'
import ManualAssetEditor from './ManualAssetEditor.vue'

vi.mock('../../services/manualAssetEditor', () => ({
  loadManualAssetEditor: vi.fn(),
  saveManualAssetEditor: vi.fn(),
}))

const column: ManualAssetEditorRow = {
  id: 1,
  name: 'PolicyId',
  global_asset_name: 'legacy::manual://legacy/Policies/PolicyId',
  parent_global_asset_name: 'legacy::manual://legacy/Policies',
  asset_type: 'column',
  status: 'active',
  version: 'revision-1',
  description: 'Unique identifier',
  data_type: 'integer',
  ordinal_position: 1,
  nullable: false,
}

let wrapper: ReturnType<typeof mount> | undefined
beforeEach(() => vi.resetAllMocks())
afterEach(() => {
  // Unmount every editor so the shared dirty-state guard cannot leak between tests.
  wrapper?.unmount()
})

describe('Manual Asset editor', () => {
  it('prefills values and submits edits across multiple pages in one request', async () => {
    // The editor pages the visible grid without discarding changes to earlier rows.
    const columns = Array.from({ length: 26 }, (_, index) => ({
      ...column,
      id: index + 1,
      name: index ? `Policy${index}` : column.name,
      global_asset_name: index
        ? `legacy::manual://legacy/Policies/Policy${index}`
        : column.global_asset_name,
    }))
    vi.mocked(loadManualAssetEditor).mockResolvedValue(columns)
    wrapper = mount(ManualAssetEditor, { props: { sourceCode: 'legacy', parentId: 13 } })
    await flushPromises()
    expect(
      wrapper.get<HTMLInputElement>('[aria-label="Data type for PolicyId"]').element.value,
    ).toBe('integer')
    expect(
      wrapper.get<HTMLSelectElement>('[aria-label="Nullable for PolicyId"]').element
        .selectedOptions[0]?.text,
    ).toBe('No')
    await wrapper.get('[aria-label="Description for PolicyId"]').setValue('Updated identifier')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')!
      .trigger('click')
    await wrapper.get('[aria-label="Position for Policy25"]').setValue('0')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="Position for Policy25"]').setValue('26')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(saveManualAssetEditor).toHaveBeenCalledOnce()
    expect(saveManualAssetEditor).toHaveBeenCalledWith('legacy', 13, {
      edits: [
        {
          global_asset_name: column.global_asset_name,
          version: column.version,
          description: 'Updated identifier',
        },
        {
          global_asset_name: columns[25].global_asset_name,
          version: column.version,
          ordinal_position: 26,
        },
      ],
    })
    expect(wrapper.emitted('saved')).toEqual([[2]])
  })

  it('keeps a rejected draft and confirms before discarding it', async () => {
    // Root rows expose description only, and stale saves preserve the user's text.
    vi.mocked(loadManualAssetEditor).mockResolvedValue([
      {
        ...column,
        name: 'Policies',
        asset_type: 'table',
        global_asset_name: 'legacy::manual://legacy/Policies',
        parent_global_asset_name: null,
      },
    ])
    vi.mocked(saveManualAssetEditor).mockRejectedValue(
      new Error('Policies changed. Reload the list.'),
    )
    wrapper = mount(ManualAssetEditor, { props: { sourceCode: 'legacy' } })
    await flushPromises()
    expect(wrapper.find('input').exists()).toBe(false)
    const description = wrapper.get<HTMLTextAreaElement>('[aria-label="Description for Policies"]')
    await description.setValue('New description')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Policies changed')
    expect(description.element.value).toBe('New description')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Cancel')!
      .trigger('click')
    expect(unsavedDecision.value).not.toBeNull()
    resolveUnsavedDecision(true)
    await flushPromises()
    expect(wrapper.emitted('cancel')).toEqual([[]])
  })
})
