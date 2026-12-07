import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import Page from './DataAssetEditPage.vue'
import AppSelect from '../shared/AppSelect.vue'
import { getEffectiveCapabilities } from '../../services/authorization'
import { getAssetForEdit, updateAssetBusinessMetadata, type AssetEdit } from '../../services/assets'
import {
  getAssetLogicalEditor,
  searchAssetLogicalOptions,
  updateAssetLogicalLink,
} from '../../services/assetLogicalLinks'
import type { User } from '../../services/auth'
import type { LogicalRepresentationEditor } from '../../services/generated/logical_representation_editor'

vi.mock('../../services/authorization', () => ({ getEffectiveCapabilities: vi.fn() }))
vi.mock('../../services/assets', () => ({
  getAssetForEdit: vi.fn(),
  updateAssetBusinessMetadata: vi.fn(),
  assetStatusLabels: { active: 'Active' },
}))
vi.mock('../../services/assetLogicalLinks', () => ({
  getAssetLogicalEditor: vi.fn(),
  searchAssetLogicalOptions: vi.fn(),
  updateAssetLogicalLink: vi.fn(),
}))
const user = { id: 1, role: 'admin' } as User
const asset: AssetEdit = {
  id: 5,
  name: 'customer_master',
  display_name: 'Customer master',
  description: 'Customer records',
  external_qualified_name: 'crm.core.customer_master',
  asset_type: { id: 4, code: 'table', name: 'Custom table label' },
  source_system: { id: 2, name: 'CRM' },
  status: 'active',
  owner: null,
  updated_at: '2026-11-08T10:00:00Z',
}
const state: LogicalRepresentationEditor = {
  version: 'a'.repeat(64),
  model: {
    id: 3,
    name: 'Customer Model',
    kind: 'logical_data_model',
    model_id: 3,
    context: 'CUSTOMER',
  },
  logical: {
    id: 11,
    name: 'Customer',
    kind: 'logical_entity',
    model_id: 3,
    context: 'Customer Model · CUSTOMER',
  },
  logical_count: 1,
}
beforeEach(() => {
  // Assets resolve semantic level from their stable type code rather than editable display labels.
  vi.mocked(getEffectiveCapabilities)
    .mockReset()
    .mockResolvedValue({ resource_type: 'data_asset', edit: true, manage_logical_mappings: true })
  vi.mocked(getAssetForEdit).mockReset().mockResolvedValue(asset)
  vi.mocked(updateAssetBusinessMetadata).mockReset()
  vi.mocked(getAssetLogicalEditor).mockReset().mockResolvedValue(state)
  vi.mocked(searchAssetLogicalOptions).mockReset().mockResolvedValue([])
  vi.mocked(updateAssetLogicalLink).mockReset().mockResolvedValue(state)
})
it.each(['table', 'collection'])(
  'scopes %s representations and saves only the logical link',
  async (kind) => {
    vi.mocked(getAssetForEdit).mockResolvedValue({
      ...asset,
      asset_type: { id: 4, code: kind, name: kind },
    })
    // Changing model requires explicit replacement and sends no metadata or business-layer fields.
    const page = mount(Page, { props: { assetId: 5, currentUser: user } })
    await flushPromises()
    expect(page.findAllComponents(AppSelect)[1]?.props()).toMatchObject({
      label: 'Logical Entity',
      modelValue: 11,
    })
    page.findAllComponents(AppSelect)[0]?.vm.$emit('update:modelValue', 4)
    await flushPromises()
    expect(page.text()).toContain('Scope changed')
    const form = page.get('form[aria-label="Edit logical representation"]')
    expect(form.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    const target = page.findAllComponents(AppSelect)[1]?.props() as {
      remoteSearch: (query: string) => Promise<unknown>
    }
    await target.remoteSearch('Policy')
    expect(searchAssetLogicalOptions).toHaveBeenLastCalledWith(5, 'logical', 'Policy', undefined, 4)
    page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', 12)
    await flushPromises()
    await form.trigger('submit')
    await flushPromises()
    expect(updateAssetLogicalLink).toHaveBeenCalledWith(5, {
      version: state.version,
      logical_concept_id: 12,
      logical_model_id: 4,
    })
    expect(updateAssetBusinessMetadata).not.toHaveBeenCalled()
    page.unmount()
  },
)
it.each(['column', 'field'])(
  'offers Attributes for %s and no representation control for Views',
  async (kind) => {
    // Display labels cannot make a View selectable as an Entity implementation.
    vi.mocked(getAssetForEdit).mockResolvedValue({
      ...asset,
      asset_type: { id: 7, code: kind, name: kind },
    })
    const page = mount(Page, { props: { assetId: 5, currentUser: user } })
    await flushPromises()
    expect(page.findAllComponents(AppSelect)[1]?.props()).toMatchObject({
      label: 'Logical Attribute',
    })
    page.unmount()
    vi.mocked(getAssetLogicalEditor).mockClear()
    vi.mocked(getAssetForEdit).mockResolvedValue({
      ...asset,
      asset_type: { id: 8, code: 'view', name: 'Table' },
    })
    const view = mount(Page, { props: { assetId: 5, currentUser: user } })
    await flushPromises()
    expect(view.find('[aria-label="Edit logical representation"]').exists()).toBe(false)
    expect(getAssetLogicalEditor).not.toHaveBeenCalled()
    view.unmount()
  },
)
it('prevents concurrent metadata edits while saving a representation', async () => {
  // Separate save actions cannot race or discard the other form's draft.
  let finish: ((value: LogicalRepresentationEditor) => void) | undefined
  vi.mocked(updateAssetLogicalLink).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  const page = mount(Page, { props: { assetId: 5, currentUser: user } })
  await flushPromises()
  await page.get('textarea').setValue('A reviewed customer definition')
  page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', null)
  await flushPromises()
  await page.get('form[aria-label="Edit logical representation"]').trigger('submit')
  await flushPromises()
  expect(page.get('textarea').attributes('disabled')).toBeDefined()
  expect(page.get('.data-asset-edit-primary').attributes('disabled')).toBeDefined()
  finish?.({ ...state, logical: null, model: null, logical_count: 0 })
  await flushPromises()
  expect(page.get('textarea').element.value).toBe('A reviewed customer definition')
  expect(page.get('.data-asset-edit-primary').attributes('disabled')).toBeUndefined()
  page.unmount()
})
