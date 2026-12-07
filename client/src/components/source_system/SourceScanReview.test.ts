import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceScanReview from './SourceScanReview.vue'
import { ApiError } from '../../services/auth'
import {
  containerDecisions,
  liveScopeCounts,
  policyImpacts,
  type PolicyRead,
  type PreviewRead,
} from '../../services/sourceScanPolicies'
import type { ContainerPage } from '../../services/generated/container_page'
import type { SourceSystem } from '../../services/sourceSystems'

vi.mock('../../services/sourceScanPolicies', () => ({
  containerDecisions: vi.fn(),
  liveScopeCounts: vi.fn(),
  policyImpacts: vi.fn(),
}))
vi.mock('../../services/domains', () => ({ listDomains: vi.fn(async () => []) }))
const source: SourceSystem = {
  id: 21,
  code: 'unity',
  name: 'Unity Catalog',
  source_type: 'unity_catalog',
  environment: null,
  description: null,
  external_url: null,
  application_owner_id: null,
  is_active: true,
  asset_count: 316,
  created_at: '',
  updated_at: '',
}
const record: PolicyRead = {
  id: 54,
  source_system_id: 21,
  revision: 3,
  version: 1,
  status: 'draft',
  catalog_review_enabled: true,
  default_scan_action: 'exclude',
  unmatched_domain_action: 'unassigned',
  scope_rules: [],
  domain_rules: [],
  author_id: null,
  published_at: null,
  created_at: '',
  updated_at: '',
}
const preview: PreviewRead = {
  token: 'review-token',
  containers: 54,
  eligible: 3,
  conflicts: 0,
  existing_assets: 316,
  excluded_assets: 0,
  domain_changes: 0,
  summary: { pending: 10 },
  domain_summary: [],
}
function pendingCatalogs(total = 1): ContainerPage {
  // Imported catalogs still require review when their draft scope decision is unresolved.
  return {
    total,
    summary: { pending: total },
    domain_summary: [],
    items: total
      ? [
          {
            id: 1,
            kind: 'catalog',
            name: 'banking_data',
            canonical_identity: 'unity/banking_data',
            external_id: 'provider-catalog-1',
            first_seen_at: '',
            last_seen_at: '',
            enumeration_complete: true,
            discovery_run_id: 1,
            imported_asset_id: 900,
            parent_id: null,
            children_count: 2,
            state: 'pending',
            pending_reason: 'review',
            newly_discovered: false,
            assignment_source: 'Policy default',
            decision: { eligible: false, pending: true, domain_kind: 'unassigned' },
          },
        ]
      : [],
  }
}
const wrappers: ReturnType<typeof mount>[] = []
async function setup() {
  // Exercise the actual tabs and their existing server-filtered data services.
  const wrapper = mount(SourceScanReview, {
    props: { source, record, preview, schedule: null, published: false },
  })
  wrappers.push(wrapper)
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((button) => button.attributes('id') === 'scan-review-new_assets-tab')!
    .trigger('click')
  await flushPromises()
  return wrapper
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(policyImpacts).mockResolvedValue({ items: [], total: 0 })
  vi.mocked(containerDecisions).mockResolvedValue(pendingCatalogs())
})
afterEach(() => wrappers.splice(0).forEach((wrapper) => wrapper.unmount()))

describe('catalog scope review', () => {
  it('explains that a policy without Includes completes scans without importing assets', async () => {
    const wrapper = await setup()
    expect(wrapper.text()).toContain('This policy enables no catalogs for asset scanning.')
    expect(wrapper.text()).toContain('A scan will complete without importing assets.')
    expect(wrapper.text()).toContain('Publish at least one Include rule')
    await wrapper.setProps({
      record: {
        ...record,
        scope_rules: [
          {
            id: 1,
            name: 'Bank',
            kind: 'catalog',
            action: 'include',
            match: 'glob',
            pattern: 'bank_*',
          },
        ],
      },
    })
    expect(wrapper.text()).not.toContain('This policy enables no catalogs')
  })
  it('requests only pending ineligible catalogs before server pagination', async () => {
    const wrapper = await setup()
    expect(containerDecisions).toHaveBeenLastCalledWith(21, 54, {
      offset: 0,
      limit: 10,
      kind: 'catalog',
      status: 'pending',
      eligible: false,
    })
    expect(wrapper.find('.scan-candidate-list').text()).toContain('banking_data')
    expect(wrapper.text()).toContain('explicitly include or exclude each one before publishing')
    expect(wrapper.text()).toContain(
      'The number of new assets remains unknown until a metadata scan.',
    )
    expect(wrapper.text()).not.toContain(
      'These eligible containers have no imported container asset yet.',
    )
  })

  it('uses compact contextual links to return to the selected mapping', async () => {
    const wrapper = await setup()
    const button = wrapper.find('button[aria-label="Review mapping for banking_data"]')
    expect(button.classes()).toContain('scan-text-button')
    await button.trigger('click')
    expect(wrapper.emitted('mappings')).toEqual([['banking_data']])
  })

  it('keeps catalog filters when moving to the next server page', async () => {
    vi.mocked(containerDecisions).mockResolvedValue(pendingCatalogs(21))
    const wrapper = await setup()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')!
      .trigger('click')
    await flushPromises()
    expect(containerDecisions).toHaveBeenLastCalledWith(21, 54, {
      offset: 10,
      limit: 10,
      kind: 'catalog',
      status: 'pending',
      eligible: false,
    })
  })

  it('explains when no catalogs need a decision', async () => {
    vi.mocked(containerDecisions).mockResolvedValue(pendingCatalogs(0))
    const wrapper = await setup()
    expect(wrapper.text()).toContain(
      'No catalogs need an Include or Exclude decision in this preview.',
    )
    expect(wrapper.find('.scan-candidate-list button').exists()).toBe(false)
  })

  it('shows request failures without claiming that scope decisions are complete', async () => {
    vi.mocked(containerDecisions).mockRejectedValue(new Error('Review unavailable. Please retry.'))
    const wrapper = await setup()
    expect(wrapper.find('[role="alert"]').text()).toContain('Review unavailable. Please retry.')
    expect(wrapper.text()).not.toContain('No catalogs need an Include or Exclude decision')
    vi.mocked(containerDecisions).mockResolvedValue(pendingCatalogs())
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('.scan-candidate-list').text()).toContain('banking_data')
  })
})

describe('live domain assignment totals', () => {
  const counts = {
    preview_token: preview.token,
    observed_at: '2026-11-10T10:00:00Z',
    status: 'complete' as const,
    domains: [
      {
        domain_kind: 'domain' as const,
        domain_id: 7,
        catalogs: 1,
        schemas: 3,
        tables: 12,
        views: 2,
      },
    ],
  }
  function live() {
    // The adapter capability, rather than a database name switch, enables live counts.
    const wrapper = mount(SourceScanReview, {
      props: {
        source,
        record,
        preview,
        schedule: null,
        published: false,
        liveCountsSupported: true,
      },
    })
    wrappers.push(wrapper)
    return wrapper
  }
  it('automatically requests exact review counts and replaces the database column', async () => {
    vi.mocked(liveScopeCounts).mockResolvedValue(counts)
    const wrapper = live()
    await flushPromises()
    expect(liveScopeCounts).toHaveBeenCalledWith(21, 54, preview.token, expect.any(AbortSignal))
    const table = wrapper.get('[aria-labelledby="domain-preview-title"] table')
    expect(table.findAll('th').map((cell) => cell.text())).toEqual([
      'Data domain',
      'Catalogs',
      'Schemas',
      'Tables',
      'Views',
    ])
    expect(table.findAll('tbody td').map((cell) => cell.text())).toEqual([
      'Data domain 7',
      '1',
      '3',
      '12',
      '2',
    ])
  })
  it('shows partial listings as lower bounds', async () => {
    vi.mocked(liveScopeCounts).mockResolvedValue({ ...counts, status: 'partial' })
    const wrapper = live()
    await flushPromises()
    expect(wrapper.text()).toContain('Partial metadata coverage')
    expect(wrapper.get('[aria-labelledby="domain-preview-title"] table').text()).toContain('≥ 12')
  })
  it('keeps failures retryable instead of presenting exact zeroes', async () => {
    vi.mocked(liveScopeCounts).mockRejectedValue(new Error('Preview changed; refresh review.'))
    const wrapper = live()
    await flushPromises()
    expect(wrapper.text()).toContain('Preview changed; refresh review.')
    vi.mocked(liveScopeCounts).mockResolvedValue(counts)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Refresh live counts')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('Preview changed; refresh review.')
    expect(wrapper.get('[aria-labelledby="domain-preview-title"] table').text()).toContain('12')
  })
  it('requests a fresh policy preview after concurrent changes', async () => {
    // Retrying the same obsolete token cannot recover a concurrent edit.
    vi.mocked(liveScopeCounts).mockRejectedValue(new ApiError('Preview is stale', 409))
    const wrapper = live()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Refresh policy preview')!
      .trigger('click')
    expect(wrapper.emitted('refreshPreview')).toHaveLength(1)
  })
  it('does not request live metadata for connectors without the capability', async () => {
    const wrapper = mount(SourceScanReview, {
      props: { source, record, preview, schedule: null, published: false },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(liveScopeCounts).not.toHaveBeenCalled()
    expect(wrapper.get('[aria-labelledby="domain-preview-title"] table').text()).toContain(
      'Databases',
    )
  })
  it('ignores late counts after the policy preview changes', async () => {
    let release!: (value: typeof counts) => void
    vi.mocked(liveScopeCounts)
      .mockReturnValueOnce(
        new Promise((resolve) => {
          release = resolve
        }),
      )
      .mockResolvedValueOnce({ ...counts, preview_token: 'new-review', domains: [] })
    const wrapper = live()
    await wrapper.setProps({ preview: { ...preview, token: 'new-review' } })
    await flushPromises()
    release(counts)
    await flushPromises()
    expect(wrapper.get('[aria-labelledby="domain-preview-title"] table').text()).not.toContain('12')
  })
})
