import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import SourceViewDefinition from './SourceViewDefinition.vue'

describe('collected view definition', () => {
  it('shows only an explicitly retained source definition and renders it as text', () => {
    // SQL remains unexecuted text, even when a provider supplies markup-like content.
    const definition = 'select "<script>unsafe()</script>" as value'
    const wrapper = mount(SourceViewDefinition, {
      props: { metadata: { _source_sync: { properties: { view_definition: definition } } } },
    })
    expect(wrapper.get('pre').text()).toBe(definition)
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.text()).toContain('does not execute')
  })
  it('does not fabricate or display a definition absent from collected metadata', () => {
    // Disabled collection leaves the entire definition disclosure absent.
    const wrapper = mount(SourceViewDefinition, {
      props: { metadata: { view_definition: 'untrusted' } },
    })
    expect(wrapper.find('details').exists()).toBe(false)
  })
  it('uses authorized SQL metadata only as a fallback to a retained REST definition', () => {
    // Both adapters supply escaped metadata text, and valid REST remains the primary source.
    const wrapper = mount(SourceViewDefinition, {
      props: {
        metadata: { _databricks_sql: { views: { view_definition: 'SELECT 1 AS sql_value' } } },
      },
    })
    expect(wrapper.get('pre').text()).toBe('SELECT 1 AS sql_value')
    const primary = mount(SourceViewDefinition, {
      props: {
        metadata: {
          _source_sync: { properties: { view_definition: 'SELECT 2 AS rest_value' } },
          _databricks_sql: { views: { view_definition: 'SELECT 1 AS sql_value' } },
        },
      },
    })
    expect(primary.get('pre').text()).toBe('SELECT 2 AS rest_value')
  })
})
