import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import SourceLineageOptions from './SourceLineageOptions.vue'
import SourceLineageOutcome from './SourceLineageOutcome.vue'

describe('optional source lineage', () => {
  it('defaults off and explains unsupported native collection without implying an empty result', async () => {
    // The opt-in must remain an explicit source administrator choice.
    const wrapper = mount(SourceLineageOptions, {
      props: {
        modelValue: { import_lineage: false, provider: 'native', fixture: null },
        capability: {
          supported: false,
          label: 'Native unavailable',
          provider: 'unity_catalog_rest',
          reason: 'REST does not expose lineage',
          fixture_available: true,
          granularity: [],
        },
      },
    })
    expect((wrapper.get('input[type="checkbox"]').element as HTMLInputElement).checked).toBe(false)
    expect(wrapper.text()).toContain('REST does not expose lineage')
    expect(wrapper.text()).toContain(
      'Disabling collection preserves previously imported relationships',
    )
    await wrapper.get('input[type="checkbox"]').setValue(true)
    expect(wrapper.emitted('update:modelValue')?.[0]?.[0]).toMatchObject({ import_lineage: true })
    await wrapper.get('select').setValue('fixture_file')
    expect(wrapper.emitted('update:modelValue')?.[1]?.[0]).toMatchObject({
      provider: 'fixture_file',
    })
  })
  it('offers one native Unity Catalog checkbox without provider or file choices', async () => {
    // A previous development file must never silently drive the connector's normal checkbox.
    const wrapper = mount(SourceLineageOptions, {
      props: {
        nativeOnly: true,
        helpText: 'Import table and view dependencies reported by Unity Catalog during scans.',
        modelValue: {
          import_lineage: false,
          provider: 'fixture_file',
          fixture: { version: 1, provider_id: 'old-test-lineage', observations: [] },
        },
        capability: { supported: true, reason: 'Unity Catalog reports view dependencies.' },
      },
    })
    expect(wrapper.text()).toContain('Unity Catalog reports view dependencies.')
    expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(1)
    expect(wrapper.find('select').exists()).toBe(false)
    expect(wrapper.find('input[type="file"]').exists()).toBe(false)
    expect(wrapper.text()).toContain(
      'Import table and view dependencies reported by Unity Catalog during scans.',
    )
    expect(wrapper.text()).toContain(
      'Saving setup switches collection to the connector’s native provider',
    )
    await wrapper.get('input[type="checkbox"]').setValue(true)
    expect(wrapper.emitted('update:modelValue')?.[0]?.[0]).toEqual({
      import_lineage: true,
      provider: 'native',
      fixture: null,
    })
  })
  it('keeps unsupported Unity Catalog capability information without offering a substitute', () => {
    // Unsupported collection is explained truthfully instead of being replaced by test evidence.
    const wrapper = mount(SourceLineageOptions, {
      props: {
        nativeOnly: true,
        helpText: 'Import table and view dependencies reported by Unity Catalog during scans.',
        modelValue: { import_lineage: false, provider: 'native', fixture: null },
        capability: { supported: false, reason: 'Native lineage is unavailable.' },
      },
    })
    expect(wrapper.text()).toContain('Native lineage is unavailable.')
    expect(wrapper.find('select').exists()).toBe(false)
  })
  it('keeps the default native controls compact with the longer explanation available on demand', () => {
    // Routine setup shows one opt-in and summary, while detailed guarantees remain accessible from the info control.
    const wrapper = mount(SourceLineageOptions, {
      props: {
        nativeOnly: true,
        helpText: 'Import Unity Catalog dependencies during scans.',
        modelValue: { import_lineage: false, provider: 'native', fixture: null },
        capability: { supported: true, reason: 'Only declared dependencies are available.' },
      },
    })
    const help = wrapper.get('[popover]')
    expect(
      wrapper.get('button[aria-label="About lineage collection"]').attributes('popovertarget'),
    ).toBe(help.attributes('id'))
    expect(
      wrapper
        .get('button[aria-label="Close lineage explanation"]')
        .attributes('popovertargetaction'),
    ).toBe('hide')
    expect(wrapper.get('.source-lineage-summary').text()).toContain(
      'Import Unity Catalog dependencies during scans.',
    )
    expect(wrapper.findAll('fieldset > p')).toHaveLength(0)
    expect(help.text()).toContain(
      'Disabling collection preserves previously imported relationships.',
    )
    expect(help.text()).toContain('Only declared dependencies are available.')
    expect(wrapper.get('input[type="checkbox"]').attributes('aria-describedby')).toBe(
      wrapper.get('.source-lineage-summary p').attributes('id'),
    )
    wrapper.unmount()
  })
  it('keeps capability failures and retry available outside the explanation', async () => {
    // Recovering unavailable support must not require opening explanatory text first.
    const wrapper = mount(SourceLineageOptions, {
      props: {
        nativeOnly: true,
        modelValue: { import_lineage: false, provider: 'native', fixture: null },
      },
    })
    expect(wrapper.get('[role="status"]').text()).toContain('Lineage capability is unavailable.')
    await wrapper.get('button.button-secondary').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })
  it('reports partial lineage separately from imported metadata and uses only safe counts', () => {
    // Endpoint names and provider exception text are deliberately absent from collection outcomes.
    const wrapper = mount(SourceLineageOutcome, {
      props: {
        outcome: {
          status: 'partial',
          label: 'Imported test lineage',
          observations_fetched: 4,
          relationships_created: 1,
          relationships_refreshed: 0,
          excluded_endpoints: 1,
          diagnostics: ['provider_partial'],
        },
      },
    })
    expect(wrapper.text()).toContain('Lineage collection: partial')
    expect(wrapper.text()).toContain('Imported test lineage')
    expect(wrapper.text()).toContain('1 relationships created')
    expect(wrapper.text()).toContain('provider partial')
  })
})
