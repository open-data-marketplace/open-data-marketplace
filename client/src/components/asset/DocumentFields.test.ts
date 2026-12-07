import { mount, flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DocumentFields from './DocumentFields.vue'
import { listDocumentFields } from '../../services/assets'
import type { AssetDetailRead } from '../../services/generated/asset_detail_read'
import type { AssetRead } from '../../services/generated/asset_read'

vi.mock('../../services/assets', () => ({ listDocumentFields: vi.fn() }))
function field(id: number, name: string, path: (string | null)[]): AssetRead {
  // Only structural evidence enters these unit fixtures; real integration responses are never mocked.
  return {
    id,
    name,
    display_name: null,
    asset_type_id: 14,
    source_system_id: 27,
    origin: 'discovered',
    status: 'active',
    description: null,
    external_id: String(id),
    external_qualified_name: `mongodb://source/db/collection/fields/${id}`,
    external_url: null,
    created_at: '',
    updated_at: '',
    first_discovered_at: '',
    last_seen_at: '',
    metadata_updated_at: '',
    metadata_json: {
      _source_sync: {
        properties: {
          path,
          declared: { types: ['string'], required: false },
          observed: {
            types: ['string'],
            occurrences: 2,
            presence_denominator: 3,
            sample_size: 3,
            null_observations: 0,
            presence_basis: 'sampled_documents',
          },
        },
      },
    },
  }
}
const root: AssetDetailRead = {
  ...field(1, 'customers', []),
  asset_type: { id: 13, code: 'collection', name: 'Collection', icon: null },
  attributes: { items: [], missing_required_codes: [] },
}
beforeEach(() => {
  vi.clearAllMocks()
})
describe('Document field evidence', () => {
  it('expands parents before children and distinguishes literal paths', async () => {
    // Deliberately reversed API ordering must not put a nested child ahead of its parent in the visible tree.
    vi.mocked(listDocumentFields).mockResolvedValue({
      items: [
        field(3, 'address.city', ['address', 'city']),
        field(2, 'address', ['address']),
        field(4, '["address.city"]', ['address.city']),
      ],
      total: 3,
    })
    const wrapper = mount(DocumentFields, { props: { asset: root } })
    await flushPromises()
    expect(wrapper.find('a[href="#assets/3"]').exists()).toBe(false)
    await wrapper.get('button[aria-label="Expand address"]').trigger('click')
    const links = wrapper.findAll('tbody a').map((link) => link.attributes('href'))
    expect(links.indexOf('#assets/2')).toBeLessThan(links.indexOf('#assets/3'))
    expect(wrapper.text()).toContain('Declared and observed')
    expect(wrapper.text()).toContain('2 / 3 sampled documents')
    expect(wrapper.text()).toContain('Optional')
    expect(wrapper.find('a[href="#assets/4"]').exists()).toBe(true)
    expect(wrapper.get('button[aria-label="Collapse address"]').attributes('aria-expanded')).toBe(
      'true',
    )
    wrapper.unmount()
  })
  it('offers retries for errors and valid empty structure', async () => {
    // Metadata-only unvalidated collections have unknown structure, rather than a failed or invented schema.
    vi.mocked(listDocumentFields).mockRejectedValueOnce(new Error('failure'))
    const wrapper = mount(DocumentFields, { props: { asset: root } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Unable to load')
    vi.mocked(listDocumentFields).mockResolvedValue({ items: [], total: 0 })
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('unknown structure in metadata-only mode')
    wrapper.unmount()
  })
})
