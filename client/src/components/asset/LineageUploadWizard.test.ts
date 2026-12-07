import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import Wizard from './LineageUploadWizard.vue'
import * as api from '../../services/customLineage'

vi.mock('../../services/customLineage', () => ({
  lineageLimits: vi.fn(),
  selectableLineageAssets: vi.fn(),
  validateLineage: vi.fn(),
  importLineage: vi.fn(),
  downloadLineageTemplate: vi.fn(),
}))
const document = {
  version: '1.0' as const,
  metadata: { name: 'Claims' },
  assets: [{ uri: 'mysql://source/db/policies', type: 'table' }],
  relations: [],
}
const valid = {
  valid: true,
  summary: {
    assets: 1,
    relations: 1,
    matched: 1,
    unresolved: 0,
    errors: 0,
    warnings: 0,
    created: 1,
    reused: 0,
    duplicates: 0,
  },
  issues: [],
  resolutions: [
    {
      uri: 'mysql://source/db/policies',
      type: 'table',
      status: 'Matched' as const,
      asset_id: 7,
      name: 'Policies',
    },
  ],
  document,
}
function setup() {
  // Isolate graph rendering so these tests exercise the upload workflow contract.
  return mount(Wizard, { global: { stubs: { CustomLineagePreview: true } } })
}
async function choose(wrapper: ReturnType<typeof setup>, name = 'claims.json') {
  // Browser file selection supplies File.text even on the lightweight test DOM.
  const file = new File([JSON.stringify(document)], name, { type: 'application/json' })
  Object.defineProperty(file, 'text', { value: async () => JSON.stringify(document) })
  const input = wrapper.get('input[type=file]')
  Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
  await input.trigger('change')
  await flushPromises()
}
function button(wrapper: ReturnType<typeof setup>, text: string) {
  // Match the accessible action text rather than relying on layout order.
  return wrapper.findAll('button').find((item) => item.text().includes(text))!
}
beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.lineageLimits).mockResolvedValue({
    max_bytes: 2000000,
    max_assets: 500,
    max_relations: 1000,
    max_column_mappings: 1000,
  })
  vi.mocked(api.selectableLineageAssets).mockResolvedValue({
    items: [{ id: 7, name: 'Policies', external_qualified_name: document.assets[0].uri } as never],
    total: 1,
  })
  vi.mocked(api.validateLineage).mockResolvedValue(valid)
  vi.mocked(api.importLineage).mockResolvedValue(valid)
})
describe('Lineage upload', () => {
  it('accepts JSON and displays filename without persisting during upload', async () => {
    const wrapper = setup()
    await flushPromises()
    await choose(wrapper)
    expect(wrapper.text()).toContain('claims.json')
    expect(api.importLineage).not.toHaveBeenCalled()
    expect(api.validateLineage).not.toHaveBeenCalled()
    expect(wrapper.findAll('.custom-lineage-code-line').length).toBeGreaterThan(0)
    expect(wrapper.get('.custom-lineage-line-number').attributes('aria-hidden')).toBe('true')
  })
  it('rejects unsupported files and permits removing a selection', async () => {
    const wrapper = setup()
    await flushPromises()
    await choose(wrapper, 'claims.csv')
    expect(wrapper.get('[role=alert]').text()).toContain('.json')
    expect(button(wrapper, 'Validate file').attributes('disabled')).toBeDefined()
    await choose(wrapper)
    await button(wrapper, 'Remove file').trigger('click')
    expect(wrapper.text()).not.toContain('claims.json')
  })
  it('shows matching results and imports only after review', async () => {
    const wrapper = setup()
    await flushPromises()
    await choose(wrapper)
    await button(wrapper, 'Validate file').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Matched')
    expect(wrapper.text()).toContain('Policies')
    expect(wrapper.get('[aria-current=step]').text()).toContain('Validate & Match')
    expect(wrapper.findAll('.custom-lineage-metrics > div')).toHaveLength(4)
    expect(
      wrapper.get('details.custom-lineage-resolution-panel').attributes('open'),
    ).toBeUndefined()
    await button(wrapper, 'Continue to review').trigger('click')
    expect(button(wrapper, 'Import lineage').attributes('disabled')).toBeUndefined()
    await button(wrapper, 'Import lineage').trigger('click')
    await flushPromises()
    expect(api.importLineage).toHaveBeenCalledOnce()
    expect(wrapper.emitted('imported')).toHaveLength(1)
  })
  it('blocks review on errors and presents warnings separately', async () => {
    vi.mocked(api.validateLineage).mockResolvedValue({
      ...valid,
      valid: false,
      issues: [
        {
          severity: 'error',
          code: 'ASSET_NOT_FOUND',
          path: 'assets[0]',
          message: 'Choose an existing asset.',
        },
        {
          severity: 'warning',
          code: 'CYCLE_DETECTED',
          path: 'relations',
          message: 'Review this cycle.',
        },
      ],
    })
    const wrapper = setup()
    await flushPromises()
    await choose(wrapper)
    await button(wrapper, 'Validate file').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Choose an existing asset.')
    expect(wrapper.text()).toContain('Review this cycle.')
    expect(button(wrapper, 'Continue to review').attributes('disabled')).toBeDefined()
  })
  it('invalidates readiness after an explicit resolution selection', async () => {
    const wrapper = setup()
    await flushPromises()
    await choose(wrapper)
    await button(wrapper, 'Validate file').trigger('click')
    await flushPromises()
    await wrapper.get('select').setValue('7')
    expect(button(wrapper, 'Continue to review').attributes('disabled')).toBeDefined()
    await button(wrapper, 'Validate file').trigger('click')
    await flushPromises()
    expect(api.validateLineage).toHaveBeenLastCalledWith(
      expect.objectContaining({ mappings: { [document.assets[0].uri]: 7 } }),
    )
  })
  it('surfaces import failures without reporting success', async () => {
    vi.mocked(api.importLineage).mockRejectedValue(new Error('Denied'))
    const wrapper = setup()
    await flushPromises()
    await choose(wrapper)
    await button(wrapper, 'Validate file').trigger('click')
    await flushPromises()
    await button(wrapper, 'Continue to review').trigger('click')
    await button(wrapper, 'Import lineage').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('Import failed')
    expect(wrapper.emitted('imported')).toBeUndefined()
  })
})

// Creation choices must be deliberate and cannot inherit a previous validation result.
it('requires explicit creation and revalidation for a missing qualified path', async () => {
  vi.mocked(api.validateLineage).mockResolvedValue({
    ...valid,
    valid: false,
    resolutions: [
      {
        uri: document.assets[0].uri,
        type: 'table',
        status: 'Not found',
        can_create: true,
        source_system_name: 'Policy source',
      },
    ],
  })
  const wrapper = setup()
  await flushPromises()
  await choose(wrapper)
  await button(wrapper, 'Validate file').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('Create during import in Policy source')
  expect((wrapper.get('input[type=checkbox]').element as HTMLInputElement).checked).toBe(false)
  await wrapper.get('input[type=checkbox]').setValue(true)
  expect(button(wrapper, 'Continue to review').attributes('disabled')).toBeDefined()
  vi.mocked(api.validateLineage).mockResolvedValue({
    ...valid,
    summary: { ...valid.summary, assets_created: 1 },
  })
  await button(wrapper, 'Validate file').trigger('click')
  await flushPromises()
  expect(api.validateLineage).toHaveBeenLastCalledWith(
    expect.objectContaining({ create_assets: [document.assets[0].uri], mappings: {} }),
  )
  await button(wrapper, 'Continue to review').trigger('click')
  expect(wrapper.text()).toContain('1 assets to create')
})
