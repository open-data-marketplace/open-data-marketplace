import { beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import Page from './CustomLineagePage.vue'
import * as api from '../../services/customLineage'
import * as assets from '../../services/assets'

vi.mock('../../services/assets', () => ({ getAsset: vi.fn(), listAssetTypes: vi.fn() }))
vi.mock('../../services/customLineage', () => ({
  lineageWriteAccess: vi.fn(),
  selectableLineageAssets: vi.fn(),
  validateManualLineage: vi.fn(),
  createManualLineage: vi.fn(),
}))
const asset = {
  id: 7,
  name: 'policies',
  asset_type_id: 5,
  asset_type: { code: 'table' },
  external_qualified_name: 'mysql://source/db/policies',
}
const target = { ...asset, id: 8, name: 'claims' }
function setup() {
  // Test page coordination independently of graph geometry and file reading.
  return mount(Page, {
    props: { assetId: 7 },
    global: { stubs: { CustomLineagePreview: true, LineageUploadWizard: true } },
  })
}
beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(assets.getAsset).mockResolvedValue(asset as never)
  vi.mocked(assets.listAssetTypes).mockResolvedValue({
    items: [{ id: 5, code: 'table' }],
    total: 1,
  } as never)
  vi.mocked(api.lineageWriteAccess).mockResolvedValue(true)
  vi.mocked(api.selectableLineageAssets).mockResolvedValue({
    items: [asset, target],
    total: 2,
  } as never)
  vi.mocked(api.validateManualLineage).mockResolvedValue({ valid: true })
  vi.mocked(api.createManualLineage).mockResolvedValue({ valid: true })
})
it('preselects the originating asset without duplicating repeated selections', async () => {
  const wrapper = setup()
  await flushPromises()
  const select = wrapper.findAll('button').find((item) => item.text().includes('✓ policies'))!
  await select.trigger('click')
  expect(wrapper.findAll('select')[0].findAll('option')).toHaveLength(2)
  expect(wrapper.text()).toContain('Starting asset: policies')
  // Creation shares the Asset hero and one bounded body for context and editing controls.
  const hero = wrapper.get('.entity-hero--bleed')
  expect(hero.attributes('data-hero-family')).toBe('asset')
  expect(hero.attributes('data-hero-variant')).toBe('graphical')
  expect(hero.get('.app-breadcrumb').attributes('data-breadcrumb-placement')).toBe('integrated')
  expect(hero.find('.custom-lineage-context').exists()).toBe(false)
  const content = wrapper.get('.custom-lineage-content')
  expect(content.get('.custom-lineage-context').attributes('aria-label')).toBe('Starting asset')
  expect(content.find('.custom-lineage-context svg').exists()).toBe(true)
  expect(content.find('.custom-lineage-manual-layout').exists()).toBe(true)
  expect(wrapper.findAll('h1')).toHaveLength(1)
  expect(wrapper.findAll('.app-breadcrumb')).toHaveLength(1)
})
it('opens Upload lineage and forwards success for parent navigation', async () => {
  const wrapper = setup()
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((item) => item.text() === 'Upload lineage')!
    .trigger('click')
  const upload = wrapper.findComponent({ name: 'LineageUploadWizard' })
  expect(upload.exists()).toBe(true)
  expect(wrapper.get('h1').text()).toBe('Upload lineage')
  expect(upload.element.closest('.custom-lineage-content')).not.toBeNull()
  upload.vm.$emit('imported')
  expect(wrapper.emitted('done')).toHaveLength(1)
})
it('creates a directed manual relationship through the shared validator', async () => {
  const wrapper = setup()
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((item) => item.text().includes('+ claims'))!
    .trigger('click')
  const selects = wrapper.findAll('select')
  await selects[0].setValue('7')
  await selects[1].setValue('8')
  await wrapper.get('.custom-lineage-connections').trigger('submit')
  await wrapper
    .findAll('button')
    .find((item) => item.text() === 'Create lineage')!
    .trigger('click')
  await flushPromises()
  expect(api.createManualLineage).toHaveBeenCalledWith(
    expect.objectContaining({
      asset_ids: [7, 8],
      relations: [expect.objectContaining({ source_asset_id: 7, target_asset_id: 8 })],
    }),
  )
  expect(wrapper.emitted('done')).toHaveLength(1)
})
it('denies creation when the server denies the initiating asset', async () => {
  vi.mocked(api.lineageWriteAccess).mockResolvedValue(false)
  const wrapper = setup()
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('do not have permission')
  expect(wrapper.find('.custom-lineage-manual-layout').exists()).toBe(false)
  expect(api.createManualLineage).not.toHaveBeenCalled()
})
