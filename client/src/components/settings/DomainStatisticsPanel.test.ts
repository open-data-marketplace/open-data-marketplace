import { nextTick } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DomainStatisticsPanel from './DomainStatisticsPanel.vue'
import { getDomainStatistics } from '../../services/domainStatistics'
import type { DomainStatisticsOverview } from '../../services/generated/domain_statistics_overview'

vi.mock('../../services/domainStatistics', () => ({ getDomainStatistics: vi.fn() }))
const totals = {
  users: 2,
  data_products: 3,
  use_cases: 4,
  glossaries: 1,
  business_terms: 20,
  data_use_contracts: 5,
}
const snapshot: DomainStatisticsOverview = {
  checked_at: '2026-10-21T12:00:00Z',
  totals,
  domains: [
    { id: 1, name: 'Finance', parent_domain_id: null, ...totals },
    {
      id: 2,
      name: 'Empty domain',
      parent_domain_id: 1,
      users: 1,
      data_products: 0,
      use_cases: 0,
      glossaries: 0,
      business_terms: 0,
      data_use_contracts: 0,
    },
  ],
}
let wrapper: ReturnType<typeof mount> | undefined
afterEach(() => {
  // Closing settings releases the panel and its pending response ownership.
  wrapper?.unmount()
  vi.resetAllMocks()
})
describe('domain statistics settings', () => {
  it('shows the server totals, all six metrics and zero inventory without summing shared users', async () => {
    // Totals are server-owned because the same user can belong to several domains.
    vi.mocked(getDomainStatistics).mockResolvedValue(snapshot)
    wrapper = mount(DomainStatisticsPanel)
    await flushPromises()
    expect(wrapper.findAll('.statistics-totals strong').map((item) => item.text())).toEqual([
      '2',
      '3',
      '4',
      '1',
      '20',
      '5',
    ])
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.findAll('tbody tr')[1].text()).toContain('In Finance')
    expect(
      wrapper
        .findAll('tbody tr')[1]
        .findAll('td')
        .map((cell) => cell.text()),
    ).toEqual([
      'Users1',
      'Data Products0',
      'Use Cases0',
      'Glossaries0',
      'Business Terms0',
      'Data Use Contracts0',
    ])
  })
  it('offers retry after failure and explains when a retained snapshot may be stale', async () => {
    // A failed refresh cannot silently replace measured inventory with zero counts.
    vi.mocked(getDomainStatistics)
      .mockRejectedValueOnce(new Error('Inventory unavailable'))
      .mockResolvedValueOnce(snapshot)
      .mockRejectedValueOnce(new Error('Refresh unavailable'))
    wrapper = mount(DomainStatisticsPanel)
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('Inventory unavailable')
    await wrapper.findAll('button')[1].trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    await wrapper.find('button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('may be out of date')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
  })
  it('disables duplicate refreshes while an inventory request is pending', async () => {
    // Keep one request in flight so repeated clicks cannot race to replace the inventory.
    vi.mocked(getDomainStatistics).mockReturnValue(new Promise(() => {}))
    wrapper = mount(DomainStatisticsPanel)
    await nextTick()
    expect(wrapper.find('[role="status"]').text()).toContain('Loading')
    expect(wrapper.find('button').attributes('disabled')).toBeDefined()
    await wrapper.find('button').trigger('click')
    expect(getDomainStatistics).toHaveBeenCalledTimes(1)
  })
  it('explains an empty domain inventory', async () => {
    // An empty installation is distinct from unavailable statistics.
    vi.mocked(getDomainStatistics).mockResolvedValue({
      ...snapshot,
      domains: [],
      totals: {
        users: 0,
        data_products: 0,
        use_cases: 0,
        glossaries: 0,
        business_terms: 0,
        data_use_contracts: 0,
      },
    })
    wrapper = mount(DomainStatisticsPanel)
    await flushPromises()
    expect(wrapper.text()).toContain('No domains yet')
    expect(wrapper.find('table').exists()).toBe(false)
  })
})
