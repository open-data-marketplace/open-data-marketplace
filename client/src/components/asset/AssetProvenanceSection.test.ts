import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import AssetProvenanceSection from './AssetProvenanceSection.vue'
import type { AssetDetail } from '../../services/assets'

const base = {
  id: 1,
  asset_type_id: 1,
  name: 'customer',
  display_name: null,
  description: null,
  status: 'active',
  origin: 'manual',
  source_system_id: null,
  external_id: null,
  external_qualified_name: null,
  external_url: null,
  metadata_json: null,
  created_at: '2024-01-01T00:00:00',
  updated_at: '2024-01-01T00:00:00',
  first_discovered_at: null,
  last_seen_at: null,
  metadata_updated_at: null,
  asset_type: { id: 1, code: 'table', name: 'Table', icon: null },
  source_system: null,
} as unknown as AssetDetail

describe('AssetProvenanceSection', () => {
  it('shows only the manual origin for manual assets', () => {
    const wrapper = mount(AssetProvenanceSection, { props: { asset: base } })
    expect(wrapper.findAll('.asset-provenance__row')).toHaveLength(1)
    expect(wrapper.text()).toContain('Manual')
  })

  it('shows provenance for discovered assets and hides blank rows', () => {
    const asset = {
      ...base,
      origin: 'discovered',
      status: 'missing',
      external_qualified_name: 'main.customer.customer',
      external_url: 'https://dbx.test/t',
      last_seen_at: '2024-02-01T10:00:00',
      source_system: {
        id: 2,
        code: 'dbx',
        name: 'Databricks Production',
        source_type: 'databricks_unity_catalog',
        environment: null,
        is_active: true,
      },
    } as AssetDetail
    const wrapper = mount(AssetProvenanceSection, { props: { asset } })
    const text = wrapper.text()
    expect(text).toContain('Databricks Production')
    expect(text).toContain('Databricks Unity Catalog')
    expect(text).toContain('main.customer.customer')
    expect(text).toContain('Last seen')
    expect(text).toContain('Missing from source')
    expect(text).not.toContain('First discovered')
    expect(text).not.toContain('Metadata updated')
    expect(wrapper.get('a').attributes('href')).toBe('https://dbx.test/t')
  })

  it('does not render unsafe external links', () => {
    const asset = { ...base, external_url: 'javascript:alert(1)' } as AssetDetail
    expect(mount(AssetProvenanceSection, { props: { asset } }).find('a').exists()).toBe(false)
  })
})
