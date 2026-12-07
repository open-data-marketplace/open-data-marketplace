import { mount } from '@vue/test-utils'
import { describe, it, expect } from 'vitest'
import SectionDirectory from './SectionDirectory.vue'
import { primaryNavigation, dropdownNavigation } from './marketplaceNavigation'

const user = {
  id: 41,
  username: 'reader',
  firstname: 'Test',
  lastname: 'Reader',
  email: 'reader@example.test',
  role: 'guest' as const,
  is_disabled: false,
  roles_and_responsibilities: [],
}
const administrator = { ...user, role: 'admin' as const }
describe('section directory permissions and navigation contract', () => {
  it('grants explicit central stewardship only the analytical destination, not administration', () => {
    const wrapper = mount(SectionDirectory, {
      props: {
        user: { ...user, role: 'central_data_steward' },
        publicMode: true,
        agentAvailable: false,
        canManageSourceSystems: false,
      },
    })
    expect(wrapper.find('a[href="#data-management-maturity"]').exists()).toBe(true)
    expect(wrapper.find('a[href="#users"]').exists()).toBe(false)
    expect(wrapper.find('a[href="#admin/domains"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('keeps the approved primary and grouped destinations in one registry', () => {
    // A directory must not become a second, competing set of catalogue destinations.
    expect(primaryNavigation.map((item) => item.label)).toEqual([
      'Home',
      'Data products',
      'Use cases',
      'Data assets',
      'Glossaries',
    ])
    expect(dropdownNavigation.map((group) => group.label)).toEqual([
      'Governance',
      'Architecture',
      'Integration',
    ])
    expect(
      dropdownNavigation[0].items.find((item) => item.section === 'business-rules')?.dropdownOnly,
    ).toBe(true)
    expect(dropdownNavigation.flatMap((group) => group.items.map((item) => item.label))).toEqual([
      'Business rules',
      'Data issues',
      'Data quality',
      'Business layer',
      'Business terms',
      'Critical data elements',
      'Classifications',
      'Tags',
      'Data domains',
      'Application domains',
      'Source Systems',
      'Logical data models',
      'Developer portal',
    ])
  })
  it('does not offer protected management to anonymous visitors', () => {
    // Public discovery never grants a personal workspace or global tag administration.
    const wrapper = mount(SectionDirectory, {
      props: { agentAvailable: false, canManageSourceSystems: false },
    })
    expect(wrapper.find('a[href="#users"]').exists()).toBe(false)
    expect(wrapper.find('a[href="#requests"]').exists()).toBe(false)
    expect(wrapper.get('a[href="#tags"]').text()).toContain('Tags')
    expect(wrapper.find('button').exists()).toBe(false)
    wrapper.unmount()
  })
  it('retains source-owner tools without unrelated administrator links', () => {
    // An application owner may manage sources without administering users or settings.
    const wrapper = mount(SectionDirectory, {
      props: { user, agentAvailable: true, canManageSourceSystems: true },
    })
    expect(wrapper.find('a[href="#admin/technical-metadata/source-systems"]').exists()).toBe(true)
    expect(wrapper.find('a[href="#ask-the-agent"]').exists()).toBe(true)
    expect(wrapper.find('a[href="#users"]').exists()).toBe(false)
    expect(wrapper.get('a[href="#products?mine=true"]').text()).toContain('My data products')
    expect(wrapper.get('a[href="#tags"]').text()).toContain('Tags')
    expect(wrapper.find('button').exists()).toBe(false)
    wrapper.unmount()
  })
  it('exposes Data Management Maturity to administrators in both catalogue modes', () => {
    const privateDirectory = mount(SectionDirectory, {
      props: {
        user: administrator,
        publicMode: false,
        agentAvailable: false,
        canManageSourceSystems: true,
      },
    })
    expect(privateDirectory.get('a[href="#data-management-maturity"]').text()).toContain(
      'Data management maturity',
    )
    privateDirectory.unmount()

    const publicDirectory = mount(SectionDirectory, {
      props: {
        user: administrator,
        publicMode: true,
        agentAvailable: false,
        canManageSourceSystems: true,
      },
    })
    expect(publicDirectory.find('a[href="#data-management-maturity"]').exists()).toBe(true)
    publicDirectory.unmount()
  })
})
