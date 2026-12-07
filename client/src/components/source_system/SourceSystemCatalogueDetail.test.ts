import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import SourceSystemCatalogueDetail from './SourceSystemCatalogueDetail.vue'
import { getSourceCatalogueSystem } from '../../services/sourceSystems'
import { getApplicationDomain } from '../../services/applicationDomains'

vi.mock('../../services/sourceSystems', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/sourceSystems')>()),
  getSourceCatalogueSystem: vi.fn(),
}))
vi.mock('../../services/applicationDomains', () => ({ getApplicationDomain: vi.fn() }))

describe('Source system catalogue detail', () => {
  it('presents source identity once and keeps navigable facts in a definition list', async () => {
    // Public source facts do not need the repeated identity used by the map selection inspector.
    vi.mocked(getSourceCatalogueSystem).mockResolvedValue({
      id: 2,
      name: 'Customer platform',
      source_type: 'other',
      is_active: true,
      application_domain_id: 1,
    })
    vi.mocked(getApplicationDomain).mockResolvedValue({
      id: 1,
      name: 'Customer applications',
      description: '',
      application_domain_owner_id: 1,
    })
    const wrapper = mount(SourceSystemCatalogueDetail, { props: { systemId: 2 } })
    await flushPromises()
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.findAll('.app-breadcrumb__label').map((item) => item.text())).toEqual([
      'Home',
      'Source systems',
      'Customer platform',
    ])
    expect(wrapper.find('.application-domain-details__header').exists()).toBe(false)
    const facts = wrapper.get('.source-system-facts dl')
    expect(facts.findAll('dt').map((entry) => entry.text())).toEqual([
      'Status',
      'Source type',
      'Application domain',
    ])
    expect(facts.text()).toContain('Active')
    await facts.get('a').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['application-domains/1']])
    wrapper.unmount()
  })
})
