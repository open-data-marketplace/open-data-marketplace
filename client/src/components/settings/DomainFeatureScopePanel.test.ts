import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setApplicationExperiences } from '../../services/experienceState'
import DomainFeatureScopePanel from './DomainFeatureScopePanel.vue'
import { getDomainFeatureScopes, saveDomainFeatureScopes } from '../../services/domainFeatureScopes'
import type { ExperienceScopesRead } from '../../services/generated/experience_scopes_read'
import type { DomainFeatureScopeRead } from '../../services/generated/domain_feature_scope_read'

vi.mock('../../services/domainFeatureScopes', () => ({
  getDomainFeatureScopes: vi.fn(),
  saveDomainFeatureScopes: vi.fn(),
}))
// Server fixtures include all effective values even when no configuration row exists.
const snapshot: DomainFeatureScopeRead[] = [
  {
    domain_id: 1,
    name: 'Finance',
    parent_domain_id: null,
    customized: false,
    version: 'a'.repeat(64),
    settings: {
      catalogue_foundation_enabled: true,
      quality_remediation_enabled: true,
      business_logical_modelling_enabled: true,
      delivery_consumption_enabled: true,
      glossary_business_terms_enabled: true,
    },
  },
  {
    domain_id: 2,
    name: 'Risk analytics',
    parent_domain_id: 1,
    customized: true,
    version: 'b'.repeat(64),
    settings: {
      catalogue_foundation_enabled: true,
      quality_remediation_enabled: false,
      business_logical_modelling_enabled: true,
      delivery_consumption_enabled: true,
      glossary_business_terms_enabled: false,
    },
  },
]
const matrix = (domains = snapshot): ExperienceScopesRead => ({
  application: { settings: { ...snapshot[0].settings }, version: 'c'.repeat(64) },
  domains,
})
let wrapper: ReturnType<typeof mount> | undefined
function button(label: string) {
  // Find visible actions by their user-facing labels rather than incidental DOM order.
  return wrapper!.findAll('button').find((item) => item.text() === label)!
}
afterEach(() => {
  // Release the unsaved-edit guard between isolated settings sessions.
  wrapper?.unmount()
  vi.resetAllMocks()
  setApplicationExperiences(undefined)
})
describe('domain feature scope settings', () => {
  it('shows defaults, customized settings, parent context and configuration-only messaging', async () => {
    // The compact workspace explains defaults without changing catalogue records.
    vi.mocked(getDomainFeatureScopes).mockResolvedValue(matrix())
    wrapper = mount(DomainFeatureScopePanel)
    await flushPromises()
    expect(
      wrapper
        .findAll('thead th')
        .map((header) => header.text())
        .slice(1, 6),
    ).toEqual([
      'Catalog foundation',
      'Glossary and business terms',
      'Delivery and consumption',
      'Business and logical modelling',
      'Data quality & remediation',
    ])
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(15)
    expect(wrapper.text()).toContain('In Finance')
    expect(wrapper.get('#feature-scope-title').text()).toBe('Domain feature scope')
    expect(wrapper.text()).toContain(
      'Application-wide switches take precedence over domain settings.',
    )
    expect(wrapper.get('.feature-scope__counts').text()).toBe('2 domains · 1 customized')
    expect(wrapper.findAll('input[role="switch"]')).toHaveLength(15)
    expect(wrapper.findAll('.feature-scope__badge--customized')).toHaveLength(1)
    expect(wrapper.get('.feature-scope__legend').text()).toContain('Enabled')
    expect(button('Save changes').attributes('disabled')).toBeDefined()
  })
  it('locks domain switches while a global experience is off and keeps their saved values', async () => {
    // The global draft overrides presentation without changing any domain settings.
    vi.mocked(getDomainFeatureScopes).mockResolvedValue(matrix())
    const updated = matrix()
    updated.application.settings.quality_remediation_enabled = false
    vi.mocked(saveDomainFeatureScopes).mockResolvedValue(updated)
    wrapper = mount(DomainFeatureScopePanel)
    await flushPromises()
    const quality = 'Data quality & remediation'
    await wrapper.get(`[aria-label="${quality} application-wide"]`).setValue(false)
    expect(wrapper.findAll('.feature-scope__locked')).toHaveLength(2)
    await button('Save changes').trigger('click')
    await flushPromises()
    expect(saveDomainFeatureScopes).toHaveBeenCalledWith({
      application: updated.application,
      changes: [],
    })
    await wrapper.get(`[aria-label="${quality} application-wide"]`).setValue(true)
    expect(
      (wrapper.get(`[aria-label="${quality} for Finance"]`).element as HTMLInputElement).checked,
    ).toBe(true)
    expect(
      (wrapper.get(`[aria-label="${quality} for Risk analytics"]`).element as HTMLInputElement)
        .checked,
    ).toBe(false)
  })
  it('submits only edited domains with their original conflict tokens', async () => {
    // A matrix edit must not overwrite another domain that the administrator did not change.
    vi.mocked(getDomainFeatureScopes).mockResolvedValue(matrix())
    vi.mocked(saveDomainFeatureScopes).mockResolvedValue(matrix())
    wrapper = mount(DomainFeatureScopePanel)
    await flushPromises()
    await wrapper.get('input[aria-label="Data quality & remediation for Finance"]').setValue(false)
    await button('Save changes').trigger('click')
    await flushPromises()
    expect(saveDomainFeatureScopes).toHaveBeenCalledWith({
      changes: [
        {
          domain_id: 1,
          version: 'a'.repeat(64),
          settings: { ...snapshot[0].settings, quality_remediation_enabled: false },
        },
      ],
    })
    expect(wrapper.get('[role="status"]').text()).toContain('Experience settings saved.')
  })
  it('stages resets and cancels without calling the API', async () => {
    // Reset remains reviewable and reversible until the final save.
    vi.mocked(getDomainFeatureScopes).mockResolvedValue(matrix())
    wrapper = mount(DomainFeatureScopePanel)
    await flushPromises()
    await wrapper.get('button[aria-label="Restore defaults for Risk analytics"]').trigger('click')
    expect(
      wrapper
        .findAll('input[type="checkbox"]')
        .every((input) => (input.element as HTMLInputElement).checked),
    ).toBe(true)
    await button('Cancel').trigger('click')
    expect(
      (
        wrapper.get('input[aria-label="Data quality & remediation for Risk analytics"]')
          .element as HTMLInputElement
      ).checked,
    ).toBe(false)
    expect(saveDomainFeatureScopes).not.toHaveBeenCalled()
  })
  it('retains unsaved edits on conflict and offers explicit reload', async () => {
    // Recovery cannot erase the administrator's draft after a rejected save.
    vi.mocked(getDomainFeatureScopes).mockResolvedValue(matrix())
    vi.mocked(saveDomainFeatureScopes).mockRejectedValue(
      new Error('Feature scope changed in another session.'),
    )
    wrapper = mount(DomainFeatureScopePanel)
    await flushPromises()
    await wrapper.get('input[aria-label="Data quality & remediation for Finance"]').setValue(false)
    await button('Save changes').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('another session')
    expect(
      (
        wrapper.get('input[aria-label="Data quality & remediation for Finance"]')
          .element as HTMLInputElement
      ).checked,
    ).toBe(false)
    expect(button('Reload settings').exists()).toBe(true)
  })
  it('supports search and distinct empty and failed loading states', async () => {
    // A failed request is recoverable and is never presented as an empty domain inventory.
    vi.mocked(getDomainFeatureScopes)
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce(matrix())
    wrapper = mount(DomainFeatureScopePanel)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Unavailable')
    await button('Retry').trigger('click')
    await flushPromises()
    await wrapper.get('input[type="search"]').setValue('Risk')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    await wrapper.get('input[type="search"]').setValue('missing')
    expect(wrapper.text()).toContain('No matching domains')
  })
  it('explains an installation with no domains', async () => {
    // Defaults need no seed records, so an empty installation has a purposeful next step.
    vi.mocked(getDomainFeatureScopes).mockResolvedValue(matrix([]))
    wrapper = mount(DomainFeatureScopePanel)
    await flushPromises()
    expect(wrapper.text()).toContain('No domains yet')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
  })
  it('keeps toggles and navigation disabled until an in-flight save completes', async () => {
    // A visual switch remains a single native control and cannot stage a second mutation during persistence.
    vi.mocked(getDomainFeatureScopes).mockResolvedValue(matrix())
    let resolveSave!: (value: ExperienceScopesRead) => void
    vi.mocked(saveDomainFeatureScopes).mockReturnValue(
      new Promise((resolve) => {
        resolveSave = resolve
      }),
    )
    wrapper = mount(DomainFeatureScopePanel)
    await flushPromises()
    await wrapper.get('input[aria-label="Data quality & remediation for Finance"]').setValue(false)
    await button('Save changes').trigger('click')
    expect(
      wrapper
        .findAll('input[role="switch"]')
        .every((input) => input.attributes('disabled') !== undefined),
    ).toBe(true)
    expect(wrapper.emitted('busy')).toEqual([[true]])
    resolveSave(matrix())
    await flushPromises()
    expect(wrapper.get('input[role="switch"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.emitted('busy')).toEqual([[true], [false]])
  })
})
