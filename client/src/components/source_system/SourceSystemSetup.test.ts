import profileFixtures from '../../testFixtures/connectorProfiles.json'
import type { ConnectorConfiguration } from '../../services/generated/connector_configuration'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceSystemSetup from './SourceSystemSetup.vue'
import { confirmAction } from '../../composables/useActionConfirmation'
import { ApiError } from '../../services/auth'
import {
  getSourceConnection,
  getSourceSyncRun,
  listSourceSyncRuns,
} from '../../services/sourceSystems'
import * as policies from '../../services/sourceScanPolicies'
import { editablePolicy } from '../../services/sourceScanPolicies'
import type { PolicyRead } from '../../services/generated/policy_read'
import type { SourceSystem } from '../../services/sourceSystems'

vi.mock('../../services/catalogReview', () => ({
  getCatalogEditor: vi.fn(async () => ({ revision: 0, base_policy_revision: 1, content: null })),
}))
vi.mock('../../services/sourceScanPolicies', async (original) => ({
  ...(await original<typeof import('../../services/sourceScanPolicies')>()),
  listPolicies: vi.fn(),
  createPolicy: vi.fn(),
  containerDecisions: vi.fn(),
  savePolicy: vi.fn(),
  previewPolicy: vi.fn(),
  publishPolicy: vi.fn(),
  discardPolicy: vi.fn(),
  discoverCatalogs: vi.fn(),
  discoverContainers: vi.fn(),
}))
vi.mock('../../composables/useActionConfirmation', () => ({
  confirmAction: vi.fn(async () => true),
}))
vi.mock('../../services/sourceSystems', () => ({
  getSourceSchedule: vi.fn(async () => null),
  getSourceConnection: vi.fn(async () => null),
  getSourceSystemFilterOptions: vi.fn(async () => ({
    source_types: [],
    environments: [],
    connector_configurations: profileFixtures as ConnectorConfiguration[],
  })),
  getSourceSyncRun: vi.fn(),
  listSourceSyncRuns: vi.fn(async () => ({ items: [] })),
}))
const source: SourceSystem = {
  id: 42,
  code: 'unity',
  name: 'Unity local',
  source_type: 'unity_catalog',
  environment: 'Development',
  is_active: true,
  description: null,
  external_url: null,
  application_owner_id: null,
  asset_count: 0,
  created_at: '',
  updated_at: '',
}
const published: PolicyRead = {
  id: 1,
  source_system_id: 42,
  version: 1,
  revision: 1,
  status: 'published',
  default_scan_action: 'exclude',
  unmatched_domain_action: 'unassigned',
  scope_rules: [],
  domain_rules: [],
  author_id: null,
  created_at: '',
  updated_at: '',
  published_at: '',
}
const draft: PolicyRead = { ...published, id: 2, status: 'draft', version: 2 }
const page = {
  items: [],
  total: 0,
  summary: {
    included: 0,
    excluded: 0,
    pending: 0,
    conflicting: 0,
    unmapped: 0,
    newly_discovered: 0,
  },
  domain_summary: [],
}
const preview = {
  token: 'review-token',
  containers: 0,
  eligible: 0,
  conflicts: 0,
  existing_assets: 0,
  excluded_assets: 0,
  domain_changes: 0,
  summary: page.summary,
  domain_summary: [],
}
const wrappers: ReturnType<typeof mount>[] = []
const prepareReview = vi.fn(async () => true)
const prepareInventory = vi.fn(async () => {})
const CatalogWorkspaceStub = defineComponent({
  name: 'SourceCatalogWorklist',
  props: ['source', 'record', 'busy', 'discovering'],
  emits: ['changed', 'busy', 'discover'],
  setup(_props, { expose }) {
    expose({ prepareReview, prepareInventory, canReview: true, focusSearch: vi.fn() })
    return () => h('section', { 'aria-label': 'Catalog workspace' })
  },
})
function setup(
  system: SourceSystem | null = source,
  mappingOnly = !!system &&
    ['unity_catalog', 'databricks_unity_catalog'].includes(system.source_type),
) {
  // Stub child rendering while letting jsdom resolve the workspace's actual visibility.
  const wrapper = mount(SourceSystemSetup, {
    attachTo: document.body,
    props: { system, sourceTypes: [], mappingOnly },
    global: {
      stubs: {
        SourceSystemForm: true,
        SourceScanMapping: true,
        SourceCatalogWorklist: CatalogWorkspaceStub,
        SourceScanReview: true,
      },
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  prepareInventory.mockReset().mockResolvedValue(undefined)
  vi.mocked(getSourceConnection).mockResolvedValue(null)
  vi.mocked(policies.discoverCatalogs)
    .mockReset()
    .mockResolvedValue({
      id: 24,
      status: 'succeeded',
      containers_discovered: 2,
      assets_created: 0,
    } as Awaited<ReturnType<typeof policies.discoverCatalogs>>)
  vi.mocked(policies.listPolicies).mockResolvedValue([draft, published])
  vi.mocked(policies.createPolicy).mockResolvedValue(draft)
  vi.mocked(policies.containerDecisions).mockResolvedValue(page)
  vi.mocked(policies.savePolicy).mockResolvedValue({ ...draft, revision: 2 })
  vi.mocked(policies.previewPolicy).mockResolvedValue(preview)
  vi.mocked(policies.publishPolicy).mockResolvedValue({ ...draft, status: 'published' })
})
afterEach(() => {
  for (const wrapper of wrappers.splice(0)) wrapper.unmount()
  vi.useRealTimers()
  vi.clearAllMocks()
})
async function advance(wrapper: ReturnType<typeof mount>, saved = source) {
  await flushPromises()
  const form = wrapper.findComponent({ name: 'SourceSystemForm' })
  if (form.exists()) form.vm.$emit('saved', saved)
  await flushPromises()
}
describe('Source setup policy workflow', () => {
  it('retries a failed policy load directly on the mapping tab', async () => {
    // Policy outages never redirect administrators into connection setup.
    vi.mocked(policies.listPolicies).mockRejectedValueOnce(new Error('Policy unavailable'))
    const wrapper = setup()
    await flushPromises()
    expect(wrapper.text()).toContain('Policy unavailable')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'SourceSystemForm' }).exists()).toBe(false)
    expect(policies.discoverCatalogs).toHaveBeenCalledTimes(1)
  })
  it('opens Soda configuration without initializing mapping policies or discovery', async () => {
    const soda = { ...source, source_type: 'soda' }
    const wrapper = setup(soda)
    await flushPromises()
    expect(policies.listPolicies).not.toHaveBeenCalled()
    expect(policies.createPolicy).not.toHaveBeenCalled()
    expect(policies.discoverCatalogs).not.toHaveBeenCalled()
    expect(wrapper.findComponent({ name: 'SourceSystemForm' }).exists()).toBe(true)
    await advance(wrapper, soda)
    expect(wrapper.emitted('saved')?.[0]?.[0]).toEqual(soda)
  })

  it('keeps the loading dialog open until the complete snapshot has been prepared', async () => {
    let prepared!: () => void
    prepareInventory.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          prepared = resolve
        }),
    )
    const wrapper = setup()
    await wrapper.setProps({ guidedEdit: true })
    await advance(wrapper)
    expect(wrapper.find('dialog').exists()).toBe(true)
    expect(policies.discoverCatalogs).toHaveBeenCalledTimes(1)
    prepared()
    await flushPromises()
    expect(wrapper.find('dialog').exists()).toBe(false)
  })

  it.each(['unity_catalog', 'databricks_unity_catalog'])(
    'finishes %s connection editing without opening mapping management',
    async (sourceType) => {
      // Connection changes are independent of the separately accessible catalog workspace.
      const saved = { ...source, source_type: sourceType }
      const wrapper = setup(saved, false)
      await wrapper.setProps({ guidedEdit: true })
      await advance(wrapper, saved)
      expect(wrapper.emitted('saved')?.[0]?.[0]).toEqual(saved)
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).exists()).toBe(false)
      expect(wrapper.find('.catalog-mapping-intro').exists()).toBe(false)
      expect(policies.listPolicies).not.toHaveBeenCalled()
      expect(policies.discoverCatalogs).not.toHaveBeenCalled()
    },
  )
  it('opens a standard database setup without creating a catalog policy or fixed stepper', async () => {
    // PostgreSQL can contain several schemas while retaining one source-level Data Domain.
    const wrapper = mount(SourceSystemSetup, {
      props: {
        system: { ...source, source_type: 'postgresql' },
        sourceTypes: [],
        connectorConfigurations: [
          {
            code: 'postgresql',
            name: 'PostgreSQL',
            source_types: ['postgresql'],
            default_port: 5432,
            flow: 'database',
          },
        ],
      },
      global: { stubs: { SourceSystemForm: true } },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.find('.scan-steps').exists()).toBe(false)
    expect(policies.listPolicies).not.toHaveBeenCalled()
    expect(policies.createPolicy).not.toHaveBeenCalled()
    const editor = wrapper.findComponent({ name: 'SourceSystemForm' })
    expect(editor.props('workflow')).toBe(true)
    editor.vm.$emit('saved', { ...source, source_type: 'postgresql' })
    await flushPromises()
    expect(wrapper.emitted('saved')).toHaveLength(1)
    expect(policies.discoverCatalogs).not.toHaveBeenCalled()
  })
  it.each(['unity_catalog', 'databricks_unity_catalog'])(
    'resumes %s at scope with no rules or inventory after setup was saved',
    async (sourceType) => {
      // Connection persistence, not rule count or discovery success, determines the return step.
      vi.mocked(getSourceConnection).mockResolvedValue({
        id: 1,
        source_system_id: source.id,
        connector_type: sourceType,
        host: 'localhost',
        port: 8081,
        database_name: null,
        username: '',
        ssl_mode: null,
        connection_options_json: null,
        credentials_configured: false,
        credential_version: 1,
        is_enabled: true,
        last_connection_test_at: null,
        last_connection_test_status: null,
        last_connection_test_message: null,
        created_at: '',
        updated_at: '',
      })
      const wrapper = setup({ ...source, source_type: sourceType })
      await flushPromises()
      expect(wrapper.get('#scan-workflow-title').text()).toBe('Mapping Catalogs')
      expect(wrapper.findComponent({ name: 'SourceSystemForm' }).exists()).toBe(false)
      expect(wrapper.find('.scan-steps').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('Back to connection')
      expect(wrapper.get('#catalog-mapping-purpose').text()).toBe(
        'Give Data Domain teams ownership of their catalogs',
      )
      expect(policies.createPolicy).not.toHaveBeenCalled()
      expect(policies.discoverCatalogs).toHaveBeenCalledTimes(1)
    },
  )
  it.each(['unity_catalog', 'databricks_unity_catalog'])(
    'automatically fetches catalog names after %s setup',
    async (sourceType) => {
      // Catalog setup must not depend on a queued worker or request child metadata.
      vi.mocked(policies.discoverCatalogs).mockResolvedValue({
        id: 24,
        status: 'succeeded',
        job_kind: 'discovery',
        containers_discovered: 2,
        assets_created: 0,
      } as Awaited<ReturnType<typeof policies.discoverCatalogs>>)
      const configuredSource = { ...source, source_type: sourceType }
      const wrapper = setup(configuredSource)
      await advance(wrapper, configuredSource)
      expect(wrapper.find('.scan-notice').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('View job results')
      expect(policies.discoverCatalogs).toHaveBeenCalledTimes(1)
      expect(policies.discoverCatalogs).toHaveBeenCalledWith(42, expect.any(AbortSignal))
      expect(policies.discoverContainers).not.toHaveBeenCalled()
      expect(policies.containerDecisions).not.toHaveBeenCalled()
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).props('discovering')).toBe(
        false,
      )
    },
  )

  it('finishes guided creation without entering the saved-source review workflow', async () => {
    const wrapper = setup(null)
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SourceSystemForm' }).props('guided')).toBe(true)
    expect(policies.discoverCatalogs).not.toHaveBeenCalled()
    await advance(wrapper)
    expect(wrapper.emitted('saved')).toEqual([[source]])
    expect(policies.createPolicy).not.toHaveBeenCalled()
    expect(policies.discoverCatalogs).not.toHaveBeenCalled()
    expect(policies.discoverContainers).not.toHaveBeenCalled()
  })

  it('shows discovery in progress on the mapping step without waiting for a worker', async () => {
    // Continue opens mappings immediately while the direct catalog request is still pending.
    let finish: (value: Awaited<ReturnType<typeof policies.discoverCatalogs>>) => void = () =>
      undefined
    vi.mocked(policies.discoverCatalogs).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = setup()
    await advance(wrapper)
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).props('discovering')).toBe(true)
    expect(wrapper.findComponent({ name: 'UnityCatalogFetchDialog' }).exists()).toBe(true)
    expect(wrapper.text()).toContain('Fetching catalogs...')
    expect(wrapper.text()).toContain('This window will close automatically.')
    expect(wrapper.text()).toContain('Catalog discovery in progress')
    expect(wrapper.get('#scan-workflow-title').text()).toBe('Mapping Catalogs')
    finish({ id: 24, status: 'succeeded', containers_discovered: 2, assets_created: 0 } as Awaited<
      ReturnType<typeof policies.discoverCatalogs>
    >)
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).props('discovering')).toBe(
      false,
    )
    expect(wrapper.findComponent({ name: 'UnityCatalogFetchDialog' }).exists()).toBe(false)
  })

  it('keeps failed automatic discovery retryable on the mapping step', async () => {
    // A transient remote error must not send the user back through connection setup.
    vi.mocked(policies.discoverCatalogs).mockRejectedValueOnce(
      new Error('Catalog service unavailable'),
    )
    const wrapper = setup()
    await advance(wrapper)
    expect(wrapper.get('[role="alert"]').text()).toContain("Couldn't fetch catalogs")
    expect(wrapper.text()).not.toContain('Catalog service unavailable')
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).props('discovering')).toBe(
      false,
    )
    wrapper.findComponent({ name: 'SourceCatalogWorklist' }).vm.$emit('discover')
    await flushPromises()
    expect(policies.discoverCatalogs).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })

  it('keeps publication blocked after a previously successful inventory refresh fails', async () => {
    const wrapper = setup()
    await advance(wrapper)
    const publish = () => wrapper.findAll('button').find((button) => button.text() === 'Publish')!
    expect(publish().attributes('disabled')).toBeUndefined()
    prepareInventory.mockRejectedValueOnce(new Error('Classification unavailable'))
    wrapper.findComponent({ name: 'SourceCatalogWorklist' }).vm.$emit('discover')
    await flushPromises()
    await wrapper.get('dialog button').trigger('click')
    expect(publish().attributes('disabled')).toBeDefined()
    expect(policies.publishPolicy).not.toHaveBeenCalled()
    await wrapper.get('.scan-notice button').trigger('click')
    await flushPromises()
    expect(publish().attributes('disabled')).toBeUndefined()
  })

  it.each(['error', 'partial'])(
    'hides the retained workspace after closing %s until retry succeeds',
    async (outcome) => {
      if (outcome === 'error')
        vi.mocked(policies.discoverCatalogs).mockRejectedValueOnce(new Error('Unavailable'))
      else
        vi.mocked(policies.discoverCatalogs).mockResolvedValueOnce({
          id: 24,
          status: 'partially_succeeded',
          containers_discovered: 1,
          assets_created: 0,
        } as Awaited<ReturnType<typeof policies.discoverCatalogs>>)
      vi.mocked(policies.discoverCatalogs).mockRejectedValueOnce(new Error('Unavailable again'))
      const wrapper = setup()
      await flushPromises()
      expect(wrapper.findComponent({ name: 'UnityCatalogFetchDialog' }).exists()).toBe(true)
      await advance(wrapper)
      const workspace = wrapper.findComponent({ name: 'SourceCatalogWorklist' }).element
      await wrapper.get('dialog button').trigger('click')
      expect(wrapper.find('dialog').exists()).toBe(false)
      expect(wrapper.text()).toContain('Catalog discovery interrupted')
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).element).toBe(workspace)
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(false)
      expect(policies.discardPolicy).not.toHaveBeenCalled()
      await wrapper.get('.scan-notice button').trigger('click')
      await flushPromises()
      expect(wrapper.get('dialog').text()).toContain("Couldn't fetch catalogs")
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(false)
      let finish!: (value: Awaited<ReturnType<typeof policies.discoverCatalogs>>) => void
      vi.mocked(policies.discoverCatalogs).mockReturnValueOnce(
        new Promise((resolve) => {
          finish = resolve
        }),
      )
      const popup = wrapper.findComponent({ name: 'UnityCatalogFetchDialog' })
      popup.vm.$emit('retry')
      popup.vm.$emit('retry')
      await flushPromises()
      expect(policies.discoverCatalogs).toHaveBeenCalledTimes(3)
      expect(wrapper.get('dialog').text()).toContain('Fetching catalogs...')
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(false)
      finish({
        id: 25,
        status: 'succeeded',
        containers_discovered: 0,
        assets_created: 0,
      } as Awaited<ReturnType<typeof policies.discoverCatalogs>>)
      await flushPromises()
      expect(wrapper.find('dialog').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('Catalog discovery interrupted')
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).element).toBe(workspace)
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(true)
    },
  )

  it.each(['resolve', 'reject'] as const)(
    'times out a hung fetch and ignores its late %s after retry succeeds',
    async (outcome) => {
      vi.useFakeTimers()
      let finish!: (value: Awaited<ReturnType<typeof policies.discoverCatalogs>>) => void
      let fail!: (reason: Error) => void
      vi.mocked(policies.discoverCatalogs).mockReturnValueOnce(
        new Promise((resolve, reject) => {
          finish = resolve
          fail = reject
        }),
      )
      const wrapper = setup()
      await advance(wrapper)
      const signal = vi.mocked(policies.discoverCatalogs).mock.calls[0][1]!
      await vi.advanceTimersByTimeAsync(30_000)
      await flushPromises()
      expect(signal.aborted).toBe(true)
      expect(wrapper.get('dialog').text()).toContain('Fetching catalogs is taking too long')
      expect(wrapper.text()).toContain('Your settings and rules are safe.')
      await wrapper.get('dialog button').trigger('click')
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(false)
      await wrapper.get('.scan-notice button').trigger('click')
      await flushPromises()
      expect(policies.discoverCatalogs).toHaveBeenCalledTimes(2)
      expect(wrapper.find('dialog').exists()).toBe(false)
      expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(true)
      if (outcome === 'reject') fail(new Error('Obsolete request failed'))
      else
        finish({ id: 99, status: 'succeeded' } as Awaited<
          ReturnType<typeof policies.discoverCatalogs>
        >)
      await flushPromises()
      expect(wrapper.text()).not.toContain('#99')
      expect(wrapper.find('dialog').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('Obsolete request failed')
    },
  )

  it('aborts discovery and ignores completion after navigating away', async () => {
    let finish!: (value: Awaited<ReturnType<typeof policies.discoverCatalogs>>) => void
    vi.mocked(policies.discoverCatalogs).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = setup()
    await advance(wrapper)
    const signal = vi.mocked(policies.discoverCatalogs).mock.calls[0][1]!
    wrapper.unmount()
    expect(signal.aborted).toBe(true)
    finish({ id: 99, status: 'succeeded' } as Awaited<ReturnType<typeof policies.discoverCatalogs>>)
    await flushPromises()
    expect(policies.discoverCatalogs).toHaveBeenCalledTimes(1)
  })

  it('does not release another operation when a timed-out request eventually completes', async () => {
    vi.useFakeTimers()
    let finish!: (value: Awaited<ReturnType<typeof policies.discoverCatalogs>>) => void
    vi.mocked(policies.discoverCatalogs).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = setup()
    await advance(wrapper)
    await vi.advanceTimersByTimeAsync(30_000)
    await wrapper.get('dialog button').trigger('click')
    const workspace = wrapper.findComponent({ name: 'SourceCatalogWorklist' })
    workspace.vm.$emit('busy', true)
    await flushPromises()
    finish({ id: 99, status: 'succeeded' } as Awaited<ReturnType<typeof policies.discoverCatalogs>>)
    await flushPromises()
    expect(workspace.props('busy')).toBe(true)
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(wrapper.text()).toContain('Catalog discovery interrupted')
    expect(wrapper.text()).not.toContain('#99')
  })

  it.each(['unmount', 'discovery'])(
    'ignores a terminal progress response after %s',
    async (replacement) => {
      // Even a transport that ignores cancellation must not trigger a new inventory request.
      vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
      try {
        const job = { id: 24, status: 'running' } as Awaited<ReturnType<typeof getSourceSyncRun>>
        vi.mocked(listSourceSyncRuns).mockResolvedValueOnce({ items: [job], total: 1 })
        let finish!: (value: typeof job) => void
        vi.mocked(getSourceSyncRun).mockReturnValueOnce(
          new Promise((resolve) => {
            finish = resolve
          }),
        )
        // A newer catalog listing can complete while the previous scan progress read is in flight.
        let discover!: (value: typeof job) => void
        vi.mocked(policies.discoverCatalogs).mockReturnValueOnce(
          new Promise((resolve) => {
            discover = resolve
          }),
        )
        const wrapper = setup()
        await flushPromises()
        await vi.advanceTimersByTimeAsync(1200)
        const signal = vi.mocked(getSourceSyncRun).mock.calls[0][2]
        if (replacement === 'unmount') wrapper.unmount()
        else {
          discover({ ...job, id: 99, status: 'succeeded', job_kind: 'discovery' })
          await flushPromises()
          expect(prepareInventory).toHaveBeenCalledOnce()
        }
        expect(signal?.aborted).toBe(true)
        vi.mocked(policies.containerDecisions).mockClear()
        finish({ ...job, status: 'succeeded' })
        await flushPromises()
        if (replacement === 'discovery') expect(wrapper.text()).not.toContain('#24')
        expect(policies.containerDecisions).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    },
  )

  it('preserves explicit discovery for MySQL setup', async () => {
    // Other connectors retain their existing inventory workflow.
    const mysql = { ...source, source_type: 'mysql' }
    const wrapper = setup(mysql)
    await flushPromises()
    wrapper.findComponent({ name: 'SourceSystemForm' }).vm.$emit('saved', mysql)
    await flushPromises()
    expect(policies.discoverCatalogs).not.toHaveBeenCalled()
    expect(policies.discoverContainers).not.toHaveBeenCalled()
  })

  it('does not mount review content while inventory loads for a resumed connection', async () => {
    // A partially loaded draft belongs to connection setup, not to a stale publication preview.
    let finish: (value: PolicyRead[]) => void = () => undefined
    vi.mocked(policies.listPolicies).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = setup()
    await flushPromises()
    expect(wrapper.text()).toContain('Loading source configuration')
    expect(wrapper.findComponent({ name: 'SourceScanReview' }).exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Refresh preview')
    expect(wrapper.text()).not.toContain('Back to mappings')
    finish([draft, published])
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'SourceScanReview' }).exists()).toBe(false)
  })

  it('waits for existing policy defaults before mounting editable scan settings', async () => {
    // Opening lineage/definition settings must not reset Unassigned to the source default while policy loading finishes.
    let finish: (value: PolicyRead[]) => void = () => undefined
    vi.mocked(policies.listPolicies).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = setup()
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SourceSystemForm' }).exists()).toBe(false)
    expect(wrapper.text()).toContain('Loading source configuration')
    finish([draft, published])
    await flushPromises()
    expect(
      wrapper.findComponent({ name: 'SourceCatalogWorklist' }).props('record')
        .unmatched_domain_action,
    ).toBe('unassigned')
  })

  it('discards only the confirmed revision and returns to the retained source', async () => {
    // Closing an explicit draft must not publish it or affect the active snapshot.
    vi.mocked(policies.discardPolicy).mockResolvedValue(undefined)
    const wrapper = setup()
    await advance(wrapper)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Discard draft')!
      .trigger('click')
    await flushPromises()
    expect(confirmAction).toHaveBeenCalled()
    expect(policies.discardPolicy).toHaveBeenCalledWith(42, draft)
    expect(policies.publishPolicy).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')?.[0]).toEqual([source])
  })
  it('resumes a saved draft rather than making a duplicate version', async () => {
    const wrapper = setup()
    await advance(wrapper)
    expect(policies.createPolicy).not.toHaveBeenCalled()
    expect(wrapper.get('.scan-version').text()).toContain('Version 2')
    expect(wrapper.get('#scan-workflow-title').text()).toBe('Mapping Catalogs')
  })
  it('copies a published snapshot into an editable new version', async () => {
    vi.mocked(policies.listPolicies).mockResolvedValue([published])
    const wrapper = setup()
    await flushPromises()
    expect(policies.createPolicy).toHaveBeenCalledWith(42, editablePolicy(published))
    wrapper.unmount()
  })
  it('publishes the atomic catalog-operation revision without rewriting its rules or showing review', async () => {
    const wrapper = setup()
    await advance(wrapper)
    wrapper
      .findComponent({ name: 'SourceCatalogWorklist' })
      .vm.$emit('changed', { ...draft, revision: 2, catalog_review_enabled: true })
    vi.mocked(policies.listPolicies).mockResolvedValue([{ ...draft, revision: 2 }, published])
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    await flushPromises()
    expect(policies.savePolicy).not.toHaveBeenCalled()
    expect(policies.previewPolicy).toHaveBeenCalledWith(42, 2)
    expect(prepareReview).toHaveBeenCalled()
    expect(policies.publishPolicy).toHaveBeenCalledWith(42, 2, 'review-token', false)
    expect(wrapper.findComponent({ name: 'SourceScanReview' }).exists()).toBe(false)
    expect(wrapper.emitted('saved')).toEqual([[source, 'overview']])
  })
  it('keeps publication errors on the mapping screen and refreshes the token on retry', async () => {
    const wrapper = setup()
    await advance(wrapper)
    vi.mocked(policies.publishPolicy).mockRejectedValueOnce(
      new ApiError('Preview is stale; preview the policy again', 409),
    )
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Preview is stale')
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(true)
    expect(wrapper.findComponent({ name: 'SourceScanReview' }).exists()).toBe(false)
    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(wrapper.text()).not.toContain('Apply policy & start scan')
    vi.mocked(policies.previewPolicy).mockResolvedValueOnce({ ...preview, token: 'retry-token' })
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    await flushPromises()
    expect(policies.publishPolicy).toHaveBeenLastCalledWith(42, 2, 'retry-token', false)
    expect(wrapper.emitted('saved')).toEqual([[source, 'overview']])
  })
  it('explains a pending publication and returns to the overview only after it succeeds', async () => {
    let finish!: (value: PolicyRead) => void
    vi.mocked(policies.publishPolicy).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = setup()
    await advance(wrapper)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    await flushPromises()
    const publishing = wrapper.findAll('button').find((button) => button.text() === 'Publishing…')!
    expect(publishing.attributes('disabled')).toBeDefined()
    expect(wrapper.get('.scan-context[role="status"]').text()).toContain(
      'Existing Assets update during the next metadata scan',
    )
    expect(wrapper.emitted('saved')).toBeUndefined()
    finish({ ...draft, status: 'published' })
    await flushPromises()
    expect(wrapper.emitted('saved')).toEqual([[source, 'overview']])
    expect(wrapper.find('.scan-context[role="status"]').exists()).toBe(false)
  })
  it('does not silently review a shared draft changed after the local batch', async () => {
    const wrapper = setup()
    await advance(wrapper)
    vi.mocked(policies.listPolicies).mockResolvedValue([{ ...draft, revision: 3 }, published])
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('The shared draft changed.')
    expect(wrapper.findAll('button').some((button) => button.text() === 'Reload draft')).toBe(true)
    expect(policies.previewPolicy).not.toHaveBeenCalled()
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).props('record').revision).toBe(
      draft.revision,
    )
  })
  it('does not fetch a preview after leaving during mapping preparation', async () => {
    // The mapping save may finish, but no subsequent policy reads belong to this editor.
    let finish!: (ready: boolean) => void
    prepareReview.mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = setup()
    await advance(wrapper)
    vi.mocked(policies.listPolicies).mockClear()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    expect(prepareReview).toHaveBeenCalledOnce()
    wrapper.unmount()
    finish(true)
    await flushPromises()
    expect(policies.listPolicies).not.toHaveBeenCalled()
    expect(policies.previewPolicy).not.toHaveBeenCalled()
    expect(policies.publishPolicy).not.toHaveBeenCalled()
  })

  it('does not publish when saving the local mapping batch fails', async () => {
    prepareReview.mockResolvedValueOnce(false)
    const wrapper = setup()
    await advance(wrapper)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    await flushPromises()
    expect(policies.previewPolicy).not.toHaveBeenCalled()
    expect(policies.publishPolicy).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(true)
  })
  it('keeps preview failures visible without publishing or leaving the mappings', async () => {
    vi.mocked(policies.previewPolicy).mockRejectedValueOnce(new Error('Policy preview unavailable'))
    const wrapper = setup()
    await advance(wrapper)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Policy preview unavailable')
    expect(policies.publishPolicy).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(wrapper.findComponent({ name: 'SourceCatalogWorklist' }).isVisible()).toBe(true)
  })
  it('does not publish a preview with blocking validation', async () => {
    vi.mocked(policies.previewPolicy).mockResolvedValueOnce({
      ...preview,
      validation: [{ code: 'invalid_policy', message: 'Invalid policy', blocking: true }],
    })
    const wrapper = setup()
    await advance(wrapper)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Publish')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('validation errors')
    expect(policies.publishPolicy).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toBeUndefined()
  })
})
