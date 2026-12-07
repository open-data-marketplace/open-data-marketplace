import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import SourceScanMapping from './SourceScanMapping.vue'
import {
  containerDecisions,
  editablePolicy,
  type ContainerPage,
  type PolicyRead,
} from '../../services/sourceScanPolicies'
import type { SourceSystem } from '../../services/sourceSystems'

vi.mock('../../services/sourceScanPolicies', async (original) => ({
  ...(await original<typeof import('../../services/sourceScanPolicies')>()),
  containerDecisions: vi.fn(),
}))
vi.mock('../../services/domains', () => ({
  listDomains: vi.fn(async () => [{ id: 2, name: 'Finance' }]),
}))
const source: SourceSystem = {
  id: 42,
  code: 'unity',
  name: 'Unity local',
  source_type: 'unity_catalog',
  environment: null,
  description: null,
  external_url: null,
  application_owner_id: null,
  is_active: true,
  asset_count: 0,
  created_at: '',
  updated_at: '',
}
const policy: PolicyRead = {
  id: 2,
  source_system_id: 42,
  revision: 1,
  version: 2,
  status: 'draft',
  published_at: null,
  default_scan_action: 'exclude',
  unmatched_domain_action: 'unassigned',
  scope_rules: [],
  domain_rules: [],
  author_id: null,
  created_at: '',
  updated_at: '',
}
function result(domain: 'enterprise_shared' | 'domain' = 'enterprise_shared'): ContainerPage {
  // The backend, not the component, owns exclusion and effective domain decisions.
  return {
    total: 30,
    summary: {
      included: 0,
      excluded: 30,
      pending: 0,
      conflicting: 0,
      unmapped: 0,
      newly_discovered: 0,
    },
    domain_summary: [],
    items: [
      {
        id: 1,
        kind: 'catalog',
        name: 'archive_finance_2025',
        canonical_identity: 'unity/archive_finance_2025',
        parent_id: null,
        parent_identity: null,
        external_id: 'catalog-1',
        first_seen_at: '',
        last_seen_at: '',
        enumeration_complete: true,
        discovery_run_id: 24,
        imported_asset_id: null,
        children_count: 1,
        state: 'excluded',
        newly_discovered: false,
        assignment_source: 'Exact mapping',
        decision: {
          eligible: false,
          domain_kind: domain,
          domain_id: domain === 'domain' ? 2 : null,
        },
      },
    ],
  }
}
const wrappers: ReturnType<typeof mount>[] = []
function setup(sourceType = 'unity_catalog') {
  // Echo parent events just as the setup workflow does, including its shared summary page.
  const wrapper = mount(SourceScanMapping, {
    props: {
      source: { ...source, source_type: sourceType },
      catalogOnly: sourceType === 'unity_catalog',
      record: policy,
      modelValue: editablePolicy(policy),
      busy: false,
      jobActive: false,
      dirty: false,
      testRule: vi.fn(),
      'onUpdate:modelValue': (value) => {
        void wrapper.setProps({ modelValue: value })
      },
      onPage: (page) => {
        // The setup page stores the result in a ref, preserving its reactive identity.
        void wrapper.setProps({ initialPage: reactive(page) })
      },
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.mocked(containerDecisions).mockResolvedValue(result())
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.clearAllMocks()
})
describe('mapping decision refresh', () => {
  it.each([
    ['unity_catalog', false],
    ['databricks_unity_catalog', false],
    ['mysql', true],
  ] as const)(
    'limits advanced Regex authoring according to connector %s',
    async (sourceType, regexAllowed) => {
      const wrapper = setup(sourceType)
      await flushPromises()
      expect(wrapper.find('option[value="regex"]').exists()).toBe(regexAllowed)
    },
  )
  it('keeps the edited row, selections and rule editor mounted while reevaluating a saved assignment', async () => {
    // A background decision refresh must not collapse the page or discard unfinished work.
    const wrapper = setup()
    await flushPromises()
    const select = wrapper.get('select[aria-label="Data domain for archive_finance_2025"]')
    const original = select.element
    const selection = 'input[aria-label="Select catalog archive_finance_2025"]'
    await wrapper.get<HTMLInputElement>(selection).setValue(true)
    expect(wrapper.get<HTMLInputElement>(selection).element.checked).toBe(true)
    await wrapper
      .get('input[placeholder="e.g. Finance production catalogs"]')
      .setValue('Unfinished rule')
    let finish: (page: ContainerPage) => void = () => undefined
    vi.mocked(containerDecisions).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    await select.setValue('2')
    await flushPromises()
    expect(wrapper.emitted('save')).toHaveLength(1)
    expect(wrapper.props('modelValue').scope_rules).toEqual([])
    await wrapper.setProps({ record: { ...policy, revision: 2 } })
    expect(wrapper.get('select[aria-label="Data domain for archive_finance_2025"]').element).toBe(
      original,
    )
    expect(wrapper.get('.scan-table-scroll').attributes('aria-busy')).toBe('true')
    finish(result('domain'))
    await flushPromises()
    expect(wrapper.get('select[aria-label="Data domain for archive_finance_2025"]').element).toBe(
      original,
    )
    expect(wrapper.get<HTMLInputElement>(selection).element.checked).toBe(true)
    expect(
      wrapper.get<HTMLInputElement>('input[placeholder="e.g. Finance production catalogs"]').element
        .value,
    ).toBe('Unfinished rule')
    expect(wrapper.get('tbody tr').text()).toContain('Finance')
    expect(wrapper.get('tbody tr').text()).toContain('excluded')
  })
  it('preserves search and pagination when a policy revision is saved', async () => {
    // Saving one mapping must stay on the same server-filtered page.
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[type="search"]').setValue('archive')
    await vi.waitFor(() =>
      expect(containerDecisions).toHaveBeenLastCalledWith(
        42,
        2,
        expect.objectContaining({ search: 'archive' }),
        expect.any(AbortSignal),
      ),
    )
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')!
      .trigger('click')
    await flushPromises()
    await wrapper.setProps({ record: { ...policy, revision: 2 } })
    await flushPromises()
    expect(containerDecisions).toHaveBeenLastCalledWith(
      42,
      2,
      expect.objectContaining({ search: 'archive', offset: 15 }),
      expect.any(AbortSignal),
    )
  })
  it('keeps expanded schemas and refreshes their inherited decisions', async () => {
    // A parent domain edit must refresh visible children without closing their tree.
    const root = result()
    root.items[0].kind = 'database'
    const child = result()
    child.total = 1
    child.items[0] = {
      ...child.items[0],
      id: 2,
      kind: 'schema',
      name: 'reporting',
      parent_id: 1,
      parent_identity: root.items[0].canonical_identity,
    }
    vi.mocked(containerDecisions).mockImplementation(async (_source, _policy, options) =>
      options?.parent_id === 1 ? child : root,
    )
    const wrapper = setup('mysql')
    await flushPromises()
    await wrapper.get('[aria-label="Expand archive_finance_2025"]').trigger('click')
    await flushPromises()
    const schema = wrapper.get('select[aria-label="Data domain for reporting"]').element
    child.items[0].decision = { eligible: false, domain_kind: 'domain', domain_id: 2 }
    await wrapper.setProps({ record: { ...policy, revision: 2 } })
    await flushPromises()
    expect(wrapper.find('[aria-label="Collapse archive_finance_2025"]').exists()).toBe(true)
    expect(wrapper.get('select[aria-label="Data domain for reporting"]').element).toBe(schema)
    expect(wrapper.get('tbody').text()).toContain('Finance')
  })
  it('retains the visible mapping after a failed refresh and supports retry', async () => {
    // Evaluation errors remain explicit without replacing the editable table with an empty state.
    const wrapper = setup()
    await flushPromises()
    const original = wrapper.get('table').element
    vi.mocked(containerDecisions).mockRejectedValueOnce(new Error('Decisions unavailable'))
    await wrapper.setProps({ record: { ...policy, revision: 2 } })
    await flushPromises()
    expect(wrapper.get('table').element).toBe(original)
    expect(wrapper.get('[role="alert"]').text()).toContain('Decisions unavailable')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('table').element).toBe(original)
  })
})
