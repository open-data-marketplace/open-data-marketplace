import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SourceAssetDetails from './SourceAssetDetails.vue'
import { getAsset, type AssetDetail } from '../../services/assets'
import { getDomain } from '../../services/domains'
vi.mock('../../services/assets', () => ({ getAsset: vi.fn() }))
vi.mock('../../services/domains', () => ({ getDomain: vi.fn() }))
const asset: AssetDetail = {
  id: 9,
  name: 'ledger',
  asset_type_id: 1,
  display_name: null,
  description: null,
  status: 'active',
  origin: 'discovered',
  source_system_id: 18,
  external_id: 'table-id',
  external_qualified_name: 'unity_catalog://local/finance/ledger',
  external_url: null,
  metadata_json: null,
  created_at: '',
  updated_at: '',
  first_discovered_at: null,
  last_seen_at: null,
  metadata_updated_at: null,
  asset_type: { id: 1, code: 'table', name: 'Table', icon: null },
  attributes: { items: [], missing_required_codes: [] },
  resolved_domain_kind: 'domain',
  effective_data_domain_id: 2,
  assignment_origin: 'rule',
  assignment_policy_id: 25,
  assignment_rule_id: 200,
  scan_eligible: true,
}
afterEach(() => vi.resetAllMocks())
describe('imported Asset assignment evidence', () => {
  it('shows the effective domain and winning policy independently from the Source default', async () => {
    // Source-level metadata browsing must explain the same assignment used by filtering and permissions.
    vi.mocked(getAsset).mockResolvedValue(asset)
    vi.mocked(getDomain).mockResolvedValue({
      id: 2,
      name: 'Finance',
      description: '',
      functional_owner_id: 1,
      icon: null,
    })
    const wrapper = mount(SourceAssetDetails, { props: { assetId: 9 } })
    await flushPromises()
    expect(wrapper.text()).toContain('Finance')
    expect(wrapper.text()).toContain('Container mapping · source policy #25 · rule #200')
    expect(wrapper.text()).toContain(asset.external_qualified_name)
    wrapper.unmount()
  })
  it('identifies the delegated group and immutable policy behind an inherited assignment', async () => {
    // Delegated assignments must not be misrepresented as a source policy default.
    vi.mocked(getAsset).mockResolvedValue({
      ...asset,
      assignment_origin: 'group_rule',
      assignment_rule_id: null,
      filter_group_id: 4,
      filter_group_policy_id: 6,
      filter_group_rule_index: 0,
    })
    const wrapper = mount(SourceAssetDetails, { props: { assetId: 9 } })
    await flushPromises()
    expect(wrapper.text()).toContain(
      'Filter Group rule · group #4 · group policy #6 · group rule 1 · source policy #25',
    )
    expect(wrapper.text()).not.toContain('Policy default')
    wrapper.unmount()
  })
  it.each([
    ['enterprise_shared', 'Enterprise shared'],
    ['unassigned', 'Unassigned'],
  ])('keeps %s separate from parent-domain fallback', async (kind, label) => {
    // Neither deliberate null-domain choice should request or display a parent domain.
    vi.mocked(getAsset).mockResolvedValue({
      ...asset,
      resolved_domain_kind: kind,
      effective_data_domain_id: null,
    })
    const wrapper = mount(SourceAssetDetails, { props: { assetId: 9 } })
    await flushPromises()
    expect(wrapper.text()).toContain(label)
    expect(getDomain).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
