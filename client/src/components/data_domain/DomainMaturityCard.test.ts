import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DomainMaturityCard from './DomainMaturityCard.vue'
import { setAnonymousVisitor } from '../../services/accessState'
import { getDomainMaturity, getDomainMaturityRecords } from '../../services/domainMaturity'

vi.mock('../../services/domainMaturity', () => ({
  getDomainMaturity: vi.fn(),
  getDomainMaturityRecords: vi.fn(),
}))
const items = [
  { key: 'product_reuse' as const, numerator: 1, denominator: 3, percentage: '33.3' },
  { key: 'cde_coverage' as const, numerator: 0, denominator: 0, percentage: null },
  { key: 'missing_business_value' as const, numerator: 0, denominator: 8, percentage: '0.0' },
]
const wrappers: ReturnType<typeof mount>[] = []
function open() {
  // Keep native dialog mechanics in the shared shell's existing browser coverage.
  const wrapper = mount(DomainMaturityCard, {
    props: { domainId: 17, domainName: 'Banking' },
    global: { stubs: { MarketplaceDialog: { template: '<section><slot /></section>' } } },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  setAnonymousVisitor(false)
  vi.mocked(getDomainMaturity).mockReset().mockResolvedValue({ items })
  vi.mocked(getDomainMaturityRecords)
    .mockReset()
    .mockResolvedValue({
      items: [{ id: 1, name: 'Shared banking product', href: '#products/1' }],
      total: 12,
      offset: 0,
      limit: 10,
    })
})
afterEach(() => wrappers.splice(0).forEach((wrapper) => wrapper.unmount()))
describe('DomainMaturityCard', () => {
  it('renders API percentages, zero denominators and the inverse attention policy', async () => {
    const wrapper = open()
    expect(wrapper.text()).toContain('Loading maturity')
    await flushPromises()
    expect(getDomainMaturity).toHaveBeenCalledWith(17)
    const metrics = wrapper.findAll('.domain-maturity-metric')
    expect(metrics[0].text()).toContain('33.3%')
    expect(metrics[0].classes()).not.toContain('domain-maturity-metric--without-value')
    expect(metrics[1].text()).toContain('Not applicable — no eligible entities')
    expect(metrics[1].classes()).toContain('domain-maturity-metric--without-value')
    expect(metrics[1].get('small').text()).toBe(
      '0 of 0 approved CDEs with a direct mapped Asset having an active check',
    )
    expect(metrics[1].find('[role="progressbar"]').exists()).toBe(false)
    expect(metrics[2].classes()).toContain('domain-maturity-metric--good')
    expect(wrapper.get('a[href="#data-management-maturity?domains=17"]').text()).toContain(
      'View full',
    )
  })
  it('opens each exact numerator and translates record pages to offsets', async () => {
    const wrapper = open()
    await flushPromises()
    for (const [index, item] of items.entries()) {
      await wrapper.findAll('.domain-maturity-metric')[index].trigger('click')
      await flushPromises()
      expect(getDomainMaturityRecords).toHaveBeenLastCalledWith(17, item.key, 0)
    }
    await wrapper.findAll('button.metadata-page-number')[1].trigger('click')
    await flushPromises()
    expect(getDomainMaturityRecords).toHaveBeenLastCalledWith(17, 'missing_business_value', 10)
  })
  it('offers retries on a failed summary and a failed drilldown', async () => {
    vi.mocked(getDomainMaturity).mockRejectedValueOnce(new Error('Offline'))
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    await wrapper.get('button').trigger('click')
    await flushPromises()
    vi.mocked(getDomainMaturityRecords).mockRejectedValueOnce(new Error('Offline'))
    await wrapper.get('.domain-maturity-metric').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Indicator records')
  })
  it('does not fetch signed-in evidence for anonymous visitors', async () => {
    setAnonymousVisitor(true)
    const wrapper = open()
    await flushPromises()
    expect(getDomainMaturity).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Sign in to view')
  })
})
