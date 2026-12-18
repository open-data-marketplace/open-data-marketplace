import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DataProductAssetsManager from './DataProductAssetsManager.vue'
import AddDataAssetsDialog from './AddDataAssetsDialog.vue'
import TechnicalAssetTypeIcon from '../shared/TechnicalAssetTypeIcon.vue'
import { confirmAction } from '../../composables/useActionConfirmation'
import type { AvailableDataProductAsset } from '../../services/dataProductAssets'

vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
enableAutoUnmount(afterEach)
const asset: AvailableDataProductAsset = {
  id: 5,
  name: 'Customer table',
  display_name: null,
  asset_type_id: 4,
  asset_type_name: 'Table',
  source_system_id: 3,
  source_system_name: 'Customer DB',
  assigned_data_product_id: null,
  membership_allowed: true,
  status: 'active',
  origin: 'discovered',
  description: null,
  external_id: null,
  external_qualified_name: 'unity_catalog://dmodap/finance/core/customer',
  external_url: null,
  metadata_json: null,
  created_at: '2026-11-02T12:00:00',
  updated_at: '2026-11-02T12:00:00',
  first_discovered_at: null,
  last_seen_at: null,
  metadata_updated_at: null,
}
const association = { id: 12, asset, asset_type_name: 'Table', source_system_name: 'Customer DB' }
function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}
function setup({
  published = false,
  linked = false,
  allowed = true,
  selection = undefined as number[] | undefined,
  newMajor = false,
  canPublish = true,
  creating = false,
  creation = false,
  domainId = 10,
} = {}) {
  let hasLink = linked
  const fetcher = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    if (url.pathname === '/api/asset-types')
      return Promise.resolve(
        response({
          items: [
            { id: 1, code: 'database', name: 'Database' },
            { id: 2, code: 'schema', name: 'Schema' },
            { id: 4, code: 'table', name: 'Table' },
            { id: 9, code: 'column', name: 'Column' },
          ],
        }),
      )
    if (url.pathname.endsWith('/available-assets'))
      return Promise.resolve(
        response({
          items: [
            { ...asset, membership_allowed: allowed, assigned_data_product_id: allowed ? 29 : 99 },
            { ...asset, id: 9, asset_type_id: 9, name: 'Hidden column', asset_type_name: 'Column' },
          ],
          total: 2,
          sources: [{ id: 3, name: 'DMO Dap', source_type: 'unity_catalog' }],
        }),
      )
    if (init?.method === 'POST') {
      hasLink = true
      return Promise.resolve(response(association))
    }
    if (init?.method === 'DELETE') {
      hasLink = false
      return Promise.resolve(new Response(null, { status: 204 }))
    }
    return Promise.resolve(
      response({
        items: hasLink ? [association] : [],
        total: hasLink ? 1 : 0,
        removal_allowed: !published,
        publication_required: published,
        removal_blocked_reason: published
          ? 'Published assets cannot be removed because Data Use Contracts may depend on them.'
          : null,
      }),
    )
  })
  vi.stubGlobal('fetch', fetcher)
  const wrapper = mount(DataProductAssetsManager, {
    props: {
      productId: creating ? undefined : 30,
      canPublish,
      selection,
      newMajor,
      creation,
      domainId,
    },
    slots: creation
      ? { information: 'Selected assets are linked only when you create the data product.' }
      : {},
    global: {
      stubs: {
        Teleport: true,
        MarketplaceDialog: { template: '<div><slot/><slot name="footer"/></div>' },
      },
    },
  })
  return { wrapper, fetcher }
}
type Wrapper = ReturnType<typeof setup>['wrapper']
function button(wrapper: Wrapper, label: string) {
  const match = wrapper.findAll('button').find((item) => item.text().trim() === label)
  if (!match) throw new Error(`Missing ${label}`)
  return match
}
async function open(wrapper: Wrapper) {
  await flushPromises()
  await button(wrapper, 'Add data assets').trigger('click')
  await flushPromises()
}
async function selectAndReview(wrapper: Wrapper) {
  await wrapper.get('.asset-choices input[type=checkbox]').setValue(true)
  await button(wrapper, 'Next').trigger('click')
}
async function finish(wrapper: Wrapper) {
  await selectAndReview(wrapper)
  await button(wrapper, 'Next').trigger('click')
  await wrapper.get('textarea').setValue('Needed for portfolio reporting.')
  await button(wrapper, 'Add assets').trigger('click')
  await flushPromises()
}
function mutations(fetcher: ReturnType<typeof setup>['fetcher']) {
  return fetcher.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET')
}
beforeEach(() => vi.mocked(confirmAction).mockResolvedValue(true))
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Data Product asset workflow', () => {
  it('shows only the domain prerequisite until independent creation can stage assets', async () => {
    // Authors see why adding assets is disabled and can stage them after choosing a domain.
    const { wrapper } = setup({ creating: true, creation: true, selection: [], domainId: 0 })
    await flushPromises()
    expect(wrapper.get('.asset-manager__prerequisite').text()).toContain('Select a data domain')
    expect(wrapper.get('button').attributes()).toHaveProperty('disabled')
    expect(wrapper.find('.asset-manager__linked').exists()).toBe(false)
    await wrapper.setProps({ domainId: 10 })
    await flushPromises()
    expect(wrapper.get('button').attributes()).not.toHaveProperty('disabled')
    expect(wrapper.get('.asset-manager__linked').text()).toContain('No data assets linked yet.')
  })

  it('contains creation assets and linking guidance without changing pending removal or icon mapping', async () => {
    const assets = ['Database', 'Schema', 'Table'].map((type, index) => ({
      ...asset,
      id: index + 1,
      asset_type_name: type,
      name: `${type} asset`,
    }))
    const { wrapper, fetcher } = setup({ creating: true, creation: true, selection: [] })
    await open(wrapper)
    const dialog = wrapper.getComponent(AddDataAssetsDialog)
    dialog.vm.$emit('add', assets, 'Reporting assets')
    await wrapper.setProps({ selection: [1, 2, 3] })
    dialog.vm.$emit('close')
    await flushPromises()
    expect(wrapper.classes()).toContain('asset-manager--creation')
    expect(wrapper.get('h2').text()).toBe('3. Data assets')
    expect(wrapper.get('.asset-manager__pending').text()).toBe('3 pending')
    expect(
      wrapper.findAllComponents(TechnicalAssetTypeIcon).map((icon) => icon.props('type')),
    ).toEqual(['Database', 'Schema', 'Table'])
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper.get('.asset-manager__linked .asset-manager__information').text()).toContain(
      'Selected assets are linked only when you create the data product.',
    )
    expect(wrapper.get('.asset-manager__information svg').attributes('aria-hidden')).toBe('true')
    await wrapper.get('[aria-label="Remove Schema asset from pending selection"]').trigger('click')
    expect(wrapper.emitted('update:selection')).toEqual([[[1, 2, 3]], [[1, 3]]])
    await wrapper.setProps({ selection: [1, 3] })
    expect(wrapper.get('.asset-manager__pending').text()).toBe('2 pending')
    expect(mutations(fetcher)).toHaveLength(0)
  })

  it('selects assets for an unsaved independent product without membership reads or writes', async () => {
    const { wrapper, fetcher } = setup({ creating: true, selection: [] })
    await open(wrapper)
    expect(fetcher.mock.calls.some(([url]) => String(url).includes('/undefined/'))).toBe(false)
    expect(fetcher.mock.calls.some(([url]) => String(url).includes('/assets?'))).toBe(false)
    expect(
      fetcher.mock.calls.some(([url]) =>
        String(url).includes('/api/data-products/available-assets?offset=0&limit=10&domain_id=10'),
      ),
    ).toBe(true)
    await finish(wrapper)
    expect(wrapper.emitted('update:selection')).toEqual([[[5]]])
    expect(mutations(fetcher)).toHaveLength(0)
    expect(wrapper.text()).not.toContain('Read-only')
  })
  it('requires a domain before independent asset discovery', async () => {
    // Authors cannot browse until the Product has a governing domain.
    const { wrapper, fetcher } = setup({ creating: true, selection: [] })
    await wrapper.setProps({ domainId: undefined })
    await flushPromises()
    expect(button(wrapper, 'Add data assets').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('Select a data domain before adding data assets.')
    expect(fetcher.mock.calls.some(([url]) => String(url).includes('available-assets'))).toBe(false)
  })
  it('requires saving an edited domain before opening asset discovery', async () => {
    // Immediate draft link writes must use the saved Product domain.
    const { wrapper } = setup()
    await flushPromises()
    await wrapper.setProps({ domainChangePending: true })
    expect(button(wrapper, 'Add data assets').attributes('disabled')).toBeDefined()
  })
  it('starts compact, with no background discovery or zero-count loading flash', async () => {
    const { wrapper, fetcher } = setup()
    expect(wrapper.text()).toContain('Loading data assets')
    expect(wrapper.find('h3').exists()).toBe(false)
    await flushPromises()
    expect(wrapper.text()).toContain('No data assets linked yet')
    expect(wrapper.find('input[type=search]').exists()).toBe(false)
    expect(fetcher.mock.calls.some(([url]) => String(url).includes('available-assets'))).toBe(false)
  })
  it('offers only tables and filters discovery on the API', async () => {
    const { wrapper, fetcher } = setup()
    await open(wrapper)
    expect(
      wrapper.findAll('[aria-label="Filter by asset type"] option').map((item) => item.text()),
    ).toEqual(['All asset types', 'Table'])
    expect(wrapper.text()).not.toContain('Hidden column')
    expect(wrapper.text()).toContain('finance › core › customer')
    expect(wrapper.get('[aria-label="Filter by source system"]').text()).toContain(
      'DMO Dap · Unity Catalog',
    )
    await wrapper.get('input[type=search]').setValue('customer')
    await wrapper.get('[aria-label="Filter by asset type"]').setValue('4')
    await wrapper.get('[aria-label="Filter by source system"]').setValue('3')
    await wrapper.get('.asset-available-filter input').setValue(true)
    await new Promise((resolve) => setTimeout(resolve, 280))
    await flushPromises()
    expect(fetcher.mock.lastCall?.[0]).toBe(
      '/api/data-products/30/available-assets?offset=0&limit=10&search=customer&asset_type_id=4&source_system_id=3&available_only=true',
    )
  })
  it.each([true, false])(
    'shows disabled other-family assets when creating=%s',
    async (creating) => {
      const { wrapper, fetcher } = setup({
        allowed: false,
        creating,
        selection: creating ? [] : undefined,
      })
      await open(wrapper)
      expect(wrapper.get('.asset-choices input').attributes('disabled')).toBeDefined()
      expect(wrapper.get('.asset-choices label').classes()).toContain('is-unavailable')
      expect(wrapper.text()).toContain('Assigned elsewhere')
      await wrapper.get('.asset-choices input').trigger('change')
      expect(wrapper.text()).toContain('0 assets selected')
      expect(button(wrapper, 'Next').attributes('disabled')).toBeDefined()
      expect(mutations(fetcher)).toHaveLength(0)
    },
  )
  it('retains selection through Back/Next, supports review removal, and cancels without mutation', async () => {
    const { wrapper, fetcher } = setup()
    await open(wrapper)
    await selectAndReview(wrapper)
    expect(wrapper.text()).toContain('2. Review selection')
    const review = wrapper.get('.asset-review-row')
    expect(review.text()).toContain('finance › core › customer')
    expect(review.get('.asset-result-source').text()).toContain('Unity Catalog')
    await button(wrapper, 'Back').trigger('click')
    expect(wrapper.get<HTMLInputElement>('.asset-choices input').element.checked).toBe(true)
    await button(wrapper, 'Next').trigger('click')
    await wrapper.get('[aria-label="Remove Customer table from selection"]').trigger('click')
    expect(button(wrapper, 'Next').attributes('disabled')).toBeDefined()
    await button(wrapper, 'Back').trigger('click')
    await button(wrapper, 'Cancel').trigger('click')
    expect(wrapper.findComponent(AddDataAssetsDialog).exists()).toBe(false)
    expect(mutations(fetcher)).toHaveLength(0)
  })
  it('requires motivation and mutates draft membership only on completion', async () => {
    const { wrapper, fetcher } = setup()
    await open(wrapper)
    await selectAndReview(wrapper)
    await button(wrapper, 'Next').trigger('click')
    expect(button(wrapper, 'Add assets').attributes('disabled')).toBeDefined()
    await wrapper.get('textarea').setValue('Reporting extension')
    expect(wrapper.text()).toContain('19 / 500')
    expect(mutations(fetcher)).toHaveLength(0)
    await button(wrapper, 'Back').trigger('click')
    await button(wrapper, 'Next').trigger('click')
    expect(wrapper.get<HTMLTextAreaElement>('textarea').element.value).toBe('Reporting extension')
    await button(wrapper, 'Add assets').trigger('click')
    await flushPromises()
    expect(mutations(fetcher)).toHaveLength(1)
    expect(mutations(fetcher)[0]?.[1]?.body).toBe(JSON.stringify({ asset_id: 5 }))
    expect(wrapper.text()).toContain('Assets added')
    expect(wrapper.emitted('linkedTotal')).toEqual([[0], [1]])
    expect(wrapper.emitted('stage')).toEqual([[[], 'Reporting extension']])
  })
  it('stages published additions, displays Pending and hands off without mutating pinned membership', async () => {
    const { wrapper, fetcher } = setup({ published: true })
    await open(wrapper)
    await finish(wrapper)
    expect(mutations(fetcher)).toHaveLength(0)
    expect(wrapper.emitted('stage')?.[0]?.[1]).toBe('Needed for portfolio reporting.')
    await wrapper.setProps({
      pendingAssets: [asset],
      motivation: 'Needed for portfolio reporting.',
    })
    expect(wrapper.get('.asset-status--pending').text()).toBe('Pending')
    await button(wrapper, 'Go to publish').trigger('click')
    expect(wrapper.emitted('publish')).toHaveLength(1)
    expect(wrapper.findComponent(AddDataAssetsDialog).exists()).toBe(false)
    await wrapper
      .get('[aria-label="Remove Customer table from pending selection"]')
      .trigger('click')
    expect(wrapper.emitted('stage')?.slice(-1)[0]?.[0]).toEqual([])
  })
  it('reuses selection steps inside publication without issuing direct mutations', async () => {
    const { wrapper, fetcher } = setup({ selection: [] })
    await open(wrapper)
    await finish(wrapper)
    expect(wrapper.emitted('update:selection')).toEqual([[[5]]])
    await wrapper.setProps({ selection: [5] })
    expect(wrapper.text()).toContain('Pending')
    await button(wrapper, 'Continue').trigger('click')
    expect(wrapper.findComponent(AddDataAssetsDialog).exists()).toBe(false)
    expect(mutations(fetcher)).toHaveLength(0)
  })
  it('restarts discovery cleanly after confirmation', async () => {
    const { wrapper } = setup({ published: true })
    await open(wrapper)
    await finish(wrapper)
    await button(wrapper, 'Add more assets').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Select assets from this data domain.')
    expect(wrapper.text()).toContain('0 assets selected')
    expect(button(wrapper, 'Next').attributes('disabled')).toBeDefined()
  })
  it.each([undefined, [5]])(
    'presents pinned memberships as read-only in selection mode %s',
    async (selection) => {
      const { wrapper, fetcher } = setup({ published: true, linked: true, selection })
      await flushPromises()
      expect(wrapper.text()).toContain('Pinned')
      expect(wrapper.text()).toContain('Data Use Contracts')
      expect(wrapper.findAll('button').some((item) => item.text() === 'Remove')).toBe(false)
      expect(mutations(fetcher)).toHaveLength(0)
    },
  )
  it('keeps new-major subset selection separate from predecessor membership', async () => {
    const { wrapper, fetcher } = setup({
      published: true,
      linked: true,
      selection: [5],
      newMajor: true,
    })
    await flushPromises()
    await button(wrapper, 'Exclude').trigger('click')
    expect(wrapper.emitted('update:selection')).toEqual([[[]]])
    expect(mutations(fetcher)).toHaveLength(0)
  })
  it('disables published additions when publication is not allowed', async () => {
    const { wrapper } = setup({ published: true, canPublish: false })
    await flushPromises()
    expect(button(wrapper, 'Add data assets').attributes('disabled')).toBeDefined()
    expect(button(wrapper, 'Publish new release').attributes('disabled')).toBeDefined()
  })
  it('requires confirmation for draft removal and surfaces authoritative conflicts', async () => {
    const { wrapper, fetcher } = setup({ linked: true })
    await flushPromises()
    vi.mocked(confirmAction).mockResolvedValueOnce(false)
    await button(wrapper, 'Remove').trigger('click')
    expect(mutations(fetcher)).toHaveLength(0)
    const original = fetcher.getMockImplementation()!
    fetcher.mockImplementation((input, init) =>
      init?.method === 'DELETE'
        ? Promise.resolve(response({ detail: 'Published membership is protected.' }, 409))
        : original(input, init),
    )
    await button(wrapper, 'Remove').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Published membership is protected.')
  })
  it('retains partial draft additions and retries only unfinished links', async () => {
    const { wrapper, fetcher } = setup()
    const original = fetcher.getMockImplementation()!
    let fail = true
    fetcher.mockImplementation((input, init) => {
      if (init?.method === 'POST' && init.body === JSON.stringify({ asset_id: 6 }) && fail) {
        fail = false
        return Promise.resolve(response({ detail: 'Asset became unavailable.' }, 409))
      }
      return original(input, init)
    })
    await open(wrapper)
    const dialog = wrapper.getComponent(AddDataAssetsDialog)
    const selected = [asset, { ...asset, id: 6, name: 'Another table' }]
    dialog.vm.$emit('add', selected, 'Reporting extension')
    await flushPromises()
    expect(dialog.props('completed')).toBe(false)
    expect(wrapper.text()).toContain('Asset became unavailable.')
    expect(wrapper.text()).toContain('Successful additions are retained')
    expect(wrapper.get('.asset-manager__linked').text()).toContain('Customer table')
    dialog.vm.$emit('add', selected, 'Reporting extension')
    await flushPromises()
    expect(dialog.props('completed')).toBe(true)
    expect(
      mutations(fetcher).filter(([, init]) => init?.body === JSON.stringify({ asset_id: 5 })),
    ).toHaveLength(1)
    expect(
      mutations(fetcher).filter(([, init]) => init?.body === JSON.stringify({ asset_id: 6 })),
    ).toHaveLength(2)
  })
  it('browses complete OKF bundle paths without presenting validation as passed', async () => {
    const { wrapper, fetcher } = setup({ creating: true, creation: true, selection: [] })
    await wrapper.setProps({ dataFormat: 'unstructured' })
    const original = fetcher.getMockImplementation()!
    fetcher.mockImplementation((input, init) => {
      const url = new URL(String(input), 'http://localhost')
      if (!url.pathname.endsWith('/available-assets')) return original(input, init)
      expect(url.searchParams.get('data_format')).toBe('unstructured')
      return Promise.resolve(
        response({
          items: [
            {
              ...asset,
              name: 'claims',
              asset_type_name: 'Directory',
              bundle_location: ['insurance', 'gold', 'knowledge', 'claims'],
              membership_allowed: true,
            },
          ],
          total: 1,
          sources: [],
        }),
      )
    })
    await open(wrapper)
    expect(wrapper.text()).toContain('insurance › gold › knowledge › claims')
    expect(wrapper.find('[aria-label="Filter by asset type"]').exists()).toBe(false)
    await selectAndReview(wrapper)
    expect(wrapper.text()).toContain('Validation evidence has not been assessed.')
    expect(wrapper.text()).toContain('OKF bundle')
  })

  it('surfaces discovery errors with retry rather than an empty success state', async () => {
    const { wrapper, fetcher } = setup()
    const original = fetcher.getMockImplementation()!
    fetcher.mockImplementation((input, init) =>
      String(input).includes('available-assets')
        ? Promise.resolve(response({ detail: 'Unavailable' }, 503))
        : original(input, init),
    )
    await open(wrapper)
    expect(wrapper.text()).toContain('Data assets could not be searched')
    fetcher.mockImplementation(original)
    await button(wrapper, 'Retry').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Customer table')
    expect(mutations(fetcher)).toHaveLength(0)
  })
})
