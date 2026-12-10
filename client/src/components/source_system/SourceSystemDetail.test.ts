import { setAnonymousVisitor } from '../../services/accessState'
import profileFixtures from '../../testFixtures/connectorProfiles.json'
import allProfiles from '../../testFixtures/allConnectorProfiles.json'
import type { ConnectorConfiguration } from '../../services/generated/connector_configuration'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceSystemDetail from './SourceSystemDetail.vue'
import { streamSourceScanProgress, queueSourceScan } from '../../services/sourceScanProgress'
import type { ScanProgressRead } from '../../services/generated/scan_progress_read'
vi.mock('../../services/sourceScanProgress', () => ({
  streamSourceScanProgress: vi.fn(),
  queueSourceScan: vi.fn(),
}))
import { groupWorkspace } from '../../services/sourceFilterGroups'
import { listPolicies, publishedSourceRules } from '../../services/sourceScanPolicies'
import * as api from '../../services/sourceSystems'
import { getEffectiveCapabilities } from '../../services/authorization'
import { getUserIdentities } from '../../services/auth'
import { getSourceLineage } from '../../services/sourceLineage'
import * as sodaApi from '../../services/sodaMappings'
vi.mock('../../services/sodaMappings', () => ({
  getSodaDatasources: vi.fn(),
  getSodaCatalogMapping: vi.fn(),
  getSodaUnityTargets: vi.fn(),
}))
import type { SourceSystemDetailRead } from '../../services/generated/source_system_detail_read'
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read'

// Source administrators can open group creation and inspect the platform policy independently.
vi.mock('../../services/sourceFilterGroups', async (original) => ({
  ...(await original<typeof import('../../services/sourceFilterGroups')>()),
  ensureConnectionFilterGroup: vi.fn(),
  groupWorkspace: vi.fn(async () => ({
    groups: [],
    can_create: true,
    can_view_platform_policy: true,
    delegated_catalogs: 0,
    inclusion_rules: [],
    boundary_conflicts: 0,
  })),
}))
vi.mock('../../services/sourceScanPolicies', () => ({
  listPolicies: vi.fn(),
  publishedSourceRules: vi.fn(),
}))
vi.mock('../../services/sourceLineage', () => ({ getSourceLineage: vi.fn() }))
vi.mock('../../services/authorization', () => ({
  getEffectiveCapabilities: vi.fn(async () => ({ resource_type: 'source_system', edit: true })),
}))

vi.mock('../../services/domains', () => ({ listDomains: vi.fn(async () => []) }))
vi.mock('../../services/applicationDomains', () => ({
  listApplicationDomains: vi.fn(async () => []),
}))

vi.mock('../../services/auth', async (original) => ({
  ...(await original<typeof import('../../services/auth')>()),
  getUserIdentities: vi.fn(),
}))

vi.mock('../../services/sourceSystems', async (original) => ({
  ...(await original<typeof import('../../services/sourceSystems')>()),
  getSourceSystemManagementOptions: vi.fn(async () => ({
    can_create: true,
    allow_no_application_domain: true,
    application_domains: [],
  })),
  getSourceSystem: vi.fn(),
  getSourceSystemOverview: vi.fn(),
  getSourceRelationshipCount: vi.fn(),
  syncSourceSystem: vi.fn(),
  getSourceConnection: vi.fn(),
  getSourceSchedule: vi.fn(),
  listSourceContainers: vi.fn(),
  testSourceConnection: vi.fn(),
  updateSourceSystem: vi.fn(),
  getSourceSyncRun: vi.fn(),
}))
const system: SourceSystemDetailRead = {
  id: 1,
  name: 'Marketplace Database',
  code: 'marketplace_db',
  source_type: 'mysql',
  connector_configuration: profileFixtures[0] as ConnectorConfiguration,
  environment: 'Development',
  description: 'Local metadata',
  external_url: null,
  application_owner_id: null,
  is_active: true,
  asset_count: 45,
  created_at: '',
  updated_at: '',
  connection_configured: true,
  credentials_configured: true,
  connection_health: 'untested',
  last_connection_test_at: null,
  sync_status: null,
  latest_sync_run: null,
  last_successful_sync_at: null,
  next_scheduled_sync_at: '2026-10-16T12:00:00',
  asset_counts: { database: 1, schema: 0, table: 12, view: 2, column: 30 },
  relationship_count: 44,
}
const run: SourceSystemSyncRunRead = {
  id: 5,
  source_system_id: 1,
  trigger_type: 'manual',
  status: 'queued',
  scope_json: null,
  started_at: null,
  completed_at: null,
  heartbeat_at: null,
  created_at: '',
  updated_at: '',
  assets_discovered: 0,
  assets_created: 0,
  assets_updated: 0,
  assets_unchanged: 0,
  relationships_created: 0,
  attributes_updated: 0,
  assets_marked_missing: 0,
  databases_discovered: 0,
  schemas_discovered: 0,
  tables_discovered: 0,
  views_discovered: 0,
  columns_discovered: 0,
  error_code: null,
  error_message: null,
}
const wrappers: ReturnType<typeof mount>[] = []
it('shows Soda scan statistics and keeps protected configuration in Settings', async () => {
  vi.mocked(api.getSourceSystem).mockResolvedValueOnce({
    ...system,
    name: 'Soda Data Cloud',
    source_type: 'soda',
    connector_configuration: profileFixtures.find(
      (profile) => profile.code === 'soda',
    ) as ConnectorConfiguration,
  })
  const wrapper = detail()
  await flushPromises()
  expect(wrapper.text()).toContain('Soda Data Cloud')
  expect(wrapper.text()).toContain('New checks over time')
  expect(wrapper.text()).not.toContain('Scan metadata')
  expect(wrapper.text()).not.toContain('Automatic scanning')
  expect(wrapper.text()).not.toContain('Filter Groups')
  expect(api.getSourceSystemOverview).toHaveBeenCalledWith(1, 30)
  expect(wrapper.get('.source-header-buttons .save-button').text()).toBe('Scan quality')
  expect(wrapper.get('.source-header-buttons .save-button').attributes('disabled')).toBeDefined()
  await wrapper.setProps({ activeTab: 'settings' })
  await flushPromises()
  expect(wrapper.text()).toContain('Configured (stored securely)')
})

function detail() {
  const wrapper = mount(SourceSystemDetail, {
    props: { systemId: 1 },
    global: {
      stubs: {
        SourceScanProgressDialog: true,
        SourceDatabaseBrowser: true,
        SourceAssetBrowser: true,
        SourceSystemRecords: true,
        SourceOperationHistory: true,
        SourceAssetDetails: true,
        SourceSystemForm: true,
        SourceSystemSetup: true,
        SourceMarketplaceCatalogs: true,
        SourceReconciliation: true,
      },
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.mocked(sodaApi.getSodaCatalogMapping).mockResolvedValue({
    revision: '1',
    targets: [],
    datasource_ids: ['selected-id', 'missing-id'],
    results: [
      {
        id: 'selected-id',
        name: 'bnkfrtdldev',
        label: 'Bank catalog',
        catalog_asset_id: 5920,
        catalog_name: 'Bank catalog',
        target_connection_name: 'Unity Catalog',
        mapping_status: 'mapped',
      },
      {
        id: 'missing-id',
        name: 'Unmatched source',
        label: 'No catalog mapped',
        catalog_asset_id: null,
        mapping_status: 'not_mapped',
      },
    ],
  })
  vi.mocked(sodaApi.getSodaDatasources).mockResolvedValue([
    { id: 'selected-id', name: 'bnkfrtdldev', label: 'bnkfrtdl-dev', catalog_asset_id: 5920 },
    { id: 'unselected-id', name: 'unused', label: 'Unused datasource' },
  ])
  vi.mocked(sodaApi.getSodaUnityTargets).mockResolvedValue([
    { id: 12, name: 'Unity Catalog', available_catalogs: 1 },
  ])
  vi.mocked(api.getSourceRelationshipCount).mockResolvedValue({ count: 44, status: 'available' })
  vi.mocked(getSourceLineage).mockResolvedValue({
    import_lineage: true,
    provider: 'native',
    fixture: null,
    capability: { supported: true, reason: 'Native metadata lineage' },
  })
  vi.mocked(streamSourceScanProgress).mockImplementation(() => new Promise<void>(() => {}))
  vi.mocked(getUserIdentities).mockResolvedValue([
    {
      id: 7,
      username: 'alex',
      firstname: 'Alex',
      lastname: 'Owner',
    },
  ])
  vi.mocked(api.getSourceSystemOverview).mockResolvedValue({
    days: 30,
    period_started_at: '2026-10-16T00:00:00Z',
    as_of: '2026-11-15T00:00:00Z',
    scans_total: 0,
    scans_succeeded: 0,
    scans_partial: 0,
    assets_created: 0,
    chart_scans: [],
    recent_scans: [],
    latest_completed_scan: null,
    last_successful_scan: null,
  })
  vi.mocked(api.getSourceSystem).mockResolvedValue(system)
  vi.mocked(api.getSourceConnection).mockResolvedValue({
    id: 1,
    source_system_id: 1,
    connector_type: 'mysql',
    host: 'db.internal',
    port: 3306,
    database_name: 'analytics',
    username: 'reader',
    credentials_configured: true,
    connection_options_json: null,
    ssl_mode: 'verify_identity',
    is_enabled: true,
    credential_version: 1,
    last_connection_test_at: null,
    last_connection_test_status: null,
    last_connection_test_message: null,
    created_at: '',
    updated_at: '',
  })
  vi.mocked(api.getSourceSchedule).mockResolvedValue(null)
  vi.mocked(api.listSourceContainers).mockResolvedValue([])
})
afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers.length = 0
  vi.resetAllMocks()
  vi.useRealTimers()
})
describe('Source system detail', () => {
  it('shows saved mapping links and actions without contacting Soda', async () => {
    vi.mocked(api.getSourceSystem).mockResolvedValueOnce({
      ...system,
      source_type: 'soda',
      connector_configuration: profileFixtures.find(
        (profile) => profile.code === 'soda',
      ) as ConnectorConfiguration,
    })
    const saved = await api.getSourceConnection(1)
    vi.mocked(api.getSourceConnection).mockResolvedValue({
      ...saved!,
      connector_type: 'soda',
      host: 'cloud.soda.io',
      port: 443,
      connection_options_json: {
        target_connections: [{ source_system_id: 12, selected_catalog_ids: [5920] }],
        datasource_ids: ['selected-id', 'missing-id'],
        catalog_asset_ids: { 'selected-id': 5920 },
      },
    })
    const wrapper = detail()
    await flushPromises()
    expect(
      wrapper
        .get('.source-tabs')
        .findAll('a')
        .map((button) => button.text().replace(/\s+/g, ' ')),
    ).toEqual(['Overview', 'Catalog mapping', 'Scan history', 'Settings'])
    expect(sodaApi.getSodaDatasources).not.toHaveBeenCalled()
    await wrapper.get('.source-tabs').findAll('a')[1].trigger('click')
    expect(wrapper.emitted('navigate')?.[0]).toEqual([
      'admin/technical-metadata/source-systems/1/catalog-mapping',
    ])
    await wrapper.setProps({ activeTab: 'catalog-mapping' })
    await flushPromises()
    expect(wrapper.text()).toContain('Bank catalog')
    expect(wrapper.text()).toContain('bnkfrtdldev')
    expect(wrapper.get('td[title="selected-id"]').text()).toBe('bnkfrtdldev')
    expect(wrapper.text()).not.toContain('selected-id')
    expect(wrapper.findAll('th').map((cell) => cell.text())).not.toContain('Datasource UUID')
    expect(wrapper.text()).toContain('Unity Catalog')
    expect(wrapper.get('td[title="missing-id"]').text()).toBe('Unmatched source')
    expect(
      wrapper.findAll('button').filter((button) => button.text() === 'Preview import'),
    ).toHaveLength(1)
    expect(wrapper.text()).toContain('1 mapped · 1 not included in scans')
    expect(wrapper.text()).not.toContain('future scans')
    expect(wrapper.text()).not.toContain('Unused catalog')
    expect(wrapper.get('a[href="#assets/5920"]').text()).toBe('Bank catalog')
    expect(wrapper.findAll('tbody a')).toHaveLength(1)
    expect(
      wrapper
        .findAll('tbody tr:first-child td')
        .slice(0, 4)
        .map((cell) => cell.text()),
    ).toEqual(['bnkfrtdldev', 'Unity Catalog', 'Bank catalog', 'Mapped'])
    expect(wrapper.get('tbody tr:last-child .marketplace-status-badge').text()).toBe('Not mapped')
    expect(sodaApi.getSodaCatalogMapping).toHaveBeenCalledWith(1)
    expect(sodaApi.getSodaDatasources).not.toHaveBeenCalled()
    vi.mocked(queueSourceScan).mockResolvedValue({ ...run, job_kind: 'quality' })
    await wrapper.get('.source-header-buttons .save-button').trigger('click')
    await flushPromises()
    expect(queueSourceScan).toHaveBeenCalledWith(1, {
      'Idempotency-Key': expect.any(String),
    })
    expect(streamSourceScanProgress).toHaveBeenCalledTimes(1)
  })
  it('shows an empty Soda selection without requesting remote metadata', async () => {
    vi.mocked(api.getSourceSystem).mockResolvedValueOnce({
      ...system,
      source_type: 'soda',
      connector_configuration: profileFixtures.find(
        (profile) => profile.code === 'soda',
      ) as ConnectorConfiguration,
    })
    const wrapper = detail()
    vi.mocked(sodaApi.getSodaCatalogMapping).mockResolvedValueOnce({
      revision: '1',
      targets: [],
      datasource_ids: [],
      results: [],
    })
    await wrapper.setProps({ activeTab: 'catalog-mapping' })
    await flushPromises()
    expect(wrapper.text()).toContain('No catalog mapping configured.')
    expect(sodaApi.getSodaDatasources).not.toHaveBeenCalled()
  })
  it.each(['overview', 'history', 'settings', 'edit'])(
    'uses the shared detail header and integrated breadcrumb on %s',
    async (activeTab) => {
      // Every source section keeps the same identity tracks and page-level breadcrumb.
      const wrapper = detail()
      await wrapper.setProps({ activeTab })
      await flushPromises()
      const hero = wrapper.get('.entity-hero--bleed')
      expect(hero.findAll('[aria-label="Breadcrumb"]')).toHaveLength(1)
      expect(hero.get('.app-breadcrumb').attributes('data-breadcrumb-placement')).toBe('integrated')
      expect(
        hero
          .get('.app-breadcrumb')
          .get('a[href="#admin/technical-metadata/source-systems"]')
          .text(),
      ).toBe('Source systems')
      expect(hero.get('.app-breadcrumb [aria-current="page"]').text()).toBe(system.name)

      const header = hero.get('.marketplace-page-header')
      expect(header.classes()).toContain('domains-hero--with-leading')
      expect(header.find('.marketplace-page-header__leading .entity-hero-icon').exists()).toBe(true)
      expect(header.get('.domains-hero__copy .page-header__title').text()).toBe(
        activeTab === 'edit' ? `Edit ${system.name}` : system.name,
      )
      expect(header.find('.source-detail-heading').exists()).toBe(false)
      expect(header.find('.marketplace-page-header__action-group').exists()).toBe(true)
    },
  )

  it.each(['overview', 'history', 'filter-groups'])(
    'keeps the scan action in the same secondary style on %s',
    async (activeTab) => {
      // Scanning retains the same visual weight while users move between source sections.
      const wrapper = detail()
      await wrapper.setProps({ activeTab })
      await flushPromises()
      const scan = wrapper.get('.source-header-buttons .save-button')
      expect(scan.text()).toBe('Scan metadata')
      expect(scan.classes()).toContain('button')
      expect(scan.classes()).not.toContain('button-primary')
    },
  )

  it('aligns mapping group actions while retaining policy navigation and group creation', async () => {
    // Administrators get equal-weight controls for the platform policy and a new delegation.
    // Creation needs an available published inclusion, not administrator capability alone.
    vi.mocked(groupWorkspace).mockResolvedValueOnce({
      groups: [],
      can_create: true,
      can_view_platform_policy: true,
      delegated_catalogs: 0,
      boundary_conflicts: 0,
      inclusion_rules: [
        {
          key: '10000000-0000-4000-8000-000000000001',
          name: 'Banking inclusion',
          rules: [
            {
              name: 'Banking inclusion',
              kind: 'catalog',
              match: 'glob',
              pattern: 'banking_*',
              action: 'include',
            },
          ],
          domain_kind: 'unassigned',
          domain_id: null,
          domain_name: 'Unassigned',
          connected_group_id: null,
        },
      ],
    })
    const wrapper = detail()
    await wrapper.setProps({ activeTab: 'filter-groups' })
    await flushPromises()
    const actions = wrapper.findAll('.mg-heading .mg-toolbar button')
    expect(actions.map((button) => button.text().replace(/\s+/g, ' '))).toEqual([
      'View Mapping rules',
      'Create Filter Group',
    ])
    expect(actions.every((button) => button.classes().includes('button-secondary'))).toBe(true)
    expect(actions[0].classes()).toContain('secondary-button')
    expect(actions[1].classes()).toContain('save-button')
    expect(actions[1].classes()).not.toContain('button-primary')
    vi.mocked(publishedSourceRules).mockResolvedValue({ policy_id: null, version: null, rules: [] })
    await actions[0].trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog[aria-labelledby]').text()).toContain('Source-level rules')
    expect(wrapper.emitted('navigate')).toBeUndefined()
    await wrapper.get('button[aria-label="Close Source-level rules"]').trigger('click')
    await actions[1].trigger('click')
    expect(wrapper.get('form[aria-label="Filter Group form"]').isVisible()).toBe(true)
  })

  it('summarizes saved settings and opens each read-only detail panel', async () => {
    const stored = await api.getSourceConnection(1)
    vi.mocked(api.getSourceConnection).mockResolvedValue({
      ...stored!,
      connection_options_json: {
        connect_timeout: 23,
        charset: 'utf8mb4',
        verify_server_certificate: false,
      },
    })
    vi.mocked(api.getSourceSchedule).mockResolvedValue({
      id: 2,
      source_system_id: 1,
      is_enabled: false,
      interval_minutes: 90,
      cron_expression: null,
      timezone: 'Europe/Amsterdam',
      next_run_at: null,
      last_enqueued_at: null,
      created_at: '',
      updated_at: '',
    })
    const wrapper = detail()
    await wrapper.setProps({ activeTab: 'settings' })
    await flushPromises()
    // Full settings stay out of view until their own summary action is opened.
    for (const [title, values] of [
      ['General information', ['Shared data ownership']],
      ['Connection', ['db.internal', 'reader', '23', 'utf8mb4', 'Verify server certificateNo']],
      ['Automatic scanning', ['90 minutes', 'Europe/Amsterdam']],
    ] as const) {
      const button = wrapper.get(`button[aria-label="View details for ${title}"]`)
      expect(wrapper.find('dialog[open]').exists()).toBe(false)
      await button.trigger('click')
      const dialog = wrapper.get('dialog[open]')
      expect(dialog.get('h2').text()).toBe(title)
      for (const value of values) expect(dialog.text()).toContain(value)
      expect(dialog.findAll('input, select, textarea, [contenteditable="true"]')).toHaveLength(0)
      await dialog.get('button[aria-label="Close details"]').trigger('click')
    }
    expect(wrapper.get('[aria-labelledby="source-settings-lineage"]').text()).toContain(
      'Native metadata lineage',
    )
  })
  it('uses the saved PostgreSQL schema selection and registered option labels', async () => {
    const stored = await api.getSourceConnection(1)
    vi.mocked(api.getSourceSystem).mockResolvedValue({
      ...system,
      source_type: 'postgresql',
      connector_configuration: allProfiles.find(
        (profile) => profile.code === 'postgresql',
      ) as ConnectorConfiguration,
    })
    vi.mocked(api.getSourceConnection).mockResolvedValue({
      ...stored!,
      connector_type: 'postgresql',
      connection_options_json: {
        schemas: ['CamelCase', 'reporting'],
        include_view_definitions: false,
      },
    })
    const wrapper = detail()
    await wrapper.setProps({ activeTab: 'settings' })
    await flushPromises()
    const options = wrapper.get('[aria-labelledby="source-settings-options"]')
    expect(options.text()).toContain('Schemas (optional)CamelCase, reporting')
    expect(options.text()).toContain('Collect view definitionsNo')
    expect(options.text()).not.toContain('Character set')
  })
  it('distinguishes unconfigured settings from disabled configurations and retries lineage reads', async () => {
    vi.mocked(api.getSourceConnection).mockResolvedValue(null)
    vi.mocked(getSourceLineage).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = detail()
    await flushPromises()
    await wrapper.setProps({ activeTab: 'settings' })
    await flushPromises()
    expect(wrapper.text()).toContain('Connection is not configured.')
    expect(wrapper.text()).toContain('Automatic scanning is not configured.')
    const section = wrapper.get('[aria-labelledby="source-settings-lineage"]')
    expect(section.text()).toContain('Unable to load lineage settings')
    await section.get('button').trigger('click')
    await flushPromises()
    expect(section.text()).toContain('Native metadata lineage')
  })
  it('does not request protected configuration for readers without source management rights', async () => {
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'source_system',
      edit: false,
    })
    const wrapper = detail()
    await wrapper.setProps({ activeTab: 'settings' })
    await flushPromises()
    expect(
      wrapper.get('button[aria-label="View details for General information"]').isVisible(),
    ).toBe(true)
    expect(wrapper.text()).toContain('only available to administrators')
    expect(api.getSourceConnection).not.toHaveBeenCalled()
    expect(getSourceLineage).not.toHaveBeenCalled()
    expect(wrapper.find('button[aria-label="View details for Connection"]').exists()).toBe(false)
  })
  it.each([true, false])(
    'gates the existing Filter Groups tab by source membership (%s)',
    async (allowed) => {
      vi.mocked(getEffectiveCapabilities).mockResolvedValue({
        resource_type: 'source_system',
        edit: false,
        access_filter_groups: allowed,
      })
      vi.mocked(api.getSourceSystem).mockResolvedValue({
        ...system,
        connector_configuration: profileFixtures[1] as ConnectorConfiguration,
      })
      const wrapper = detail()
      await flushPromises()
      const navigation = wrapper.get('nav[aria-label="Source system sections"]')
      expect(navigation.text().includes('Filter Groups')).toBe(allowed)
      await wrapper.setProps({ activeTab: 'filter-groups' })
      await flushPromises()
      expect(wrapper.find('.mg-workspace').exists()).toBe(allowed)
      if (!allowed)
        expect(wrapper.text()).toContain('You do not have permission to access Filter Groups')
      expect(api.getSourceConnection).not.toHaveBeenCalled()
    },
  )
  it.each(['unity_catalog', 'databricks_unity_catalog', 'mysql', 'manual'])(
    'limits Mapping Catalogs to Unity Catalog sources (%s)',
    async (sourceType) => {
      // Other connector types cannot expose or mount the catalog-specific editor via a guessed URL.
      vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, source_type: sourceType })
      const wrapper = detail()
      await flushPromises()
      const allowed = ['unity_catalog', 'databricks_unity_catalog'].includes(sourceType)
      expect(
        wrapper.get('nav[aria-label="Source system sections"]').text().includes('Mapping Catalogs'),
      ).toBe(allowed)
      await wrapper.setProps({ activeTab: 'mapping-catalogs' })
      await flushPromises()
      const setup = wrapper.findComponent({ name: 'SourceSystemSetup' })
      expect(setup.exists()).toBe(allowed)
      if (allowed) expect(setup.props('mappingOnly')).toBe(true)
    },
  )
  it.each([true, false])(
    'keeps Marketplace catalogs and Reconciliation administrator-only alongside Filter Groups (%s)',
    async (administrator) => {
      vi.mocked(getEffectiveCapabilities).mockResolvedValue({
        resource_type: 'source_system',
        edit: administrator,
        access_filter_groups: true,
      })
      vi.mocked(api.getSourceSystem).mockResolvedValue({
        ...system,
        source_type: 'unity_catalog',
        connector_configuration: profileFixtures[1] as ConnectorConfiguration,
      })
      const wrapper = detail()
      await flushPromises()
      const navigation = wrapper.get('nav[aria-label="Source system sections"]')
      expect(navigation.text()).toContain('Filter Groups')
      expect(navigation.text().includes('Marketplace catalogs')).toBe(administrator)
      expect(navigation.text().includes('Reconciliation')).toBe(administrator)
      expect(navigation.text().includes('Mapping Catalogs')).toBe(administrator)
      if (administrator) {
        const labels = navigation.findAll('a').map((link) => link.text())
        expect(labels.indexOf('Mapping Catalogs')).toBeLessThan(labels.indexOf('Filter Groups'))
      }
      await wrapper.setProps({ activeTab: 'mapping-catalogs' })
      await flushPromises()
      expect(wrapper.findComponent({ name: 'SourceSystemSetup' }).exists()).toBe(administrator)
      await wrapper.setProps({ activeTab: 'filter-groups' })
      await flushPromises()
      expect(wrapper.find('.mg-workspace').exists()).toBe(true)
      await wrapper.setProps({ activeTab: 'marketplace-catalogs' })
      await flushPromises()
      expect(wrapper.findComponent({ name: 'SourceMarketplaceCatalogs' }).exists()).toBe(
        administrator,
      )
      await wrapper.setProps({ activeTab: 'reconciliation' })
      await flushPromises()
      expect(wrapper.findComponent({ name: 'SourceReconciliation' }).exists()).toBe(administrator)
      expect(wrapper.text()).not.toContain('You do not have permission to access Filter Groups')
    },
  )
  it('opens a reloadable edit route and replaces navigation with the aligned edit banner', async () => {
    const wrapper = detail()
    await flushPromises()
    await wrapper.setProps({ activeTab: 'settings' })
    await wrapper.get('.source-card-heading button').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'admin/technical-metadata/source-systems/1/edit',
    ])
    await wrapper.setProps({ activeTab: 'edit' })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Edit Marketplace Database')
    expect(wrapper.find('.source-tabs').exists()).toBe(false)
    expect(wrapper.find('.metadata-editor__header').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'SourceSystemSetup' }).props('guidedEdit')).toBe(true)
  })
  it('returns published mappings to the overview while ordinary setup saves return to settings', async () => {
    const wrapper = detail()
    await wrapper.setProps({ activeTab: 'edit' })
    await flushPromises()
    const setup = wrapper.findComponent({ name: 'SourceSystemSetup' })
    setup.vm.$emit('saved', system, 'overview')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'admin/technical-metadata/source-systems/1',
    ])
    setup.vm.$emit('saved', system)
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'admin/technical-metadata/source-systems/1/settings',
    ])
  })
  it('tests an explicitly anonymous Unity connection without a stored credential', async () => {
    // Local REST discovery must remain testable when authentication intentionally uses no secret.
    const connection = await api.getSourceConnection(1)
    vi.mocked(api.getSourceSystem).mockResolvedValue({
      ...system,
      source_type: 'unity_catalog',
      connector_configuration: profileFixtures[1] as ConnectorConfiguration,
      credentials_configured: false,
    })
    vi.mocked(api.getSourceConnection).mockResolvedValue({
      ...connection!,
      connector_type: 'unity_catalog',
      credentials_configured: false,
      connection_options_json: { authentication: 'none' },
    })
    vi.mocked(api.testSourceConnection).mockResolvedValue({
      success: true,
      checked_at: '',
      server_version: null,
      latency_ms: 10,
    })
    const wrapper = detail()
    await flushPromises()
    const button = wrapper.findAll('button').find((item) => item.text() === 'Test connection')!
    expect(button.attributes('disabled')).toBeUndefined()
    await button.trigger('click')
    await flushPromises()
    expect(api.testSourceConnection).toHaveBeenCalledWith(1)
    expect(wrapper.text()).toContain('Connection successful')
    await wrapper.setProps({ activeTab: 'settings' })
    await flushPromises()
    await wrapper.get('button[aria-label="View details for Connection"]').trigger('click')
    const settings = wrapper.get('dialog[open]')
    expect(settings.text()).toContain('CredentialsNot required')
    expect(settings.text()).not.toContain('Username')
    expect(settings.text()).not.toContain('Database name')
  })
  it('reloads the active published version rather than presenting a newer draft as active', async () => {
    // The persisted Source pointer remains authoritative when an editor also has a working draft.
    const published = {
      id: 25,
      source_system_id: 1,
      version: 4,
      revision: 1,
      status: 'published' as const,
      default_scan_action: 'exclude' as const,
      unmatched_domain_action: 'unassigned' as const,
      scope_rules: [],
      domain_rules: [],
      author_id: null,
      created_at: '',
      updated_at: '',
      published_at: '',
    }
    vi.mocked(listPolicies).mockResolvedValue([
      { ...published, id: 26, version: 5, status: 'draft' },
      published,
    ])
    vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, active_scan_policy_id: 25 })
    const wrapper = detail()
    await flushPromises()
    await wrapper.setProps({ activeTab: 'settings' })
    await flushPromises()
    expect(wrapper.get('[aria-label="Published scan policy"]').text()).toContain(
      'Version 4 · Published',
    )
    expect(wrapper.get('[aria-label="Published scan policy"]').text()).not.toContain('Version 5')
  })
  it('shows the application owner in the compact About card', async () => {
    vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, application_owner_id: 7 })
    const wrapper = detail()
    await flushPromises()
    const properties = wrapper.get('.source-info-card .source-properties')
    expect(
      properties
        .findAll('dt')
        .map((item) => item.text())
        .slice(-2),
    ).toEqual(['Application owner', 'Environment'])
    const values = properties.findAll('dd')
    expect(values[values.length - 2]?.text()).toBe('Alex Owner')
  })
  it('shows unassigned ownership without fetching users', async () => {
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.get('.source-info-card').text()).toContain('Not assigned')
    expect(getUserIdentities).not.toHaveBeenCalled()
  })
  it('shows owner loading failures and allows retry', async () => {
    vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, application_owner_id: 7 })
    vi.mocked(getUserIdentities).mockRejectedValueOnce(new Error('unavailable'))
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.get('.source-info-card [role="alert"]').text()).toBe(
      'Unable to load application owner.',
    )
    await wrapper.get('.source-info-card .source-system-type-toggle').trigger('click')
    await flushPromises()
    expect(wrapper.get('.source-info-card').text()).toContain('Alex Owner')
  })
  it('renders real properties, generic database icon, aggregate tabs and safe credentials', async () => {
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe(system.name)
    expect(wrapper.get('.source-composition').text()).toContain('Tables12')
    expect(wrapper.get('.source-composition').text()).toContain('Views2')
    expect(wrapper.get('.source-health').text()).toContain('Not tested')
    expect(wrapper.find('input[type="password"]').exists()).toBe(false)
    expect(wrapper.find('img').exists()).toBe(false)
    expect(
      wrapper.get('nav[aria-label="Source system sections"]').text().replace(/\s+/g, ' '),
    ).toContain('Columns 30')
    expect(wrapper.text()).not.toContain('encrypted_password')
  })
  it.each(['unity_catalog', 'databricks_unity_catalog'])(
    'consolidates %s hierarchy navigation under Data Assets',
    async (sourceType) => {
      vi.mocked(api.getSourceSystem).mockResolvedValue({
        ...system,
        source_type: sourceType,
        connector_configuration: profileFixtures[1] as ConnectorConfiguration,
        asset_counts: { catalog: 2, database: 0, schema: 3, table: 25, view: 0, column: 324 },
      })
      vi.mocked(api.listSourceContainers).mockResolvedValue([
        { id: 11, name: 'bronze_crm', asset_type_code: 'schema' },
        { id: 12, name: 'silver_crm', asset_type_code: 'schema' },
        { id: 13, name: 'gold_marketing', asset_type_code: 'schema' },
      ])
      const wrapper = detail()
      await flushPromises()
      expect(
        wrapper.get('nav[aria-label="Source system sections"]').text().replace(/\s+/g, ' '),
      ).toContain('Data Assets')
      const navigation = wrapper.get('nav[aria-label="Source system sections"]')
      const filterGroups = navigation
        .findAll('a')
        .find((button) => button.text() === 'Filter Groups')!
      await filterGroups.trigger('click')
      expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
        'admin/technical-metadata/source-systems/1/filter-groups',
      ])
      expect(
        navigation
          .findAll('a')
          .map((button) => button.text().replace(/\s+/g, ' '))
          .slice(0, 3),
      ).toEqual(['Overview', 'Data Assets', 'Scan history'])
      expect(navigation.findAll('a').map((link) => link.attributes('href'))).not.toEqual(
        expect.arrayContaining([
          '#admin/technical-metadata/source-systems/1/databases',
          '#admin/technical-metadata/source-systems/1/tables',
          '#admin/technical-metadata/source-systems/1/columns',
          '#admin/technical-metadata/source-systems/1/relationships',
        ]),
      )
      await navigation.findAll('a')[1].trigger('click')
      expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
        'admin/technical-metadata/source-systems/1/catalogs',
      ])
      expect(wrapper.get('.source-composition').text()).toContain('Schemas')
      expect(wrapper.get('.source-composition').text()).toContain('Catalogs2')
      await wrapper.setProps({ activeTab: 'databases' })
      await flushPromises()
      expect(wrapper.findComponent({ name: 'SourceDatabaseBrowser' }).props('containerType')).toBe(
        'schema',
      )
    },
  )
  it.each([
    ['succeeded', 'Test passed'],
    ['failed', 'Test failed'],
    ['untested', 'Not tested'],
    ['not_configured', 'Not configured'],
  ] as const)('renders %s health truthfully', async (health, label) => {
    vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, connection_health: health })
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.get('.source-health').text()).toContain(label)
  })
  it('navigates tabs through the existing hash routing contract', async () => {
    const wrapper = detail()
    await flushPromises()
    // Source sections use the shared page navigation band rather than a surrounding content card.
    expect(wrapper.get('.source-detail-shell').classes()).not.toContain('source-card')
    expect(wrapper.find('.source-detail-shell .marketplace-page-navigation').exists()).toBe(true)
    await wrapper.get('nav[aria-label="Source system sections"] a:nth-child(3)').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([
      ['admin/technical-metadata/source-systems/1/tables'],
    ])
    await wrapper.setProps({ activeTab: 'columns' })
    expect(wrapper.get('h2').text()).toBe('Columns')
    await wrapper.setProps({ activeTab: 'settings' })
    expect(wrapper.text()).toContain('reader')
    expect(wrapper.text()).toContain('Configured')
  })
  it('keeps final card structure visible during initial load', () => {
    vi.mocked(api.getSourceSystem).mockReturnValue(new Promise(() => {}))
    const wrapper = detail()
    expect(wrapper.findAll('.source-skeleton')).toHaveLength(2)
    expect(wrapper.find('.source-detail-shell').exists()).toBe(true)
  })
  it('keeps only the header scan action for a source without discovered assets', async () => {
    // The header remains the entry point even before the first metadata scan.
    vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, asset_count: 0 })
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.find('.source-first-scan').exists()).toBe(false)
    expect(
      wrapper.findAll('button').filter((button) => button.text() === 'Scan metadata'),
    ).toHaveLength(1)
    expect(wrapper.get('.source-header-buttons .save-button').text()).toBe('Scan metadata')
  })
  it('disables scanning and shows the banner for synthetic sources without a connection', async () => {
    vi.mocked(api.getSourceSystem).mockResolvedValue({
      ...system,
      source_type: 'manual',
      description: 'Synthetic demo inventory',
      connector_configuration: null,
      connection_configured: false,
      credentials_configured: false,
      connection_health: 'not_configured',
    })
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.get('[aria-label="Synthetic data source"]').text()).toContain(
      "Demo metadata can't be scanned.",
    )
    const scan = wrapper.get('.source-header-buttons .save-button')
    expect(scan.text()).toBe('Scan metadata')
    expect(scan.attributes('disabled')).toBeDefined()
    await scan.trigger('click')
    expect(queueSourceScan).not.toHaveBeenCalled()
  })
  it('tests saved credentials once and refreshes actual health/version', async () => {
    let resolve!: (value: Awaited<ReturnType<typeof api.testSourceConnection>>) => void
    vi.mocked(api.testSourceConnection).mockReturnValue(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = detail()
    await flushPromises()
    await wrapper.get('.source-header-buttons .secondary-button').trigger('click')
    expect(wrapper.text()).toContain('Testing connection...')
    await wrapper.get('.source-header-buttons .secondary-button').trigger('click')
    expect(api.testSourceConnection).toHaveBeenCalledTimes(1)
    resolve({ success: true, checked_at: '', server_version: '8.0.46', latency_ms: 15 })
    await flushPromises()
    expect(wrapper.text()).toContain('Connection successful')
    expect(wrapper.text()).toContain('8.0.46')
  })
  it('sanitizes failed tests and API exceptions', async () => {
    vi.mocked(api.testSourceConnection).mockRejectedValue(new Error('private-driver-password'))
    const wrapper = detail()
    await flushPromises()
    await wrapper.get('.source-header-buttons .secondary-button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Connection test unavailable')
    expect(wrapper.text()).not.toContain('private-driver-password')
  })
  it('opens progress immediately and reopens the same accepted run without another start', async () => {
    // Closing is a display decision; worker observation and the run identity remain intact.
    vi.mocked(queueSourceScan).mockResolvedValue(run)
    const wrapper = detail()
    await flushPromises()
    await wrapper.get('.source-header-buttons .save-button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.source-header-buttons .save-button').text()).toBe('In Progress')
    expect(
      wrapper.get('.source-header-buttons .save-button').attributes('disabled'),
    ).toBeUndefined()
    const dialog = wrapper.findComponent({ name: 'SourceScanProgressDialog' })
    expect(dialog.props('open')).toBe(true)
    dialog.vm.$emit('close')
    await flushPromises()
    expect(dialog.props('open')).toBe(false)
    const signal = vi.mocked(streamSourceScanProgress).mock.calls[0][3]
    expect(signal.aborted).toBe(false)
    await wrapper.get('.source-header-buttons .save-button').trigger('click')
    expect(queueSourceScan).toHaveBeenCalledTimes(1)
    expect(streamSourceScanProgress).toHaveBeenCalledTimes(1)
    expect(dialog.props('run').id).toBe(run.id)
  })
  it('refreshes after a terminal update and retains the final dialog summary', async () => {
    vi.mocked(queueSourceScan).mockResolvedValue(run)
    const wrapper = detail()
    await flushPromises()
    await wrapper.get('.source-header-buttons .save-button').trigger('click')
    await flushPromises()
    const onProgress = vi.mocked(streamSourceScanProgress).mock.calls[0][2]
    const final: ScanProgressRead = {
      run_id: run.id,
      source_system_id: 1,
      sequence: 3,
      activities: [],
      phase: 'completed',
      status: 'succeeded',
      assets_discovered: 4,
      assets_created: 1,
      assets_updated: 0,
      assets_unchanged: 3,
      relationships_created: 0,
      assets_marked_missing: 0,
      error_code: null,
      error_message: null,
    }
    onProgress(final)
    await flushPromises()
    expect(wrapper.text()).toContain('Metadata scan completed successfully')
    expect(wrapper.get('.source-header-buttons .save-button').text()).toBe('Scan metadata')
    expect(wrapper.findComponent({ name: 'SourceScanProgressDialog' }).props('progress')).toEqual(
      final,
    )
    expect(wrapper.findComponent({ name: 'SourceScanProgressDialog' }).props('open')).toBe(true)
    expect(api.getSourceSystem).toHaveBeenCalledTimes(2)
  })
  it('recovers active runs silently, monitors beyond two minutes and releases streams on unmount', async () => {
    vi.useFakeTimers()
    vi.mocked(api.getSourceSystem).mockResolvedValue({
      ...system,
      sync_status: 'running',
      latest_sync_run: { ...run, status: 'running' },
    })
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SourceScanProgressDialog' }).props('open')).toBe(false)
    expect(wrapper.get('.source-header-buttons .save-button').text()).toBe('In Progress')
    const signal = vi.mocked(streamSourceScanProgress).mock.calls[0][3]
    await vi.advanceTimersByTimeAsync(180000)
    expect(signal.aborted).toBe(false)
    expect(queueSourceScan).not.toHaveBeenCalled()
    wrapper.unmount()
    expect(signal.aborted).toBe(true)
  })
  it('renders sanitized test failure results', async () => {
    vi.mocked(api.testSourceConnection).mockResolvedValue({
      success: false,
      checked_at: '',
      sanitized_message: 'untrusted detail',
    })
    const wrapper = detail()
    await flushPromises()
    await wrapper.get('.source-header-buttons .secondary-button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Connection failed. Check the saved connection settings.')
    expect(wrapper.text()).not.toContain('untrusted detail')
  })
  it('reports enqueue failures without exposing response details', async () => {
    vi.mocked(queueSourceScan).mockRejectedValue(new Error('private-error'))
    const wrapper = detail()
    await flushPromises()
    await wrapper.get('.save-button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Unable to queue a scan')
    expect(wrapper.text()).not.toContain('private-error')
  })
  it.each([
    ['none', true],
    ['bearer', false],
  ] as const)(
    'allows credential-free Unity scans only for explicit %s authentication',
    async (authentication, allowed) => {
      // Connector authentication readiness must agree with the server while retaining normal source authority.
      const stored = await api.getSourceConnection(1)
      if (!stored) throw new Error('Connection fixture is required')
      vi.mocked(api.getSourceConnection).mockResolvedValue({
        ...stored,
        connector_type: 'unity_catalog',
        credentials_configured: false,
        connection_options_json: { protocol: 'http', authentication },
      })
      vi.mocked(api.getSourceSystem).mockResolvedValue({
        ...system,
        source_type: 'unity_catalog',
        connector_configuration: profileFixtures[1] as ConnectorConfiguration,
        credentials_configured: false,
      })
      const wrapper = detail()
      await flushPromises()
      expect(
        wrapper.get('.source-header-buttons .save-button').attributes('disabled') === undefined,
      ).toBe(allowed)
    },
  )
  it.each([{ credentials_configured: false }, { is_active: false }] as const)(
    'prevents duplicate or unavailable scans: %s',
    async (overrides) => {
      vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, ...overrides })
      const wrapper = detail()
      await flushPromises()
      expect(
        wrapper.get('.source-header-buttons .save-button').attributes('disabled'),
      ).toBeDefined()
    },
  )
  it('offers a safe retry for read failures', async () => {
    vi.mocked(api.getSourceSystem).mockRejectedValueOnce(new Error('private-error'))
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.text()).toContain('Unable to load source system')
    expect(wrapper.text()).not.toContain('private-error')
    await wrapper.get('.source-error button').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe(system.name)
  })
})

// A missing association has a deliberate enterprise meaning, including older API fixtures.
describe('source-system scope display', () => {
  it.each([undefined, null])(
    'shows shared data ownership for legacy or null domains (%s)',
    async (data_domain_id) => {
      // Shared sources explain where to assign ownership without claiming the assets already have Domains.
      vi.mocked(api.getSourceSystem).mockResolvedValue({
        ...system,
        data_domain_id,
        data_domain_name: null,
      })
      const wrapper = detail()
      await flushPromises()
      expect(wrapper.get('.source-properties').text()).toContain('Shared data ownership')
      expect(wrapper.get('.source-domain-guidance').text()).toContain(
        'catalog mappings or individual asset assignments',
      )
      await wrapper.setProps({ activeTab: 'settings' })
      await flushPromises()
      await wrapper
        .get('button[aria-label="View details for General information"]')
        .trigger('click')
      const settings = wrapper.get('dialog[open]')
      expect(settings.text()).toContain('Shared data ownership')
      expect(settings.text()).toContain('catalog mappings or individual asset assignments')
    },
  )
  it('names and links the associated data domain', async () => {
    // Domain-specific systems show business context without changing source-system ownership.
    vi.mocked(api.getSourceSystem).mockResolvedValue({
      ...system,
      data_domain_id: 8,
      data_domain_name: 'Customer',
    })
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.get('.source-properties').text()).toContain('Customer')
    expect(wrapper.get('a[href="#domains/8"]').text()).toBe('Customer')
    expect(wrapper.get('.source-properties').text()).not.toContain('Shared data ownership')
  })
})

// Legacy responses and explicit removals use the same clear absence label.
describe('application domain display', () => {
  it.each([undefined, null])(
    'shows No Application Domain for %s',
    async (application_domain_id) => {
      // Missing application context has no effect on Data Domain sharing semantics.
      vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, application_domain_id })
      const wrapper = detail()
      await flushPromises()
      expect(wrapper.text()).toContain('No Application Domain')
    },
  )
  it('names and links the selected application domain independently of Data Domain', async () => {
    // Readers can inspect application context without implying new governance permissions.
    vi.mocked(api.getSourceSystem).mockResolvedValue({
      ...system,
      application_domain_id: 9,
      application_domain_name: 'Policy Administration',
      data_domain_id: 8,
      data_domain_name: 'Customer',
    })
    const wrapper = detail()
    await flushPromises()
    expect(wrapper.get('a[href="#application-domains/9"]').text()).toBe('Policy Administration')
    expect(wrapper.get('a[href="#domains/8"]').text()).toBe('Customer')
  })
})

it('hides editing and disables connection actions outside the owned branch', async () => {
  // Readable catalogue metadata must not expose management actions without source authority.
  vi.mocked(getEffectiveCapabilities).mockResolvedValueOnce({
    resource_type: 'source_system',
    edit: false,
  })
  const wrapper = detail()
  await flushPromises()
  expect(wrapper.find('button[aria-label="Edit source system"]').exists()).toBe(false)
  expect(wrapper.findAll('button').find((button) => button.text() === 'Edit')).toBeUndefined()
  expect(
    wrapper.findAll('button').find((button) => button.text().includes('Test connection')),
  ).toBeUndefined()
})

it('allows owners to edit only descriptions and start saved scans without loading configuration', async () => {
  // Operational ownership must never expose connection settings or the setup editor.
  vi.mocked(queueSourceScan).mockResolvedValue(run)
  vi.mocked(getEffectiveCapabilities).mockResolvedValue({
    resource_type: 'source_system',
    edit: false,
    scan: true,
    edit_description: true,
  })
  vi.mocked(api.updateSourceSystem).mockResolvedValue({
    ...system,
    description: 'Updated description',
  })
  const wrapper = detail()
  await flushPromises()
  expect(api.getSourceConnection).not.toHaveBeenCalled()
  expect(api.getSourceSchedule).not.toHaveBeenCalled()
  expect(wrapper.text()).not.toContain('Test connection')
  expect(wrapper.text()).not.toContain('Settings')
  const edit = wrapper.findAll('button').find((button) => button.text() === 'Edit description')
  expect(edit).toBeDefined()
  await edit!.trigger('click')
  await wrapper.get('#source-description').setValue('Updated description')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.updateSourceSystem).toHaveBeenCalledWith(1, { description: 'Updated description' })
  const scan = wrapper.findAll('button').find((button) => button.text().includes('Scan metadata'))
  expect(scan!.attributes('disabled')).toBeUndefined()
  await scan!.trigger('click')
  await flushPromises()
  expect(queueSourceScan).toHaveBeenCalledWith(1, { 'Idempotency-Key': expect.any(String) })
  expect(wrapper.findComponent({ name: 'SourceScanProgressDialog' }).props('run')).toEqual(run)
})

it('keeps source identity usable when optional relationship counting fails', async () => {
  vi.mocked(api.getSourceSystem).mockResolvedValue({ ...system, relationship_count: null })
  vi.mocked(api.getSourceRelationshipCount).mockRejectedValue(new Error('Unavailable'))
  const wrapper = mount(SourceSystemDetail, { props: { systemId: 1 } })
  await flushPromises()
  expect(wrapper.text()).toContain('Marketplace Database')
  expect(wrapper.text()).toContain('Unavailable')
  expect(wrapper.find('[aria-label="Retry relationship count"]').exists()).toBe(true)
  vi.mocked(api.getSourceRelationshipCount).mockResolvedValue({ count: 44, status: 'available' })
  await wrapper
    .findAll('button')
    .find((button) => button.attributes('aria-label') === 'Retry relationship count')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.find('[aria-label="Retry relationship count"]').exists()).toBe(false)
})

it('keeps an older active scan visible after the newest queued request is cancelled', async () => {
  vi.mocked(api.getSourceSystem).mockResolvedValue({
    ...system,
    latest_sync_run: { ...run, id: 8, status: 'cancelled' },
    active_sync_run: { ...run, id: 7, status: 'running' },
  })
  const wrapper = detail()
  await flushPromises()
  expect(wrapper.get('.source-header-buttons .save-button').text()).toBe('In Progress')
  expect(wrapper.text()).toContain('Queue another scan')
  const calls = vi.mocked(streamSourceScanProgress).mock.calls
  expect(calls[calls.length - 1]?.[1]).toBe(7)
})

it('shows only catalogue and scan-history tabs to anonymous readers', async () => {
  // Guest readers can inspect registered metadata without settings, relationships or scan controls.
  setAnonymousVisitor(true)
  vi.mocked(getEffectiveCapabilities).mockResolvedValue({ resource_type: 'source_system' })
  vi.mocked(api.getSourceSystem).mockResolvedValue({
    ...system,
    source_type: 'unity_catalog',
    connector_configuration: allProfiles.find(
      (profile) => profile.code === 'unity_catalog',
    ) as ConnectorConfiguration,
    asset_counts: { ...system.asset_counts, catalog: 1, schema: 1 },
  })
  const wrapper = detail()
  try {
    await flushPromises()
    expect(
      wrapper.findAll('.source-tabs a').map((tab) =>
        tab
          .text()
          .replace(/[0-9,]/g, '')
          .trim(),
      ),
    ).toEqual(['Overview', 'Data Assets', 'Scan history'])
    expect(api.getSourceConnection).not.toHaveBeenCalled()
    expect(wrapper.find('button[aria-label="Scan metadata"]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    setAnonymousVisitor(false)
  }
})

it('uses protected operation history only for authorized source operators', async () => {
  // Anonymous browsing keeps the existing public projection and never mounts the protected history.
  const wrapper = detail()
  await flushPromises()
  await wrapper.setProps({ activeTab: 'history' })
  expect(wrapper.findComponent({ name: 'SourceOperationHistory' }).exists()).toBe(true)
  setAnonymousVisitor(true)
  await flushPromises()
  expect(wrapper.findComponent({ name: 'SourceOperationHistory' }).exists()).toBe(false)
  expect(wrapper.findComponent({ name: 'SourceSystemRecords' }).exists()).toBe(true)
  setAnonymousVisitor(false)
})

it('retains the page and latency notification after testing the saved connection', async () => {
  // Testing connectivity updates connection evidence without reloading Asset inventory or hiding the hero.
  vi.mocked(api.testSourceConnection).mockResolvedValue({
    success: true,
    checked_at: '2026-11-28T20:00:00Z',
    latency_ms: 42.4,
    sanitized_message: 'Connection succeeded',
  })
  const wrapper = detail()
  await flushPromises()
  const reads = vi.mocked(api.getSourceSystem).mock.calls.length
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Test connection')!
    .trigger('click')
  await flushPromises()
  expect(api.getSourceSystem).toHaveBeenCalledTimes(reads)
  expect(wrapper.get('.source-notice').text()).toContain('Connection successful · 42 ms')
  expect(wrapper.get('.source-detail-page').attributes('aria-busy')).toBe('false')
})

it.each(['unity_catalog', 'databricks_unity_catalog'])(
  'uses connection ownership instead of Mapping Catalogs for %s',
  async (sourceType) => {
    // Domain-owned connections keep their filtering and deployment destinations, with no mapping editor.
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'source_system',
      edit: true,
      access_filter_groups: true,
    })
    vi.mocked(api.getSourceSystem).mockResolvedValue({
      ...system,
      source_type: sourceType,
      data_domain_id: 7,
      data_domain_name: 'Banking',
      connector_configuration: profileFixtures[1] as ConnectorConfiguration,
    })
    const wrapper = detail()
    await flushPromises()
    const navigation = wrapper.get('nav[aria-label="Source system sections"]')
    expect(navigation.text()).not.toContain('Mapping Catalogs')
    expect(navigation.text()).toContain('Filter Groups')
    expect(navigation.text()).toContain('Marketplace catalogs')
    await wrapper.setProps({ activeTab: 'mapping-catalogs' })
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SourceSystemSetup' }).exists()).toBe(false)
    expect(wrapper.text()).toContain('shared data ownership')
  },
)
