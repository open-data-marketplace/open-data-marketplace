import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DataProductDataUseContracts from './DataProductDataUseContracts.vue'

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.unstubAllGlobals()
})
const contract = {
  id: 12,
  reference: 'DUC-0012',
  purpose: 'Analyse customer retention',
  status: 'proposed',
  use_case_activity: { id: 21, name: 'Validate information', description: 'Check input data' },
  use_case: { id: 42, name: 'Churn Prediction', description: '' },
  data_products: [
    {
      id: 7,
      name: 'Customer Master',
      description: 'Reliable customer profile and identity data.',
      domain: { id: 2, name: 'Customer' },
      asset_overview: [{ asset_type: 'table', label: 'Table', count: 18 }],
    },
  ],
  submitted_by: { id: 8, display_name: 'Laura de Vries' },
  submitted_at: '2026-10-12T08:00:00Z',
  start_date: '2026-11-01',
  end_date: null,
  approval_summary: { total: 1, pending: 1, approved: 0, rejected: 0 },
  pending_reviews: [],
}
function setup(options: { empty?: boolean; failed?: boolean; total?: number } = {}) {
  const fetch = vi.fn((input: RequestInfo | URL) => {
    const params = new URL(String(input), 'http://localhost').searchParams
    return Promise.resolve(
      options.failed
        ? Response.json({ detail: 'Contracts unavailable.' }, { status: 503 })
        : Response.json({
            items: options.empty ? [] : [contract],
            total: options.empty ? 0 : (options.total ?? 1),
            page: Number(params.get('page')),
            page_size: 5,
            total_pages: 2,
          }),
    )
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}
describe('Data Product contracts', () => {
  it('queries only the selected product and renders real contract fields with a valid Use Case link', async () => {
    const fetch = setup()
    const wrapper = mount(DataProductDataUseContracts, { props: { productId: 7 } })
    expect(wrapper.get('[role="status"]').text()).toContain('Loading')
    await flushPromises()
    const params = new URL(String(fetch.mock.calls[0]?.[0]), 'http://localhost').searchParams
    expect(Object.fromEntries(params)).toEqual({
      data_product_id: '7',
      search: '',
      page: '1',
      page_size: '5',
      sort_by: 'submitted_at',
      sort_direction: 'desc',
    })
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    for (const text of [
      'DUC-0012',
      contract.purpose,
      'Pending',
      'Laura de Vries',
      'All signed-in users can read these contracts',
    ])
      expect(wrapper.text()).toContain(text)
    expect(wrapper.get('a[href="#use-cases/42"]').text()).toBe('Churn Prediction')
    expect(wrapper.get('[aria-label="No end date"]').text()).toBe('—')
    expect(wrapper.get('a[href="#data-use-contracts/12"]').text()).toBe('DUC-0012')
  })

  it('paginates on the server and resets pagination on product changes', async () => {
    const fetch = setup({ total: 6 })
    const wrapper = mount(DataProductDataUseContracts, { props: { productId: 7 } })
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')
      ?.trigger('click')
    await flushPromises()
    expect(String(fetch.mock.calls[1]?.[0])).toContain('page=2')
    expect(String(fetch.mock.calls[1]?.[0])).toContain('data_product_id=7')
    await wrapper.setProps({ productId: 8 })
    await flushPromises()
    expect(String(fetch.mock.calls[2]?.[0])).toContain('page=1')
    expect(String(fetch.mock.calls[2]?.[0])).toContain('data_product_id=8')
  })

  it('distinguishes empty results from errors and supports retry', async () => {
    setup({ failed: true })
    const wrapper = mount(DataProductDataUseContracts, { props: { productId: 7 } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Contracts unavailable.')
    expect(wrapper.text()).not.toContain('No data use contracts yet')
    setup({ empty: true })
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No data use contracts yet')
    expect(wrapper.find('table').exists()).toBe(false)
  })

  it('ignores stale responses after the product changes', async () => {
    let resolve!: (response: Response) => void
    const fetch = vi
      .fn()
      .mockImplementationOnce(
        () =>
          new Promise<Response>((finish) => {
            resolve = finish
          }),
      )
      .mockResolvedValue(
        Response.json({ items: [], total: 0, page: 1, page_size: 5, total_pages: 0 }),
      )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataProductDataUseContracts, { props: { productId: 7 } })
    await wrapper.setProps({ productId: 8 })
    await flushPromises()
    resolve(Response.json({ items: [contract], total: 1, page: 1, page_size: 5, total_pages: 1 }))
    await flushPromises()
    expect(wrapper.text()).toContain('No data use contracts yet')
    expect(wrapper.text()).not.toContain('DUC-0012')
  })
})
