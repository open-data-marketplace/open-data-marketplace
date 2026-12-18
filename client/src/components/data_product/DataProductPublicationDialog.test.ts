import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DataProductPublicationDialog from './DataProductPublicationDialog.vue'
import { ApiError } from '../../services/auth'
import { publicationDetails, publicationProduct } from './publicationFixtures'

const services = vi.hoisted(() => ({
  validate: vi.fn(),
  publish: vi.fn(),
  propose: vi.fn(),
  assets: vi.fn(),
}))
vi.mock('../../services/dataProductPublications', () => ({
  validateUiPublication: services.validate,
  publishUiPublication: services.publish,
  createUiMajorProposal: services.propose,
}))
vi.mock('../../services/dataProductAssets', () => ({
  getProductTableTypeId: async () => 4,
  listDataProductAssets: services.assets,
}))

function setup(newMajor = false) {
  return mount(DataProductPublicationDialog, {
    props: { product: publicationProduct, details: publicationDetails, newMajor },
    global: {
      stubs: {
        Teleport: true,
        MarketplaceDialog: { template: '<div><slot/><slot name="footer"/></div>' },
        DataProductAssetsManager: true,
      },
    },
  })
}
function button(wrapper: ReturnType<typeof setup>, label: string) {
  const result = wrapper.findAll('button').find((item) => item.text() === label)
  if (!result) throw new Error(`Missing publication control: ${label}`)
  return result
}

beforeEach(() => {
  vi.resetAllMocks()
  services.assets.mockResolvedValue({
    items: [{ asset: { id: 5, asset_type_id: 4 } }],
    total: 1,
  })
  services.validate.mockResolvedValue({
    valid: true,
    version: '1.1.1',
    expected_revision: 'reviewed-revision',
    comparison: { minimum_version_category: 'patch' },
    membership_changes: { retain: [5] },
    approval_requirements: { owner_acknowledgement_required: false },
    ready_to_publish: true,
    warnings: [],
    limitations: ['Physical runtime compatibility is not established.'],
  })
  services.publish.mockResolvedValue({})
  services.propose.mockResolvedValue({ id: 31 })
})

describe('governed UI publication', () => {
  it('carries all staged additions and their motivation into the existing minor-release request', async () => {
    const wrapper = mount(DataProductPublicationDialog, {
      props: {
        product: publicationProduct,
        details: publicationDetails,
        initialAssetIds: [6, 7],
        initialMotivation: 'Portfolio reporting extension.',
      },
      global: {
        stubs: {
          Teleport: true,
          MarketplaceDialog: { template: '<div><slot/><slot name="footer"/></div>' },
          DataProductAssetsManager: true,
        },
      },
    })
    await flushPromises()
    expect(wrapper.get('input').element.value).toBe('1.2.0')
    await button(wrapper, 'Validate publication').trigger('click')
    await flushPromises()
    expect(services.validate).toHaveBeenCalledWith(
      30,
      expect.objectContaining({
        version: '1.2.0',
        exposed_asset_ids: [5, 6, 7],
        motivation: 'Portfolio reporting extension.',
      }),
    )
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await button(wrapper, 'Publish validated release').trigger('click')
    await flushPromises()
    expect(services.publish).toHaveBeenCalledWith(
      30,
      expect.objectContaining({
        exposed_asset_ids: [5, 6, 7],
        motivation: 'Portfolio reporting extension.',
        confirmed: true,
        expected_revision: 'reviewed-revision',
      }),
    )
    wrapper.unmount()
  })
  it('provides six visible rows for the release purpose', async () => {
    const wrapper = setup()
    await flushPromises()
    expect(wrapper.get('textarea').attributes('rows')).toBe('6')
    expect(wrapper.get('textarea').element.value).toBe(publicationProduct.definition)
    wrapper.unmount()
  })

  it('requires validation and confirmation and discards approval when the declaration changes', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input').setValue('1.1.1')
    expect(button(wrapper, 'Publish validated release').attributes('disabled')).toBeDefined()
    await button(wrapper, 'Validate publication').trigger('click')
    await flushPromises()
    expect(button(wrapper, 'Publish validated release').attributes('disabled')).toBeDefined()
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await wrapper.get('textarea').setValue('A revised purpose.')
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
    expect(button(wrapper, 'Publish validated release').attributes('disabled')).toBeDefined()
    await button(wrapper, 'Validate publication').trigger('click')
    await flushPromises()
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await button(wrapper, 'Publish validated release').trigger('click')
    await flushPromises()
    expect(services.publish).toHaveBeenCalledWith(
      30,
      expect.objectContaining({
        version: '1.1.1',
        purpose: 'A revised purpose.',
        exposed_asset_ids: [5],
        expected_current_version: '1.1.0',
        expected_revision: 'reviewed-revision',
        confirmed: true,
      }),
    )
    expect(wrapper.emitted('published')).toHaveLength(1)
    expect(services.propose).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('prepares an unpublished major proposal instead of publishing or cloning approval', async () => {
    const wrapper = setup(true)
    await flushPromises()
    expect(wrapper.get('input').element.value).toBe('2.0.0')
    expect(wrapper.get('input').attributes('readonly')).toBeDefined()
    await button(wrapper, 'Validate publication').trigger('click')
    await flushPromises()
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await button(wrapper, 'Prepare major proposal').trigger('click')
    await flushPromises()
    expect(services.propose).toHaveBeenCalledWith(
      30,
      expect.objectContaining({
        version: '2.0.0',
        new_major: true,
        confirmed: true,
        expected_revision: 'reviewed-revision',
      }),
    )
    expect(services.publish).not.toHaveBeenCalled()
    expect(wrapper.emitted('proposed')).toEqual([[31]])
    wrapper.unmount()
  })

  it('requires a new preview after apply fails rather than retaining stale approval', async () => {
    services.publish.mockRejectedValue(new Error('Synthetic transaction conflict'))
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input').setValue('1.1.1')
    await button(wrapper, 'Validate publication').trigger('click')
    await flushPromises()
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await button(wrapper, 'Publish validated release').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Publication could not be completed')
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
    expect(button(wrapper, 'Publish validated release').attributes('disabled')).toBeDefined()
    expect(wrapper.emitted('published')).toBeUndefined()
    wrapper.unmount()
  })
})

it('retains the complete proposal and actionable validation errors after a failed publication', async () => {
  // Validation feedback identifies the output to fix without erasing the steward's proposal.
  let reject: (reason: unknown) => void = () => {}
  services.publish.mockReturnValue(
    new Promise((_resolve, failure) => {
      reject = failure
    }),
  )
  const wrapper = setup()
  await flushPromises()
  await wrapper.get('input').setValue('1.1.1')
  await wrapper.get('textarea').setValue('Retain this purpose')
  await button(wrapper, 'Validate publication').trigger('click')
  await flushPromises()
  await wrapper.get('input[type="checkbox"]').setValue(true)
  await button(wrapper, 'Publish validated release').trigger('click')
  await button(wrapper, 'Applying…').trigger('click')
  expect(services.publish).toHaveBeenCalledTimes(1)
  expect(wrapper.emitted('published')).toBeUndefined()
  reject(
    new ApiError('Invalid output', 422, {
      issues: [
        { path: '/outputPorts/0', message: 'Select an active table and its explicit columns.' },
      ],
    }),
  )
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('/outputPorts/0: Select an active table')
  expect(wrapper.get('input').element.value).toBe('1.1.1')
  expect(wrapper.get('textarea').element.value).toBe('Retain this purpose')
  expect(wrapper.emitted('published')).toBeUndefined()
  wrapper.unmount()
})
