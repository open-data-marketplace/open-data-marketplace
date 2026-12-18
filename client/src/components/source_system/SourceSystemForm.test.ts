import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceSystemForm from './SourceSystemForm.vue'
import allProfileFixtures from '../../testFixtures/allConnectorProfiles.json'
import profileFixtures from '../../testFixtures/connectorProfiles.json'
import type { ConnectorConfiguration } from '../../services/generated/connector_configuration'
const connectorProfiles = profileFixtures as ConnectorConfiguration[]
import SourceLineageOptions from './SourceLineageOptions.vue'
import {
  getLineageCapability,
  getSourceLineage,
  setSourceLineage,
} from '../../services/sourceLineage'
import { chooseSelectOption } from '../../testUtils'
import * as api from '../../services/sourceSystems'
import { listApplicationDomains } from '../../services/applicationDomains'
import { listDomains } from '../../services/domains'
import { ApiError, getUserIdentities } from '../../services/auth'
import { createPolicy } from '../../services/sourceScanPolicies'
import { hasUnsavedChanges } from '../../composables/useUnsavedChanges'

vi.mock('../../services/sourceScanPolicies', async (original) => ({
  ...(await original<typeof import('../../services/sourceScanPolicies')>()),
  createPolicy: vi.fn(async () => ({})),
}))

vi.mock('../../services/sourceLineage', () => ({
  getSourceLineage: vi.fn(async () => ({
    import_lineage: false,
    provider: 'native',
    fixture: null,
    capability: { supported: false, fixture_available: true, reason: 'Native unavailable' },
  })),
  setSourceLineage: vi.fn(async () => ({})),
  getLineageCapability: vi.fn(async () => ({
    supported: false,
    fixture_available: true,
    reason: 'Native unavailable',
  })),
}))
vi.mock('../../services/domains', () => ({ listDomains: vi.fn(async () => []) }))
vi.mock('../../services/applicationDomains', () => ({
  listApplicationDomains: vi.fn(async () => []),
}))

vi.mock('../../services/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/auth')>()),
  getUserIdentities: vi.fn(),
  searchUserOwnerOptions: vi.fn(async () => ({
    items: [{ id: 7, display_name: 'Alex Owner', email: 'owner@example.com' }],
    total: 1,
  })),
}))

vi.mock('../../services/sourceSystems', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/sourceSystems')>()),
  getSourceSystemManagementOptions: vi.fn(async () => ({
    can_create: true,
    allow_no_application_domain: true,
    application_domains: await listApplicationDomains(),
  })),
  testDraftConnection: vi.fn(),
  checkSourceSystemCode: vi.fn(),
  createSourceSystem: vi.fn(),
  updateSourceSystem: vi.fn(),
  setSourceConnection: vi.fn(),
  setSourceSchedule: vi.fn(),
}))
const success = {
  success: true,
  checked_at: '2026-10-15T12:00:00',
  server_version: '8.0.46',
  latency_ms: 12,
}
const system = {
  id: 42,
  code: 'marketplace_db',
  name: 'Marketplace Database',
  source_type: 'mysql',
  environment: 'development',
  description: null,
  external_url: null,
  application_owner_id: null,
  is_active: true,
  asset_count: 0,
  created_at: '',
  updated_at: '',
}
const wrappers: ReturnType<typeof mount>[] = []
function form(profiles = connectorProfiles) {
  const wrapper = mount(SourceSystemForm, {
    props: { connectorConfigurations: profiles, system: null, sourceTypes: [] },
  })
  wrappers.push(wrapper)
  return wrapper
}
async function populate(wrapper: ReturnType<typeof form>, host = 'db.internal') {
  await wrapper.get('#source-system-name').setValue('Marketplace Database')
  await wrapper.get('#source-system-code').setValue('marketplace_db')
  await chooseSelectOption(wrapper, 'source-system-type', 'MySQL')
  await wrapper.get('#source-connection-host').setValue(host)
  await wrapper.get('#source-connection-username').setValue('metadata_reader')
  await wrapper.get('#source-connection-password').setValue('synthetic-only-password')
}
async function tested(wrapper: ReturnType<typeof form>) {
  await populate(wrapper)
  await wrapper.get('.source-test button').trigger('click')
  await flushPromises()
}
beforeEach(() => {
  vi.mocked(getUserIdentities).mockResolvedValue([
    {
      id: 7,
      username: 'owner',
      firstname: 'Alex',
      lastname: 'Owner',
    },
  ])
  vi.mocked(api.checkSourceSystemCode).mockImplementation(async (code) => ({
    code,
    available: true,
  }))
  vi.mocked(api.testDraftConnection).mockResolvedValue(success)
  vi.mocked(api.createSourceSystem).mockResolvedValue(system)
  vi.mocked(api.updateSourceSystem).mockResolvedValue(system)
  vi.mocked(api.setSourceConnection).mockResolvedValue({
    id: 1,
    source_system_id: system.id,
    connector_type: 'mysql',
    host: 'db.internal',
    port: 3306,
    database_name: null,
    username: 'metadata_reader',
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
  vi.mocked(api.setSourceSchedule).mockResolvedValue({
    id: 1,
    source_system_id: system.id,
    is_enabled: true,
    interval_minutes: 1440,
    next_run_at: '2026-10-16T12:00:00',
    last_enqueued_at: null,
    created_at: '',
    updated_at: '',
  })
})
afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers.length = 0
  vi.clearAllMocks()
  document.body.innerHTML = ''
  vi.useRealTimers()
})

describe('guided source registration', () => {
  it('lists source types alphabetically by display name', async () => {
    // Include Manual in the same order as the server-provided connector choices.
    const wrapper = guidedForm()
    await wrapper.setProps({
      connectorConfigurations: allProfileFixtures as ConnectorConfiguration[],
    })
    await flushPromises()
    await wrapper.get('#source-system-type').trigger('click')
    await flushPromises()

    const listbox = document.getElementById('source-system-type-listbox')!
    expect(
      Array.from(listbox.querySelectorAll('.app-select__option-label'), (option) =>
        option.textContent?.trim(),
      ),
    ).toEqual([
      'DuckDB (Quack)',
      'Manual',
      'MariaDB',
      'MongoDB',
      'MySQL',
      'Oracle',
      'PostgreSQL',
      'SQL Server / Azure SQL',
      'Unity Catalog (REST)',
    ])
  })

  it('tests and saves Soda credentials without creating scan, lineage or mapping configuration', async () => {
    const sodaSource = { ...system, source_type: 'soda', name: 'Soda Data Cloud' }
    vi.mocked(api.createSourceSystem).mockResolvedValueOnce(sodaSource)
    const savedTest = vi
      .spyOn(api, 'testSourceConnection')
      .mockRejectedValueOnce(new ApiError('Connection test unavailable', 503))
      .mockResolvedValueOnce(success)
    const wrapper = form()
    await flushPromises()
    await wrapper.get('#source-system-name').setValue('Soda Data Cloud')
    await wrapper.get('#source-system-code').setValue('soda_cloud')
    await chooseSelectOption(wrapper, 'source-system-type', 'Soda Data Cloud')
    await wrapper.get('#source-connection-host').setValue('cloud.soda.io')
    await wrapper.get('#source-connection-password').setValue('synthetic-secret')
    expect(wrapper.get('.source-test button').attributes('disabled')).toBeDefined()
    await wrapper.get('#source-connection-username').setValue('synthetic-id')
    expect(wrapper.get('label[for="source-connection-username"]').text()).toContain('API Key ID')
    expect(wrapper.get('label[for="source-connection-password"]').text()).toContain(
      'API Key Secret',
    )
    expect(wrapper.find('#source-connection-database').exists()).toBe(false)
    expect(wrapper.find('#soda-mapping-target').exists()).toBe(false)
    expect(wrapper.get('#source-scan-title').text()).toBe('Automatic scanning')
    expect(
      wrapper.get('[aria-labelledby="source-scan-title"] input[type="checkbox"]').element,
    ).toHaveProperty('checked', false)
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'soda',
        host: 'cloud.soda.io',
        port: 443,
        username: 'synthetic-id',
        password: 'synthetic-secret',
      }),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.setSourceConnection).toHaveBeenCalledWith(
      sodaSource.id,
      expect.objectContaining({ username: 'synthetic-id', password: 'synthetic-secret' }),
    )
    expect(vi.mocked(api.setSourceConnection).mock.calls[0][1]).not.toHaveProperty(
      'connection_options_json',
    )
    expect(savedTest).toHaveBeenCalledWith(sodaSource.id)
    expect(wrapper.text()).toContain('Connection settings were saved')
    expect(wrapper.emitted('saved')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(savedTest).toHaveBeenCalledTimes(2)
    expect(api.setSourceConnection).toHaveBeenCalledTimes(1)
    savedTest.mockRestore()
    expect(api.setSourceSchedule).not.toHaveBeenCalled()
    expect(setSourceLineage).not.toHaveBeenCalled()
    expect(createPolicy).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toBeTruthy()
  })

  it.each([false, true])(
    'retains saved Soda credentials and requires both fields for legacy replacement (%s)',
    async (legacy) => {
      const scheduleSpy = vi.spyOn(api, 'getSourceSchedule').mockResolvedValueOnce(null)
      const connectionSpy = vi.spyOn(api, 'getSourceConnection').mockResolvedValueOnce({
        id: 1,
        source_system_id: system.id,
        connector_type: 'soda',
        host: 'cloud.soda.io',
        port: 443,
        database_name: null,
        username: legacy ? 'token' : 'synthetic-id',
        credentials_configured: true,
        connection_options_json: {
          target_connections: [{ source_system_id: 12, selected_catalog_ids: [5920] }],
          datasource_ids: ['d23f917d-db34-4ef9-9f1d-c3291a9144bb'],
        },
        ssl_mode: null,
        is_enabled: true,
        credential_version: 1,
        last_connection_test_at: null,
        last_connection_test_status: null,
        last_connection_test_message: null,
        created_at: '',
        updated_at: '',
      })
      const savedTestSpy = vi.spyOn(api, 'testSourceConnection').mockResolvedValue(success)
      const wrapper = mount(SourceSystemForm, {
        props: {
          system: { ...system, source_type: 'soda' },
          sourceTypes: [],
          connectorConfigurations: connectorProfiles,
          guided: true,
          workflow: true,
          initialScreen: 'connection',
        },
      })
      wrappers.push(wrapper)
      await flushPromises()
      expect(scheduleSpy).toHaveBeenCalledWith(system.id)
      expect(wrapper.get('#source-connection-username').element).toHaveProperty(
        'value',
        legacy ? '' : 'synthetic-id',
      )
      expect(wrapper.get('#source-connection-password').element).toHaveProperty('value', '')
      expect(wrapper.find('#soda-mapping-target').exists()).toBe(false)
      await wrapper.get('.source-test button').trigger('click')
      await flushPromises()
      expect(savedTestSpy).toHaveBeenCalledWith(system.id)
      await wrapper.get('#source-connection-username').setValue('replacement-id')
      if (legacy) {
        expect(wrapper.get('.source-test button').attributes('disabled')).toBeDefined()
        await wrapper.get('#source-connection-password').setValue('replacement-secret')
        await wrapper.get('.source-test button').trigger('click')
        await flushPromises()
        expect(api.testDraftConnection).toHaveBeenCalledWith(
          expect.objectContaining({ username: 'replacement-id', password: 'replacement-secret' }),
        )
      }
      expect(wrapper.get('.source-test button').attributes('disabled')).toBeUndefined()
      connectionSpy.mockRestore()
      savedTestSpy.mockRestore()
    },
  )

  it.each([false, true])(
    'prefills guided editing and preserves stored credentials (changed: %s)',
    async (changed) => {
      const connectionSpy = vi.spyOn(api, 'getSourceConnection').mockResolvedValueOnce({
        id: 1,
        source_system_id: system.id,
        connector_type: 'mysql',
        host: 'db.internal',
        port: 3306,
        database_name: 'analytics',
        username: 'metadata_reader',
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
      const scheduleSpy = vi.spyOn(api, 'getSourceSchedule').mockResolvedValueOnce(null)
      const testSpy = vi.spyOn(api, 'testSourceDraftConnection').mockResolvedValueOnce(success)
      const savedTestSpy = vi
        .spyOn(api, 'testSourceConnection')
        .mockResolvedValueOnce({ ...success, success: false })
        .mockResolvedValueOnce(success)
      const saveSpy = vi.spyOn(api, 'saveSourceSetup').mockResolvedValueOnce(system)
      const wrapper = mount(SourceSystemForm, {
        props: {
          system: { ...system, environment: 'Development', asset_count: 12 },
          sourceTypes: [],
          connectorConfigurations: connectorProfiles,
          guided: true,
          workflow: true,
        },
      })
      wrappers.push(wrapper)
      await flushPromises()
      expect(wrapper.get('#source-system-name').element).toHaveProperty('value', system.name)
      expect(wrapper.get('#source-system-code').attributes('disabled')).toBeDefined()
      expect(wrapper.get('#source-system-type').attributes('disabled')).toBeDefined()
      expect(wrapper.get('#source-system-environment').text()).toContain('Development')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(saveSpy).not.toHaveBeenCalled()
      expect(wrapper.get('#source-connection-host').element).toHaveProperty('value', 'db.internal')
      expect(wrapper.get('#source-connection-username').element).toHaveProperty(
        'value',
        'metadata_reader',
      )
      expect(wrapper.get('#source-connection-password').element).toHaveProperty('value', '')
      expect(wrapper.get('#source-connection-password').attributes('placeholder')).toBe(
        'Stored credential configured',
      )
      if (!changed) {
        await wrapper.get('.source-test button').trigger('click')
        await flushPromises()
        expect(wrapper.text()).toContain('Connection failed')
        expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
        await wrapper.get('.source-test button').trigger('click')
        await flushPromises()
      }
      if (changed) {
        await wrapper.get('#source-connection-host').setValue('new.internal')
        expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
        await wrapper.get('.source-test button').trigger('click')
        await flushPromises()
        expect(testSpy).toHaveBeenCalledWith(
          system.id,
          expect.not.objectContaining({ password: expect.anything() }),
        )
      }
      expect(wrapper.get('.save-button').attributes('disabled')).toBeUndefined()
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(saveSpy).toHaveBeenCalledWith(
        system.id,
        expect.objectContaining({
          connection: changed
            ? expect.objectContaining({ host: 'new.internal', username: 'metadata_reader' })
            : null,
          source: expect.objectContaining({ environment: 'Development' }),
        }),
      )
      if (changed) expect(saveSpy.mock.calls[0][1].connection).not.toHaveProperty('password')
      expect(wrapper.emitted('saved')).toHaveLength(1)
      connectionSpy.mockRestore()
      scheduleSpy.mockRestore()
      testSpy.mockRestore()
      savedTestSpy.mockRestore()
      saveSpy.mockRestore()
    },
  )

  function guidedForm() {
    const wrapper = mount(SourceSystemForm, {
      attachTo: document.body,
      props: {
        system: null,
        sourceTypes: [],
        connectorConfigurations: connectorProfiles,
        workflow: true,
        guided: true,
      },
    })
    wrappers.push(wrapper)
    return wrapper
  }
  async function general(wrapper: ReturnType<typeof guidedForm>, type = 'MySQL') {
    await flushPromises()
    await wrapper.get('#source-system-name').setValue('Customer Analytics')
    await wrapper.get('#source-system-code').setValue('customer_analytics')
    await chooseSelectOption(wrapper, 'source-system-type', type)
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
  }
  async function connection(wrapper: ReturnType<typeof guidedForm>, unity = false) {
    await wrapper.get('#source-connection-host').setValue('metadata.example.test')
    if (!unity) await wrapper.get('#source-connection-username').setValue('reader')
    await wrapper.get('#source-connection-password').setValue('synthetic-secret')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
  }
  async function back(wrapper: ReturnType<typeof guidedForm>) {
    await wrapper.get('.glossary-form-actions .secondary-button').trigger('click')
    await flushPromises()
  }

  it('creates MySQL only from its tested connection screen with no mapping or review', async () => {
    const wrapper = guidedForm()
    await flushPromises()
    expect(wrapper.text()).toContain("Let's start with the basics")
    expect(wrapper.find('#source-connection-host').exists()).toBe(false)
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    await general(wrapper)
    expect(api.createSourceSystem).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('MySQL connection')
    expect(wrapper.get('.save-button').text()).toContain('Create source system')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#source-connection-port').element).toHaveProperty('value', '3306')
    await connection(wrapper)
    await wrapper.get('#source-scan-interval').setValue(60)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        name: 'Customer Analytics',
        code: 'customer_analytics',
        source_type: 'mysql',
      }),
    )
    expect(api.setSourceConnection).toHaveBeenCalledWith(
      system.id,
      expect.objectContaining({ connector_type: 'mysql', host: 'metadata.example.test' }),
    )
    expect(api.setSourceSchedule).toHaveBeenCalledWith(
      system.id,
      expect.objectContaining({ interval_minutes: 60, is_enabled: true }),
    )
    expect(createPolicy).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')?.[0]?.[0]).toEqual(system)
    expect(wrapper.find('.scan-steps').exists()).toBe(false)
    expect(hasUnsavedChanges.value).toBe(false)
  })

  it('opens the ownership guidance by default and explains both domain choices', async () => {
    // Creators see the distinction between business ownership and technical operation before connecting.
    const wrapper = guidedForm()
    await flushPromises()
    expect(wrapper.get('details.source-additional').attributes('open')).toBeDefined()
    expect(wrapper.get('#source-system-data-domain').text()).toContain('Unassigned')
    expect(wrapper.text()).toContain('Business ownership')
    expect(wrapper.text()).toContain('Technical responsibility')
    expect(wrapper.get('#source-system-data-domain-helper').text()).toContain(
      'automatically assign all discovered assets',
    )
    expect(wrapper.get('.source-domain-note').text()).toContain(
      'Leave Unassigned (the default) for a shared source',
    )
    expect(wrapper.get('#source-system-application-domain-helper').text()).toContain(
      'assigning Data Engineers',
    )
    expect(wrapper.get('#source-system-data-domain').attributes('aria-describedby')).toContain(
      'source-system-data-domain-helper',
    )
  })

  it('preserves environment and additional information when returning from the connector', async () => {
    vi.mocked(getUserIdentities).mockResolvedValueOnce([])
    const wrapper = guidedForm()
    await flushPromises()
    expect(wrapper.get('details.source-additional').attributes('open')).toBeDefined()
    await chooseSelectOption(wrapper, 'source-system-environment', 'Acceptance')
    await wrapper.get('#source-system-description').setValue('Customer reporting platform')
    await chooseSelectOption(wrapper, 'source-system-application-owner', 'Alex Owner')
    await general(wrapper)
    await back(wrapper)
    expect(wrapper.get('details.source-additional').attributes('open')).toBeDefined()
    expect(wrapper.get('#source-system-environment').text()).toContain('Acceptance')
    expect(wrapper.get('#source-system-application-owner').text()).toContain('Alex Owner')
    expect(wrapper.get('#source-system-description').element).toHaveProperty(
      'value',
      'Customer reporting platform',
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await connection(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({
        environment: 'acceptance',
        description: 'Customer reporting platform',
        application_owner_id: 7,
      }),
    )
  })

  it('explains required owner domain assignment when additional information is collapsed', async () => {
    vi.mocked(api.getSourceSystemManagementOptions).mockResolvedValueOnce({
      can_create: true,
      allow_no_application_domain: false,
      application_domains: [
        { id: 9, name: 'Policy Administration' },
        { id: 10, name: 'Claims Applications' },
      ],
    })
    const wrapper = guidedForm()
    wrapper.get<HTMLDetailsElement>('details.source-additional').element.open = false
    await wrapper.get('details.source-additional').trigger('toggle')
    await general(wrapper)
    expect(wrapper.text()).toContain(
      'Select an Application Domain in Additional information to continue.',
    )
    expect(wrapper.get('details.source-additional').attributes('open')).toBeUndefined()
    expect(wrapper.find('#source-connection-host').exists()).toBe(false)
    await chooseSelectOption(wrapper, 'source-system-application-domain', 'Claims Applications')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('MySQL connection')
    expect(api.createSourceSystem).not.toHaveBeenCalled()
  })

  // Both variants put connection verification before optional scan configuration.
  function expectCompactUnityConnection(wrapper: ReturnType<typeof guidedForm>) {
    const endpoint = wrapper.get('.source-host-row')
    expect(endpoint.find('#source-option-protocol').exists()).toBe(true)
    const scanAll = wrapper.get('#unity-scan-all-catalogs')
    expect(scanAll.attributes('aria-describedby')).toBe('unity-scan-scope-help')
    expect(wrapper.get('#unity-scan-scope-help').text()).toContain('published mapping')
    expect(wrapper.text()).not.toContain('Catalog Scanning Scope')
    const tester = wrapper.get('.source-test').element
    const options = wrapper.get('.unity-options').element
    expect(tester.compareDocumentPosition(options) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  }

  it('consolidates Unity step-two settings, retains navigation state and maps existing payloads', async () => {
    const wrapper = guidedForm()
    await general(wrapper, 'Unity Catalog (REST)')
    expectCompactUnityConnection(wrapper)
    const panel = wrapper.get('.unity-options')
    for (const selector of [
      '#source-request-rate',
      '#source-option-include_view_definitions',
      '#source-option-include_volumes',
      '#unity-import-lineage',
      '#unity-automatic-scans',
      '#source-scan-interval',
    ]) {
      expect(panel.findAll(selector)).toHaveLength(1)
      expect(wrapper.findAll(selector)).toHaveLength(1)
    }
    expect(wrapper.text()).not.toContain('Scan settings')
    expect(wrapper.text()).not.toContain('Optional lineage collection')
    await wrapper.get('#source-request-rate').setValue(25)
    await wrapper.get('#source-option-include_view_definitions').setValue(true)
    await wrapper.get('#source-option-include_volumes').setValue(true)
    await wrapper.get('#unity-import-lineage').setValue(true)
    await wrapper.get('#source-scan-interval').setValue(120)
    expect(panel.text()).toContain('Every 2 hours')
    await wrapper.get('#unity-automatic-scans').setValue(false)
    expect(wrapper.get('#source-scan-interval').attributes('disabled')).toBeDefined()
    await wrapper.get('#unity-automatic-scans').setValue(true)
    expect(wrapper.get('#source-scan-interval').element).toHaveProperty('value', '120')
    await connection(wrapper, true)
    expect(api.testDraftConnection).toHaveBeenLastCalledWith(
      expect.objectContaining({
        connection_options_json: expect.objectContaining({
          request_starts_per_second: 25,
          include_view_definitions: true,
          include_volumes: true,
        }),
      }),
    )
    await back(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).not.toContain('Unity Catalog mapping')
    expect(wrapper.get('#source-request-rate').element).toHaveProperty('value', '25')
    expect(wrapper.get('#source-option-include_volumes').element).toHaveProperty('checked', true)
    expect(wrapper.get('#unity-import-lineage').element).toHaveProperty('checked', true)
    await wrapper.get('#source-request-rate').setValue('')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(
      vi.mocked(api.testDraftConnection).mock.lastCall?.[0].connection_options_json,
    ).not.toHaveProperty('request_starts_per_second')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.setSourceSchedule).toHaveBeenCalledWith(
      system.id,
      expect.objectContaining({ is_enabled: true, interval_minutes: 120 }),
    )
    expect(setSourceLineage).toHaveBeenCalledWith(system.id, {
      import_lineage: true,
      provider: 'native',
      fixture: null,
    })
  })

  it('loads saved Unity settings without replacing stored bearer credentials', async () => {
    const connectionSpy = vi.spyOn(api, 'getSourceConnection').mockResolvedValueOnce({
      id: 1,
      source_system_id: system.id,
      connector_type: 'unity_catalog',
      host: 'workspace.example.test',
      port: 443,
      database_name: null,
      username: '',
      ssl_mode: null,
      credentials_configured: true,
      is_enabled: true,
      credential_version: 1,
      connection_options_json: {
        protocol: 'https',
        authentication: 'bearer',
        include_view_definitions: true,
        request_starts_per_second: 8,
        scan_all_catalogs: true,
      },
      last_connection_test_at: null,
      last_connection_test_status: null,
      last_connection_test_message: null,
      created_at: '',
      updated_at: '',
    })
    const scheduleSpy = vi.spyOn(api, 'getSourceSchedule').mockResolvedValueOnce({
      id: 1,
      source_system_id: system.id,
      is_enabled: false,
      interval_minutes: 90,
      next_run_at: null,
      last_enqueued_at: null,
      created_at: '',
      updated_at: '',
    })
    vi.mocked(getSourceLineage).mockResolvedValueOnce({
      import_lineage: true,
      provider: 'native',
      fixture: null,
      capability: { supported: true, fixture_available: false, reason: 'Native supported' },
    })
    const saveSpy = vi.spyOn(api, 'saveSourceSetup').mockResolvedValueOnce(system)
    const savedTestSpy = vi.spyOn(api, 'testSourceConnection').mockResolvedValueOnce(success)
    const draftTestSpy = vi.spyOn(api, 'testSourceDraftConnection').mockResolvedValueOnce(success)
    const wrapper = mount(SourceSystemForm, {
      props: {
        system: { ...system, source_type: 'unity_catalog' },
        sourceTypes: [],
        connectorConfigurations: connectorProfiles,
        workflow: true,
        guided: true,
        initialScreen: 'connection',
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    const connectionFields = wrapper.get('.source-auth-row--unity')
    expect(
      connectionFields.findAll('button[id], input[id]').map((control) => control.attributes('id')),
    ).toEqual(['source-authentication', 'source-connection-password'])
    expect(wrapper.findAll('#source-option-protocol')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('Connector options')
    expect(wrapper.get('#source-request-rate').element).toHaveProperty('value', '8')
    expect(wrapper.get('#unity-scan-all-catalogs').element).toHaveProperty('checked', true)
    expect(wrapper.findAll('#source-option-include_view_definitions')).toHaveLength(1)
    expect(wrapper.get('#source-option-include_view_definitions').element).toHaveProperty(
      'checked',
      true,
    )
    expect(wrapper.get('#unity-import-lineage').element).toHaveProperty('checked', true)
    expect(wrapper.get('#unity-automatic-scans').element).toHaveProperty('checked', false)
    expect(wrapper.get('#source-scan-interval').element).toHaveProperty('value', '90')
    expect(wrapper.get('#source-scan-interval').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#source-connection-password').element).toHaveProperty('value', '')
    expect(wrapper.text()).toContain('Saved connection loaded')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(savedTestSpy).toHaveBeenCalledWith(system.id)
    await wrapper.get('#unity-scan-all-catalogs').setValue(false)
    await wrapper.get('#source-option-include_view_definitions').setValue(false)
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(draftTestSpy.mock.calls[0][1]).not.toHaveProperty('password')
    expect(draftTestSpy.mock.calls[0][1].connection_options_json).toHaveProperty(
      'scan_all_catalogs',
      false,
    )
    await chooseSelectOption(wrapper, 'source-option-protocol', 'HTTP (local development)')
    expect(wrapper.text()).toContain('Bearer tokens require HTTPS')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.source-test button').attributes('disabled')).toBeDefined()
    await chooseSelectOption(wrapper, 'source-option-protocol', 'HTTPS')
    draftTestSpy.mockResolvedValueOnce(success)
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(saveSpy).toHaveBeenCalledWith(
      system.id,
      expect.objectContaining({
        connection: expect.objectContaining({
          connection_options_json: expect.objectContaining({
            request_starts_per_second: 8,
            include_view_definitions: false,
            protocol: 'https',
          }),
        }),
        schedule: expect.objectContaining({ is_enabled: false, interval_minutes: 90 }),
        lineage: { import_lineage: true, provider: 'native', fixture: null },
      }),
    )
    expect(saveSpy.mock.calls[0][1].connection).not.toHaveProperty('password')
    connectionSpy.mockRestore()
    scheduleSpy.mockRestore()
    saveSpy.mockRestore()
    savedTestSpy.mockRestore()
    draftTestSpy.mockRestore()
  })

  it('keeps the existing MySQL connection and scan sections outside the Unity redesign', async () => {
    const wrapper = guidedForm()
    await general(wrapper)
    expect(wrapper.find('.unity-options').exists()).toBe(false)
    expect(wrapper.text()).toContain('Scan settings')
    expect(wrapper.text()).toContain('Enable automatic scans (requires the scheduler)')
    expect(wrapper.findAll('#source-scan-interval')).toHaveLength(1)
  })

  it.each([1, 2])(
    'discovers and preselects the first of %i native warehouses before saving',
    async (count) => {
      // Native setup shares the Unity adapter while making warehouse access required rather than optional.
      const wrapper = guidedForm()
      await wrapper.setProps({
        connectorConfigurations: connectorProfiles.map((profile) =>
          profile.code === 'unity_catalog'
            ? {
                ...profile,
                source_type_choices: [
                  { value: 'unity_catalog', label: 'Unity Catalog (REST)' },
                  { value: 'databricks_unity_catalog', label: 'Unity Catalog Databricks-native' },
                ],
              }
            : profile,
        ),
      })
      await general(wrapper, 'Unity Catalog Databricks-native')
      expectCompactUnityConnection(wrapper)
      const warehouse = wrapper.get('#unity-warehouse')
      expect(warehouse.attributes('aria-required')).toBe('true')
      expect(warehouse.element.closest('details')).toBeNull()
      expect(warehouse.element.closest('.source-connection-fields')).not.toBeNull()
      await wrapper.get('#source-connection-host').setValue('sample.cloud.databricks.com')
      await wrapper.get('#source-connection-password').setValue('synthetic-secret')
      expect(warehouse.attributes('disabled')).toBeDefined()
      expect(wrapper.get('.source-test button').attributes('disabled')).toBeUndefined()
      expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
      const warehouses = [
        { id: 'warehouse-1', name: 'Starter Warehouse', state: 'STOPPED' },
        { id: 'warehouse-2', name: 'Analytics Warehouse', state: 'RUNNING' },
      ].slice(0, count)
      vi.mocked(api.testDraftConnection).mockResolvedValueOnce({
        ...success,
        warehouses,
        selected_warehouse_id: 'warehouse-1',
      })
      await wrapper.get('.source-test button').trigger('click')
      await flushPromises()
      expect(api.testDraftConnection).toHaveBeenCalledWith(
        expect.objectContaining({
          connection_options_json: expect.objectContaining({ sql_warehouse_id: null }),
        }),
        undefined,
        'required',
      )
      expect(warehouse.text()).toContain('Starter Warehouse · warehouse-1')
      expect(warehouse.text()).toContain('stopped')
      if (count === 2) {
        // Changing warehouses invalidates the first test while keeping the discovered choices available.
        await chooseSelectOption(wrapper, 'unity-warehouse', 'Analytics Warehouse · warehouse-2')
        expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
        vi.mocked(api.testDraftConnection).mockResolvedValueOnce({
          ...success,
          warehouses,
          selected_warehouse_id: 'warehouse-2',
        })
        await wrapper.get('.source-test button').trigger('click')
        await flushPromises()
        expect(api.testDraftConnection).toHaveBeenLastCalledWith(
          expect.objectContaining({
            connection_options_json: expect.objectContaining({ sql_warehouse_id: 'warehouse-2' }),
          }),
          undefined,
          'required',
        )
      }
      expect(wrapper.get('.save-button').attributes('disabled')).toBeUndefined()
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(api.createSourceSystem).toHaveBeenCalledWith(
        expect.objectContaining({ source_type: 'databricks_unity_catalog' }),
      )
      expect(api.setSourceConnection).toHaveBeenCalledWith(
        system.id,
        expect.objectContaining({
          connector_type: 'unity_catalog',
          connection_options_json: expect.objectContaining({
            sql_enrichment_enabled: true,
            sql_warehouse_id: 'warehouse-' + count,
          }),
        }),
      )
    },
  )

  it.each(['selected', 'cleared', 'empty'])(
    'saves a Databricks REST connection with the warehouse %s',
    async (scenario) => {
      // REST metadata access is sufficient even with no visible or selected warehouse.
      const wrapper = guidedForm()
      await general(wrapper, 'Unity Catalog (REST)')
      const warehouse = wrapper.get('#unity-warehouse')
      expect(warehouse.attributes('aria-required')).toBe('false')
      expect(warehouse.attributes('disabled')).toBeDefined()
      await wrapper.get('#source-connection-host').setValue('sample.cloud.databricks.com')
      await wrapper.get('#source-connection-password').setValue('synthetic-secret')
      const available = scenario !== 'empty'
      vi.mocked(api.testDraftConnection).mockResolvedValueOnce({
        ...success,
        warehouses: available ? [{ id: 'warehouse-1', name: 'Starter', state: 'STOPPED' }] : [],
        selected_warehouse_id: available ? 'warehouse-1' : null,
      })
      await wrapper.get('.source-test button').trigger('click')
      await flushPromises()
      expect(api.testDraftConnection).toHaveBeenLastCalledWith(
        expect.objectContaining({ connector_type: 'unity_catalog' }),
        undefined,
        'optional',
      )
      expect(warehouse.text()).toContain(available ? 'Starter · warehouse-1' : 'No warehouse')
      if (scenario === 'cleared') {
        await chooseSelectOption(wrapper, 'unity-warehouse', 'No warehouse')
        expect(warehouse.text()).toContain('No warehouse')
      }
      expect(wrapper.get('.save-button').attributes('disabled')).toBeUndefined()
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(api.setSourceConnection).toHaveBeenCalledWith(
        system.id,
        expect.objectContaining({
          connector_type: 'unity_catalog',
          connection_options_json: expect.objectContaining({
            sql_warehouse_id: scenario === 'selected' ? 'warehouse-1' : null,
            import_runtime_lineage: false,
          }),
        }),
      )
      expect(api.setSourceConnection).not.toHaveBeenCalledWith(
        system.id,
        expect.objectContaining({
          connection_options_json: expect.objectContaining({ sql_enrichment_enabled: true }),
        }),
      )
    },
  )

  it('creates Unity from the tested connection without a mapping step or policy writes', async () => {
    // Catalog mappings are managed after registration through their dedicated source tab.
    const wrapper = guidedForm()
    await general(wrapper, 'Unity Catalog (REST)')
    expect(wrapper.get('.save-button').text()).toContain('Create source system')
    await connection(wrapper, true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ source_type: 'unity_catalog' }),
    )
    expect(api.setSourceConnection).toHaveBeenCalledWith(
      system.id,
      expect.objectContaining({ connector_type: 'unity_catalog', port: 443 }),
    )
    expect(wrapper.text()).not.toContain('Unity Catalog mapping')
    expect(createPolicy).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toHaveLength(1)
  })

  it('clears incompatible credentials, lineage, options and mappings when switching connector', async () => {
    const wrapper = guidedForm()
    await general(wrapper, 'Unity Catalog (REST)')
    await connection(wrapper, true)
    await chooseSelectOption(wrapper, 'source-option-protocol', 'HTTP (local development)')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    await back(wrapper)
    await chooseSelectOption(wrapper, 'source-system-type', 'MySQL')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('#source-connection-host').element).toHaveProperty('value', '')
    expect(wrapper.get('#source-connection-password').element).toHaveProperty('value', '')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    await connection(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const payload = vi.mocked(api.setSourceConnection).mock.calls[0]?.[1]
    expect(payload).toMatchObject({
      connector_type: 'mysql',
      port: 3306,
      username: 'reader',
    })
    expect(payload?.connection_options_json).not.toHaveProperty('authentication')
    expect(payload?.connection_options_json).not.toHaveProperty('protocol')
    expect(createPolicy).not.toHaveBeenCalled()
  })

  it('retains failed connection configuration and retries the same created source', async () => {
    vi.mocked(api.setSourceConnection).mockRejectedValueOnce(
      new ApiError('Connection unavailable', 422),
    )
    const wrapper = guidedForm()
    await general(wrapper, 'Unity Catalog (REST)')
    await connection(wrapper, true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Connection unavailable')
    expect(wrapper.text()).toContain('configuration is incomplete')
    expect(wrapper.emitted('saved')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledTimes(1)
    expect(api.updateSourceSystem).toHaveBeenCalledWith(system.id, expect.any(Object))
    expect(wrapper.emitted('saved')).toHaveLength(1)
  })
  it.each([
    ['dfer-er', 'Dashes are not allowed. Replace “-” with “_”.'],
    ['Dfer_er', 'Uppercase letters are not allowed. Use lowercase letters.'],
    ['1source', 'Start with a lowercase letter (a–z).'],
    ['source name', 'Spaces are not allowed. Remove them or use “_”.'],
    ['source@name', 'Special characters are not allowed. Use only a–z, 0–9 and _.'],
    ['a'.repeat(101), 'Use no more than 100 characters.'],
  ])('explains the format problem for %s without checking availability', async (code, message) => {
    // Source creators should know exactly what to fix before uniqueness can be checked.
    const wrapper = guidedForm()
    vi.mocked(api.checkSourceSystemCode).mockClear()
    await wrapper.get('#source-system-code').setValue(code)
    await flushPromises()
    expect(wrapper.get('#source-system-code-help').text()).toBe(message)
    expect(wrapper.get('#source-system-code').attributes('aria-invalid')).toBe('true')
    expect(wrapper.text()).toContain('Availability not checked until the format is valid.')
    expect(api.checkSourceSystemCode).not.toHaveBeenCalled()
    expect(wrapper.text()).not.toContain('Code is available.')
  })

  it('checks availability after the creator explicitly accepts the dash correction', async () => {
    // A corrected format is not proof of uniqueness, so keep Next blocked during the new check.
    const wrapper = guidedForm()
    await wrapper.get('#source-system-code').setValue('dfer-er')
    vi.mocked(api.checkSourceSystemCode).mockResolvedValueOnce({
      code: 'dfer_er',
      available: false,
    })
    await wrapper.get('.source-code-correction').trigger('click')
    await flushPromises()
    expect(wrapper.get('#source-system-code').element).toHaveProperty('value', 'dfer_er')
    expect(api.checkSourceSystemCode).toHaveBeenCalledWith(
      'dfer_er',
      undefined,
      expect.any(AbortSignal),
    )
    expect(wrapper.text()).toContain('This code is already used by another source system.')
    expect(wrapper.text()).toContain('Choose a different code, for example dfer_er_2.')
    expect(wrapper.text()).toContain('Format is valid.')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
  })

  it('does not offer a dash correction that would leave other format problems', async () => {
    // Never suggest a replacement that still cannot be used as a source identity.
    const wrapper = guidedForm()
    await wrapper.get('#source-system-code').setValue('Bad-source@')
    expect(wrapper.find('.source-code-correction').exists()).toBe(false)
    expect(wrapper.text()).toContain('Uppercase letters are not allowed.')
    expect(wrapper.text()).toContain('Dashes are not allowed.')
    expect(wrapper.text()).toContain('Special characters are not allowed.')
  })

  it('confirms availability and clears the previous format error in the guided form', async () => {
    // Positive feedback must refer to the currently checked source code.
    const wrapper = guidedForm()
    await wrapper.get('#source-system-code').setValue('dfer-er')
    await wrapper.get('#source-system-code').setValue('dfer_er')
    await flushPromises()
    expect(wrapper.get('#source-system-code-help').text()).toBe('Code is available.')
    expect(wrapper.get('#source-system-code').attributes('aria-invalid')).toBeUndefined()
    expect(wrapper.text()).not.toContain('Dashes are not allowed.')
    expect(wrapper.text()).toContain('Format is valid.')
  })
})

describe('Source system form contracts', () => {
  it('blocks saving a code already used by another source system', async () => {
    // A valid connection cannot make a duplicate source identity eligible for creation.
    const wrapper = form()
    await tested(wrapper)
    vi.mocked(api.checkSourceSystemCode).mockResolvedValue({
      code: 'taken_source',
      available: false,
    })
    await wrapper.get('#source-system-code').setValue('taken_source')
    await flushPromises()
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#source-system-code').attributes('aria-invalid')).toBe('true')
    expect(wrapper.text()).toContain('already used by another source system')
    await wrapper.get('form').trigger('submit')
    expect(api.createSourceSystem).not.toHaveBeenCalled()
    vi.mocked(api.checkSourceSystemCode).mockResolvedValue({
      code: 'final_available',
      available: true,
    })
    await wrapper.get('#source-system-code').setValue('final_available')
    await flushPromises()
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
  })

  it('keeps Save disabled while checking or unavailable and supports retry', async () => {
    // A late response for an older code must never allow a duplicate current code to be saved.
    const wrapper = form()
    await tested(wrapper)
    let finish: (value: { code: string; available: boolean }) => void = () => undefined
    vi.mocked(api.checkSourceSystemCode).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    await wrapper.get('#source-system-code').setValue('slow_available')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    vi.mocked(api.checkSourceSystemCode).mockResolvedValueOnce({
      code: 'taken_source',
      available: false,
    })
    await wrapper.get('#source-system-code').setValue('taken_source')
    finish({ code: 'slow_available', available: true })
    await flushPromises()
    expect(wrapper.text()).toContain('already used by another source system')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    vi.mocked(api.checkSourceSystemCode).mockRejectedValueOnce(new Error('Network unavailable'))
    await wrapper.get('#source-system-code').setValue('retry_source')
    await flushPromises()
    expect(wrapper.text()).toContain('Unable to check code availability')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry code check')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
  })

  it.each([null, system])(
    'offers Manual for new sources alongside the supported connectors',
    async (saved) => {
      // Existing connected sources keep their connector choices; new sources can also be maintained manually.
      const wrapper = mount(SourceSystemForm, {
        props: {
          ...{ connectorConfigurations: connectorProfiles },
          system: saved,
          sourceTypes: [
            { code: 'oracle', name: 'Oracle' },
            { code: 'power_bi', name: 'Power BI' },
          ],
        },
      })
      wrappers.push(wrapper)
      await flushPromises()
      await wrapper.get('#source-system-type').trigger('click')
      await flushPromises()
      expect(
        [...document.querySelectorAll('#source-system-type-listbox [role="option"]')].map(
          (option) => option.textContent?.trim(),
        ),
      ).toEqual([...(saved ? [] : ['Manual']), 'MySQL', 'Soda Data Cloud', 'Unity Catalog (REST)'])
      expect(wrapper.text()).not.toContain('Add a new source type')
    },
  )
  it('retains the existing Unity alias under the REST connector label', async () => {
    // Offering new adapters must not rewrite a saved source alias.
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: { ...system, source_type: 'databricks_unity_catalog' },
        sourceTypes: [],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('#source-system-type').text()).toContain('Unity Catalog (REST)')
    await wrapper.get('#source-system-type').trigger('click')
    await flushPromises()
    expect(document.querySelectorAll('#source-system-type-listbox [role="option"]')).toHaveLength(3)
  })
  it('uses PostgreSQL adapter metadata for defaults, schema filtering and the simple save flow', async () => {
    // The form renders declared adapter fields rather than a PostgreSQL-specific screen.
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: null,
        workflow: true,
        sourceTypes: [],
        connectorConfigurations: [
          {
            code: 'postgresql',
            name: 'PostgreSQL',
            source_types: ['postgresql'],
            default_port: 5432,
            flow: 'database',
            database_required: true,
            default_ssl_mode: 'verify-full',
            ssl_modes: ['disable', 'verify-full'],
            option_fields: [
              { key: 'schemas', label: 'Schemas (optional)', kind: 'schemas' },
              {
                key: 'connect_timeout',
                label: 'Connect timeout (seconds)',
                kind: 'number',
                default: 10,
                minimum: 1,
                maximum: 120,
              },
              {
                key: 'statement_timeout',
                label: 'Statement timeout (milliseconds)',
                kind: 'number',
                default: 30000,
                minimum: 1,
                maximum: 300000,
              },
              {
                key: 'include_view_definitions',
                label: 'Collect view definitions',
                kind: 'checkbox',
                default: false,
              },
            ],
          },
        ],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-system-type', 'PostgreSQL')
    expect((wrapper.get('#source-connection-port').element as HTMLInputElement).value).toBe('5432')
    expect(wrapper.get('#source-connection-database').attributes('required')).toBeDefined()
    expect(wrapper.text()).not.toContain('Multiple data domains')
    expect(wrapper.text()).not.toContain('Save setup & continue')
    await wrapper.get('#source-system-name').setValue('PostgreSQL test')
    await wrapper.get('#source-system-code').setValue('postgres_test')
    await wrapper.get('#source-connection-host').setValue('localhost')
    await wrapper.get('#source-connection-database').setValue('demo')
    await wrapper.get('#source-connection-username').setValue('reader')
    await wrapper.get('#source-connection-password').setValue('synthetic-only')
    await wrapper.get('#source-option-schemas').setValue('customer\ninsurance')
    await chooseSelectOption(wrapper, 'source-ssl-mode', 'disable')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'postgresql',
        port: 5432,
        database_name: 'demo',
        ssl_mode: 'disable',
        connection_options_json: {
          schemas: ['customer', 'insurance'],
          connect_timeout: 10,
          statement_timeout: 30000,
          include_view_definitions: false,
        },
      }),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ source_type: 'postgresql' }),
    )
  })
  it('tests a configured ODBC DSN without asking for a host port or database', async () => {
    // ODBC endpoint settings belong to the operator-managed DSN.
    const wrapper = mount(SourceSystemForm, {
      props: {
        system: null,
        workflow: true,
        sourceTypes: [],
        connectorConfigurations: [
          {
            code: 'odbc',
            name: 'Generic ODBC',
            source_types: ['odbc'],
            default_port: 1,
            flow: 'database',
            lineage_provider_selection: false,
            option_fields: [{ key: 'schemas', label: 'Schemas (optional)', kind: 'schemas' }],
          },
        ],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-system-type', 'Generic ODBC')
    expect(wrapper.get('label[for="source-connection-host"]').text()).toContain('DSN')
    expect(wrapper.find('#source-connection-port').exists()).toBe(false)
    expect(wrapper.find('#source-connection-database').exists()).toBe(false)
    await wrapper.get('#source-connection-host').setValue('reporting_odbc')
    await wrapper.get('#source-connection-username').setValue('reader')
    await wrapper.get('#source-connection-password').setValue('synthetic-only')
    await wrapper.get('#source-option-schemas').setValue('Sales')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'odbc',
        host: 'reporting_odbc',
        port: 1,
        database_name: null,
        connection_options_json: { schemas: ['Sales'] },
      }),
    )
  })
  it('uses SQL Server profile defaults and persists explicit encryption settings', async () => {
    // SQL Server uses the standard database flow and keeps local certificate trust opt-in.
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: null,
        workflow: true,
        sourceTypes: [],
        connectorConfigurations: [
          connectorProfiles[0],
          {
            code: 'sql_server',
            name: 'SQL Server / Azure SQL',
            source_types: ['sql_server'],
            default_port: 1433,
            flow: 'database',
            database_required: true,
            ssl_modes: [],
            option_fields: [
              { key: 'encrypt', label: 'Encrypt connection', kind: 'checkbox', default: true },
              {
                key: 'trust_server_certificate',
                label: 'Trust server certificate',
                kind: 'checkbox',
                default: false,
                help_text: 'For local or self-signed servers only.',
              },
              { key: 'schemas', label: 'Schemas (optional)', kind: 'schemas' },
              {
                key: 'query_timeout',
                label: 'Query timeout (seconds)',
                kind: 'number',
                default: 30,
                minimum: 1,
                maximum: 300,
              },
            ],
          },
        ],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-system-type', 'MySQL')
    // A prior connector's hidden SSL fields must not block this adapter's independent TLS settings.
    await chooseSelectOption(wrapper, 'source-ssl-mode', 'disabled')
    await wrapper.get('#source-option-verify_server_certificate').setValue(false)
    await chooseSelectOption(wrapper, 'source-system-type', 'SQL Server / Azure SQL')
    expect((wrapper.get('#source-connection-port').element as HTMLInputElement).value).toBe('1433')
    expect((wrapper.get('#source-option-encrypt').element as HTMLInputElement).checked).toBe(true)
    expect(
      (wrapper.get('#source-option-trust_server_certificate').element as HTMLInputElement).checked,
    ).toBe(false)
    expect(wrapper.text()).toContain('For local or self-signed servers only.')
    expect(wrapper.find('#source-ssl-mode').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Multiple data domains')
    await wrapper.get('#source-system-name').setValue('SQL Server test')
    await wrapper.get('#source-system-code').setValue('sql_server_test')
    await wrapper.get('#source-connection-host').setValue('localhost')
    await wrapper.get('#source-connection-database').setValue('demo')
    await wrapper.get('#source-connection-username').setValue('reader')
    await wrapper.get('#source-connection-password').setValue('synthetic-only')
    await wrapper.get('#source-option-trust_server_certificate').setValue(true)
    await wrapper.get('#source-option-schemas').setValue('customer\ninsurance')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'sql_server',
        port: 1433,
        database_name: 'demo',
        ssl_mode: null,
        connection_options_json: {
          encrypt: true,
          trust_server_certificate: true,
          schemas: ['customer', 'insurance'],
          query_timeout: 30,
        },
      }),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ source_type: 'sql_server' }),
    )
  })
  it('keeps saved connection inputs disabled until the configuration has loaded', async () => {
    // Users must not lose an early connection edit when a slow saved-settings response arrives.
    let resolve!: (value: Awaited<ReturnType<typeof api.getSourceConnection>>) => void
    const pending = new Promise<Awaited<ReturnType<typeof api.getSourceConnection>>>((done) => {
      resolve = done
    })
    const spy = vi.spyOn(api, 'getSourceConnection').mockReturnValueOnce(pending)
    const scheduleSpy = vi.spyOn(api, 'getSourceSchedule').mockResolvedValueOnce({
      id: 1,
      source_system_id: system.id,
      is_enabled: false,
      interval_minutes: 1440,
      next_run_at: null,
      last_enqueued_at: null,
      created_at: '',
      updated_at: '',
    })
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system,
        workflow: true,
        sourceTypes: [],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('.source-connection-fields').attributes('disabled')).toBeDefined()
    resolve({
      id: 1,
      source_system_id: system.id,
      connector_type: 'mysql',
      host: 'db.internal',
      port: 3306,
      database_name: null,
      username: 'metadata_reader',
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
    await flushPromises()
    expect(wrapper.get('.source-connection-fields').attributes('disabled')).toBeUndefined()
    expect((wrapper.get('#source-connection-host').element as HTMLInputElement).value).toBe(
      'db.internal',
    )
    spy.mockRestore()
    scheduleSpy.mockRestore()
  })
  it('labels Oracle service names and preserves exact owner names in the simple database flow', async () => {
    // Oracle address and coverage language belongs to its adapter profile rather than a separate wizard.
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: null,
        workflow: true,
        sourceTypes: [],
        connectorConfigurations: [
          {
            code: 'oracle',
            name: 'Oracle',
            source_types: ['oracle'],
            default_port: 1521,
            flow: 'database',
            database_required: true,
            database_label: 'Service name',
            database_help: 'Use FREEPDB1, not a SID.',
            discovery_notice: 'Only granted objects are inventoried.',
            ssl_modes: [],
            option_fields: [
              { key: 'schemas', label: 'Owners / schemas (optional)', kind: 'schemas' },
              {
                key: 'connect_timeout',
                label: 'Connect timeout (seconds)',
                kind: 'number',
                default: 10,
                minimum: 1,
                maximum: 120,
              },
              {
                key: 'call_timeout',
                label: 'Call timeout (milliseconds)',
                kind: 'number',
                default: 30000,
                minimum: 1,
                maximum: 300000,
              },
              {
                key: 'include_view_definitions',
                label: 'Collect view definitions',
                kind: 'checkbox',
                default: false,
              },
            ],
          },
        ],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-system-type', 'Oracle')
    expect((wrapper.get('#source-connection-port').element as HTMLInputElement).value).toBe('1521')
    expect(wrapper.get('label[for="source-connection-database"]').text()).toContain('Service name')
    expect(wrapper.text()).toContain('Use FREEPDB1, not a SID.')
    expect(wrapper.get('[role="note"]').text()).toContain('Only granted objects')
    expect(wrapper.find('#source-ssl-mode').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Multiple data domains')
    await wrapper.get('#source-system-name').setValue('Oracle test')
    await wrapper.get('#source-system-code').setValue('oracle_test')
    await wrapper.get('#source-connection-host').setValue('localhost')
    await wrapper.get('#source-connection-database').setValue('FREEPDB1')
    await wrapper.get('#source-connection-username').setValue('reader')
    await wrapper.get('#source-connection-password').setValue('synthetic-only')
    await wrapper.get('#source-option-schemas').setValue('CUSTOMER\nMixed Owner')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'oracle',
        port: 1521,
        database_name: 'FREEPDB1',
        ssl_mode: null,
        connection_options_json: {
          schemas: ['CUSTOMER', 'Mixed Owner'],
          connect_timeout: 10,
          call_timeout: 30000,
          include_view_definitions: false,
        },
      }),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ source_type: 'oracle' }),
    )
  })
  it('renders MariaDB as a single-database flow with optional CA and preserved native settings', async () => {
    // Compatible SQL adapters use declared capabilities, without Unity Catalog's mapping workflow.
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: null,
        workflow: true,
        sourceTypes: [],
        connectorConfigurations: [
          {
            code: 'mariadb',
            name: 'MariaDB',
            source_types: ['mariadb'],
            default_port: 3306,
            flow: 'database',
            database_required: true,
            database_help: 'Databases and schemas are synonyms.',
            ssl_modes: ['disabled', 'verify_identity'],
            default_ssl_mode: 'verify_identity',
            option_fields: [
              {
                key: 'connect_timeout',
                label: 'Connect timeout',
                kind: 'number',
                default: 10,
                minimum: 1,
                maximum: 300,
              },
              { key: 'ssl_ca', label: 'CA certificate path (optional)', kind: 'text' },
              {
                key: 'include_view_definitions',
                label: 'Collect view definitions',
                kind: 'checkbox',
                default: false,
              },
            ],
          },
        ],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-system-type', 'MariaDB')
    expect(wrapper.get('#source-connection-port').element).toHaveProperty('value', '3306')
    expect(wrapper.get('#source-connection-database').attributes()).toHaveProperty('required')
    expect(wrapper.text()).toContain('Databases and schemas are synonyms.')
    expect(wrapper.text()).not.toContain('Multiple data domains')
    await wrapper.get('#source-system-name').setValue('MariaDB test')
    await wrapper.get('#source-system-code').setValue('mariadb_test')
    await wrapper.get('#source-connection-host').setValue('localhost')
    await wrapper.get('#source-connection-database').setValue('insurance_demo')
    await wrapper.get('#source-connection-username').setValue('reader')
    await wrapper.get('#source-connection-password').setValue('synthetic-only')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'mariadb',
        username: 'reader',
        database_name: 'insurance_demo',
        ssl_mode: 'verify_identity',
        connection_options_json: {
          connect_timeout: 10,
          ssl_ca: null,
          include_view_definitions: false,
        },
      }),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ source_type: 'mariadb' }),
    )
  })
  it('uses token capabilities and catalog labels without SQL credentials or catalog mapping', async () => {
    // Token adapters share the simple database flow while retaining their native catalog terminology.
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: null,
        workflow: true,
        sourceTypes: [],
        connectorConfigurations: [
          {
            code: 'duckdb',
            name: 'DuckDB (Quack)',
            source_types: ['duckdb'],
            default_port: 9494,
            flow: 'database',
            container_kinds: ['catalog', 'schema'],
            credential_kind: 'token',
            credential_label: 'Authentication token',
            protocol_label: 'Quack',
            database_label: 'Remote catalog (optional)',
            ssl_modes: [],
            option_fields: [
              { key: 'tls', label: 'Use TLS (HTTPS)', kind: 'checkbox', default: true },
              { key: 'ssl_fingerprint', label: 'TLS fingerprint', kind: 'text', default: '' },
              { key: 'schemas', label: 'Schemas', kind: 'schemas' },
            ],
          },
        ],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-system-type', 'DuckDB (Quack)')
    expect(wrapper.find('#source-connection-username').exists()).toBe(false)
    expect(wrapper.get('label[for="source-connection-password"]').text()).toContain(
      'Authentication token',
    )
    expect(wrapper.get('#source-option-ssl_fingerprint').attributes('type')).toBe('text')
    expect(wrapper.get('#source-option-tls').element).toHaveProperty('checked', true)
    expect(wrapper.text()).toContain('Protocol: Quack')
    expect(wrapper.text()).toContain('All catalogs')
    expect(wrapper.text()).not.toContain('Multiple data domains')
    await wrapper.get('#source-system-name').setValue('Quack test')
    await wrapper.get('#source-system-code').setValue('quack_test')
    await wrapper.get('#source-connection-host').setValue('localhost')
    await wrapper.get('#source-connection-password').setValue('synthetic-token')
    await wrapper.get('#source-option-schemas').setValue('Mixed Case\ninsurance')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'duckdb',
        port: 9494,
        connection_options_json: {
          tls: true,
          ssl_fingerprint: null,
          schemas: ['Mixed Case', 'insurance'],
        },
      }),
    )
    expect(vi.mocked(api.testDraftConnection).mock.calls[0]?.[0]).not.toHaveProperty('username')
  })
  it('renders authentication and aliases from an unfamiliar adapter profile', async () => {
    // A new REST adapter needs no source-name condition to omit usernames or permit declared anonymous access.
    const wrapper = mount(SourceSystemForm, {
      props: {
        system: null,
        sourceTypes: [],
        connectorConfigurations: [
          {
            ...connectorProfiles[1],
            code: 'warehouse_rest',
            name: 'Warehouse REST',
            source_types: ['warehouse_rest', 'historical_warehouse'],
            flow: 'database',
            container_kinds: ['catalog', 'schema'],
          },
        ],
      },
    })
    wrappers.push(wrapper)
    await wrapper.get('#source-system-name').setValue('Warehouse example')
    await wrapper.get('#source-system-code').setValue('warehouse_example')
    await chooseSelectOption(wrapper, 'source-system-type', 'Warehouse REST')
    await wrapper.get('#source-connection-host').setValue('warehouse.internal')
    expect(wrapper.find('#source-connection-username').exists()).toBe(false)
    expect(wrapper.find('#source-domain-strategy').exists()).toBe(false)
    await chooseSelectOption(wrapper, 'source-authentication', 'None (local server)')
    expect(wrapper.find('#source-connection-password').exists()).toBe(false)
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'warehouse_rest',
        connection_options_json: {
          protocol: 'https',
          include_view_definitions: false,
          include_volumes: false,
          authentication: 'none',
        },
      }),
    )
  })
  it('requires a real credential when a saved anonymous connection switches modes', async () => {
    // A saved connection is not proof of a stored secret; switching to bearer authentication must require one.
    const connectionSpy = vi.spyOn(api, 'getSourceConnection').mockResolvedValueOnce({
      id: 1,
      source_system_id: system.id,
      connector_type: 'unity_catalog',
      host: 'localhost',
      port: 8081,
      database_name: null,
      username: '',
      ssl_mode: null,
      connection_options_json: { protocol: 'http', authentication: 'none' },
      credentials_configured: false,
      credential_version: 1,
      is_enabled: true,
      last_connection_test_at: null,
      last_connection_test_status: null,
      last_connection_test_message: null,
      created_at: '',
      updated_at: '',
    })
    const scheduleSpy = vi.spyOn(api, 'getSourceSchedule').mockResolvedValueOnce(null)
    const wrapper = mount(SourceSystemForm, {
      props: {
        system: { ...system, source_type: 'unity_catalog' },
        sourceTypes: [],
        connectorConfigurations: connectorProfiles,
        workflow: true,
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('.source-test button').attributes('disabled')).toBeUndefined()
    await chooseSelectOption(wrapper, 'source-authentication', 'Bearer token')
    expect(wrapper.get('#source-connection-password').attributes('required')).toBeDefined()
    expect(wrapper.get('.source-test button').attributes('disabled')).toBeDefined()
    connectionSpy.mockRestore()
    scheduleSpy.mockRestore()
  })
  it('validates Unity request rate independently from concurrency and sends the next-run option', async () => {
    // Limits belong to Unity connection management; invalid rates cannot reach the API.
    const wrapper = form()
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-system-type', 'Unity Catalog (REST)')
    await wrapper.get('#source-connection-host').setValue('localhost')
    await chooseSelectOption(wrapper, 'source-authentication', 'None (local server)')
    await wrapper.get('#source-request-rate').setValue(0)
    expect(wrapper.get('.source-test button').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('Enter a finite rate from 0.1 to 1000')
    await wrapper.get('#source-request-rate').setValue(25)
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connection_options_json: expect.objectContaining({ request_starts_per_second: 25 }),
      }),
    )
    expect(wrapper.text()).toContain('separate from worker concurrency')
    // A changed budget needs a fresh test and remains protected by the unsaved-change guard.
    await wrapper.get('#source-request-rate').setValue(30)
    expect(wrapper.text()).not.toContain('Connection successful')
    expect(hasUnsavedChanges.value).toBe(true)
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenLastCalledWith(
      expect.objectContaining({
        connection_options_json: expect.objectContaining({ request_starts_per_second: 30 }),
      }),
    )
    // Switching away and back discards the previous connector's optional limits.
    await chooseSelectOption(wrapper, 'source-system-type', 'MySQL')
    await chooseSelectOption(wrapper, 'source-system-type', 'Unity Catalog (REST)')
    expect(wrapper.get('#source-request-rate').element).toHaveProperty('value', '')
  })
  it('tests anonymous Unity Catalog without sending blank MySQL credentials', async () => {
    // Local REST discovery needs no username, token or data-file access.
    const wrapper = form()
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-system-type', 'Unity Catalog (REST)')
    await wrapper.get('#source-connection-host').setValue('localhost')
    await wrapper.get('#source-connection-port').setValue(8081)
    await chooseSelectOption(wrapper, 'source-option-protocol', 'HTTP (local development)')
    await chooseSelectOption(wrapper, 'source-authentication', 'None (local server)')
    expect(wrapper.text()).toContain('HTTP does not encrypt metadata in transit')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    expect(api.testDraftConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        connector_type: 'unity_catalog',
        connection_options_json: {
          protocol: 'http',
          authentication: 'none',
          include_view_definitions: false,
          include_volumes: false,
          scan_all_catalogs: false,
        },
      }),
    )
    const payload = vi.mocked(api.testDraftConnection).mock.calls[0][0]
    expect(payload.username).toBeUndefined()
    expect(payload.password).toBeUndefined()
    expect(wrapper.text()).toContain('Connection successful')
  })
  it('saves Unity Catalog lineage as native even when old editor state contains a test file', async () => {
    // Saving setup must match the single checkbox's promise without requiring a toggle to clear legacy files.
    const wrapper = form()
    await wrapper.get('#source-system-name').setValue('Unity local')
    await wrapper.get('#source-system-code').setValue('unity_local')
    await chooseSelectOption(wrapper, 'source-system-type', 'Unity Catalog (REST)')
    await wrapper.get('#source-connection-host').setValue('localhost')
    await wrapper.get('#source-connection-port').setValue(8081)
    await chooseSelectOption(wrapper, 'source-option-protocol', 'HTTP (local development)')
    await chooseSelectOption(wrapper, 'source-authentication', 'None (local server)')
    wrapper.findComponent(SourceLineageOptions).vm.$emit('update:modelValue', {
      import_lineage: true,
      provider: 'fixture_file',
      fixture: { version: 1, provider_id: 'legacy-test', observations: [] },
    })
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(setSourceLineage).toHaveBeenCalledWith(system.id, {
      import_lineage: true,
      provider: 'native',
      fixture: null,
    })
  })
  it('allows creation without an application owner', async () => {
    const wrapper = form()
    await tested(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ application_owner_id: null }),
    )
  })
  it('saves the selected existing application owner on creation', async () => {
    const wrapper = form()
    await tested(wrapper)
    await chooseSelectOption(wrapper, 'source-system-application-owner', 'Alex Owner')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ application_owner_id: 7 }),
    )
  })
  it('reports a rejected application owner without losing the form', async () => {
    vi.mocked(api.createSourceSystem).mockRejectedValueOnce(
      new ApiError('Application owner must be an existing user', 422),
    )
    const wrapper = form()
    await tested(wrapper)
    await chooseSelectOption(wrapper, 'source-system-application-owner', 'Alex Owner')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Application owner must be an existing user')
    expect(wrapper.get('#source-system-application-owner').text()).toContain('Alex Owner')
    expect(wrapper.emitted('saved')).toBeUndefined()
  })
  it('prefills and locks saved setup facts while URL and description remain editable', async () => {
    // Returning from scope preserves source ownership and identity while allowing descriptive updates.
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: {
          ...system,
          data_domain_id: 2,
          data_domain_name: 'Finance',
          application_domain_id: 11,
          application_domain_name: 'Customer Applications',
          application_owner_id: 7,
          external_url: 'https://old.example.com',
          description: 'Saved description',
        },
        sourceTypes: [],
        generalInformationLocked: true,
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    for (const id of [
      'name',
      'code',
      'type',
      'environment',
      'data-domain',
      'application-domain',
      'application-owner',
    ]) {
      expect(wrapper.get(`#source-system-${id}`).attributes('disabled')).toBeDefined()
    }
    expect((wrapper.get('#source-system-name').element as HTMLInputElement).value).toBe(system.name)
    expect((wrapper.get('#source-system-code').element as HTMLInputElement).value).toBe(system.code)
    expect((wrapper.get('#source-system-environment').element as HTMLInputElement).value).toBe(
      'development',
    )
    expect(wrapper.get('#source-system-type').text()).toContain('MySQL')
    expect(wrapper.get('#source-system-data-domain').text()).toContain('Finance')
    expect(wrapper.get('#source-system-application-domain').text()).toContain(
      'Customer Applications',
    )
    expect(wrapper.get('#source-system-application-owner').text()).toContain('Alex Owner')
    expect(wrapper.get('#source-system-url').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#source-system-description').attributes('disabled')).toBeUndefined()
    expect((wrapper.get('#source-system-url').element as HTMLInputElement).value).toBe(
      'https://old.example.com',
    )
    expect((wrapper.get('#source-system-description').element as HTMLTextAreaElement).value).toBe(
      'Saved description',
    )
    await wrapper.get('#source-system-url').setValue('https://updated.example.com')
    await wrapper.get('#source-system-description').setValue('Updated description')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenCalledWith(
      system.id,
      expect.objectContaining({
        name: system.name,
        environment: system.environment,
        data_domain_id: 2,
        application_domain_id: 11,
        application_owner_id: 7,
        external_url: 'https://updated.example.com',
        description: 'Updated description',
      }),
    )
  })
  it('loads, preserves, replaces and clears an application owner when editing', async () => {
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: { ...system, application_owner_id: 8 },
        sourceTypes: [],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('#source-system-application-owner').text()).toContain('User 8')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenLastCalledWith(
      42,
      expect.objectContaining({ application_owner_id: 8 }),
    )
    await chooseSelectOption(wrapper, 'source-system-application-owner', 'Alex Owner')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenLastCalledWith(
      42,
      expect.objectContaining({ application_owner_id: 7 }),
    )
    await chooseSelectOption(wrapper, 'source-system-application-owner', 'None')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenLastCalledWith(
      42,
      expect.objectContaining({ application_owner_id: null }),
    )
  })
  it('shows user loading errors and supports retry without making ownership mandatory', async () => {
    vi.mocked(getUserIdentities).mockRejectedValueOnce(new Error('unavailable'))
    const wrapper = form()
    await flushPromises()
    expect(wrapper.text()).toContain('Unable to load application owners')
    await wrapper.get('button.source-system-type-toggle').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('Unable to load application owners')
    await chooseSelectOption(wrapper, 'source-system-application-owner', 'Alex Owner')
  })
  it('shows required information, MySQL port and masked password defaults', async () => {
    const wrapper = form()
    await chooseSelectOption(wrapper, 'source-system-type', 'MySQL')
    expect(wrapper.get('#source-system-name').attributes('required')).toBeDefined()
    expect(wrapper.get('#source-system-code').attributes('pattern')).toBe('[a-z][a-z0-9_]*')
    expect((wrapper.get('#source-connection-port').element as HTMLInputElement).value).toBe('3306')
    expect(wrapper.get('#source-connection-password').attributes('type')).toBe('password')
    expect(wrapper.get('.source-test button').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
  })
  it('toggles password visibility without putting it in page text', async () => {
    const wrapper = form()
    await populate(wrapper)
    await wrapper.get('[aria-label="Show password"]').trigger('click')
    expect(wrapper.get('#source-connection-password').attributes('type')).toBe('text')
    await wrapper.get('[aria-label="Hide password"]').trigger('click')
    expect(wrapper.get('#source-connection-password').attributes('type')).toBe('password')
    expect(wrapper.text()).not.toContain('synthetic-only-password')
  })
  it.each(['db.internal', '10.0.1.25', '::1'])(
    'accepts hostname or IP %s and tests before saving',
    async (host) => {
      const wrapper = form()
      await populate(wrapper, host)
      expect(wrapper.get('.source-test button').attributes('disabled')).toBeUndefined()
      expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
      await wrapper.get('.source-test button').trigger('click')
      await flushPromises()
      expect(api.testDraftConnection).toHaveBeenCalledWith(expect.objectContaining({ host }))
      expect(wrapper.text()).toContain('Connection successful')
      expect(wrapper.text()).toContain('MySQL 8.0.46')
      expect(wrapper.text()).toContain('Response time: 12 ms')
      expect(wrapper.get('.save-button').attributes('disabled')).toBeUndefined()
    },
  )
  it('prevents concurrent tests and saves during connection testing', async () => {
    let resolve!: (value: typeof success) => void
    vi.mocked(api.testDraftConnection).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done
        }),
    )
    const wrapper = form()
    await populate(wrapper)
    await wrapper.get('.source-test button').trigger('click')
    expect(wrapper.text()).toContain('Testing connection...')
    expect(wrapper.get('.source-test button').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(api.createSourceSystem).not.toHaveBeenCalled()
    resolve(success)
    await flushPromises()
    expect(wrapper.text()).not.toContain('Testing connection...')
  })
  it('ignores a stale lineage lookup after returning to the same connector', async () => {
    let resolveOld!: (value: Awaited<ReturnType<typeof getLineageCapability>>) => void
    vi.mocked(getLineageCapability)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveOld = resolve
          }),
      )
      .mockResolvedValueOnce({ supported: false, fixture_available: false })
      .mockResolvedValueOnce({ supported: true, fixture_available: false })
    const wrapper = form(allProfileFixtures as ConnectorConfiguration[])
    await chooseSelectOption(wrapper, 'source-system-type', 'MySQL')
    await chooseSelectOption(wrapper, 'source-system-type', 'PostgreSQL')
    await chooseSelectOption(wrapper, 'source-system-type', 'MySQL')
    await flushPromises()
    resolveOld({ supported: false, fixture_available: false })
    await flushPromises()
    expect(wrapper.getComponent(SourceLineageOptions).props('capability')).toMatchObject({
      supported: true,
    })
  })
  it.each(['host', 'port', 'database', 'username', 'password'])(
    'invalidates success after changing %s',
    async (field) => {
      const wrapper = form()
      await tested(wrapper)
      await wrapper.get(`#source-connection-${field}`).setValue(field === 'port' ? 3307 : 'changed')
      expect(wrapper.text()).toContain('Not tested yet')
      expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    },
  )
  it('invalidates success for advanced options and keeps scope consistent', async () => {
    const wrapper = form()
    await tested(wrapper)
    await wrapper.get('#source-option-connect_timeout').setValue(20)
    expect(wrapper.text()).toContain('Not tested yet')
    await wrapper.get('#source-connection-database').setValue('marketplace')
    expect(wrapper.get('#source-scan-scope').text()).toContain('Selected database')
    await chooseSelectOption(wrapper, 'source-scan-scope', 'All databases')
    expect((wrapper.get('#source-connection-database').element as HTMLInputElement).value).toBe('')
  })
  it('invalidates successful tests when TLS or character-set options change', async () => {
    const wrapper = form()
    await tested(wrapper)
    await chooseSelectOption(wrapper, 'source-ssl-mode', 'Require TLS')
    expect(wrapper.text()).toContain('Not tested yet')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    await wrapper.get('#source-option-verify_server_certificate').setValue(false)
    expect(wrapper.text()).toContain('Not tested yet')
    await wrapper.get('.source-test button').trigger('click')
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-option-charset', 'ascii')
    expect(wrapper.text()).toContain('Not tested yet')
    await chooseSelectOption(wrapper, 'source-ssl-mode', 'Verify certificate and hostname')
    expect(
      (wrapper.get('#source-option-verify_server_certificate').element as HTMLInputElement).checked,
    ).toBe(true)
    expect(wrapper.get('.source-test button').attributes('disabled')).toBeUndefined()
  })
  it.each([0, -1, 1.5, 2147483648])('rejects invalid interval %s', async (value) => {
    const wrapper = form()
    await tested(wrapper)
    await wrapper.get('#source-scan-interval').setValue(value)
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(api.createSourceSystem).not.toHaveBeenCalled()
  })
  it('sanitizes failed API responses rather than rendering exception text', async () => {
    vi.mocked(api.testDraftConnection).mockRejectedValueOnce(
      new Error('mysql://synthetic-only-password@host'),
    )
    const wrapper = form()
    await tested(wrapper)
    expect(wrapper.text()).toContain('Connection failed')
    expect(wrapper.text()).not.toContain('mysql://')
    expect(wrapper.text()).not.toContain('synthetic-only-password')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
  })
  it('renders a rejected connection result without trusting its message', async () => {
    vi.mocked(api.testDraftConnection).mockResolvedValueOnce({
      ...success,
      success: false,
      sanitized_message: 'untrusted-detail',
    })
    const wrapper = form()
    await tested(wrapper)
    expect(wrapper.text()).toContain('Connection failed')
    expect(wrapper.text()).not.toContain('untrusted-detail')
  })
  it('requires all general information even after a successful test', async () => {
    const wrapper = form()
    await tested(wrapper)
    await wrapper.get('#source-system-name').setValue('')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    await wrapper.get('#source-system-name').setValue('Marketplace Database')
    await wrapper.get('#source-system-code').setValue('Invalid code')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
  })
  it('does not configure a newly created source after leaving the form', async () => {
    // A pending create can finish on the server, but the disposed form owns no more requests.
    let finish!: (value: typeof system) => void
    vi.mocked(api.createSourceSystem).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = form()
    await tested(wrapper)
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    expect(api.createSourceSystem).toHaveBeenCalledTimes(1)
    wrapper.unmount()
    finish(system)
    await flushPromises()
    expect(api.setSourceConnection).not.toHaveBeenCalled()
    expect(api.setSourceSchedule).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toBeUndefined()
  })

  it('saves all three records once, clears password, and emits only the Source system', async () => {
    let finish!: (value: typeof system) => void
    vi.mocked(api.createSourceSystem).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    const wrapper = form()
    await tested(wrapper)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    finish(system)
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledTimes(1)
    expect(api.setSourceConnection).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ connector_type: 'mysql', password: 'synthetic-only-password' }),
    )
    expect(api.setSourceSchedule).toHaveBeenCalledWith(42, {
      is_enabled: true,
      interval_minutes: 1440,
      timezone: 'UTC',
    })
    expect(wrapper.emitted('saved')).toEqual([[system]])
    expect((wrapper.get('#source-connection-password').element as HTMLInputElement).value).toBe('')
    expect(wrapper.text()).not.toContain('synthetic-only-password')
  })
  it('reports partial failure and retries against the same Source system ID', async () => {
    vi.mocked(api.setSourceSchedule).mockRejectedValueOnce(new Error('private-driver-detail'))
    const wrapper = form()
    await tested(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(wrapper.text()).toContain('configuration is incomplete')
    expect(wrapper.text()).not.toContain('private-driver-detail')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledTimes(1)
    expect(api.updateSourceSystem).toHaveBeenCalledWith(42, expect.any(Object))
    expect(wrapper.emitted('saved')).toEqual([[system]])
  })
})

// Source-system sharing is independent of connection discovery and application ownership.
describe('source-system data domains', () => {
  it('creates an enterprise capability by default and can create a specific-domain capability', async () => {
    // Unassigned leaves the source-wide Domain empty; specific business ownership writes its canonical ID.
    vi.mocked(listDomains).mockResolvedValue([
      {
        id: 8,
        name: 'Customer',
        description: '',
        functional_owner_id: 7,
        parent_domain_id: null,
        icon: null,
      },
    ])
    const wrapper = form()
    await tested(wrapper)
    expect(wrapper.get('#source-system-data-domain').text()).toContain('Unassigned')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ data_domain_id: null }),
    )
    const specific = form()
    await tested(specific)
    await chooseSelectOption(specific, 'source-system-data-domain', 'Customer')
    await specific.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenLastCalledWith(
      expect.objectContaining({ data_domain_id: 8 }),
    )
  })

  it('switches existing domain-specific systems to enterprise and back without changing ownership', async () => {
    // Editing metadata preserves the selected domain until the administrator explicitly changes it.
    vi.mocked(listDomains).mockResolvedValue([
      {
        id: 8,
        name: 'Customer',
        description: '',
        functional_owner_id: 7,
        parent_domain_id: null,
        icon: null,
      },
    ])
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: { ...system, data_domain_id: 8, data_domain_name: 'Customer' },
        sourceTypes: [],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('#source-system-data-domain').text()).toContain('Customer')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenLastCalledWith(
      42,
      expect.objectContaining({ data_domain_id: 8, application_owner_id: null }),
    )
    await chooseSelectOption(wrapper, 'source-system-data-domain', 'Unassigned')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenLastCalledWith(
      42,
      expect.objectContaining({ data_domain_id: null }),
    )
    await chooseSelectOption(wrapper, 'source-system-data-domain', 'Customer')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenLastCalledWith(
      42,
      expect.objectContaining({ data_domain_id: 8 }),
    )
  })

  it('retains an existing domain through lookup failure and allows retry before saving', async () => {
    // Failed discovery cannot accidentally turn a domain-specific source into an enterprise capability.
    vi.mocked(listDomains).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: { ...system, data_domain_id: 8, data_domain_name: 'Customer' },
        sourceTypes: [],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('#source-system-data-domain').text()).toContain('Customer')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(api.updateSourceSystem).not.toHaveBeenCalled()
    vi.mocked(listDomains).mockResolvedValue([
      {
        id: 8,
        name: 'Customer',
        description: '',
        functional_owner_id: 7,
        parent_domain_id: null,
        icon: null,
      },
    ])
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry loading data domains')!
      .trigger('click')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ data_domain_id: 8 }),
    )
  })
})

// Application context is an independent optional association, including older source-system records.
describe('application domain selection', () => {
  const applicationDomain = {
    id: 9,
    name: 'Policy Administration',
    description: 'Insurance applications',
    application_domain_owner_id: 7,
    parent_application_domain_id: null,
    created_at: '',
    updated_at: '',
  }
  it('creates with no application domain by default and persists an explicit selection', async () => {
    // Choosing application context must leave enterprise/Data Domain selection untouched.
    vi.mocked(listApplicationDomains).mockResolvedValue([applicationDomain])
    const wrapper = form()
    await tested(wrapper)
    expect(wrapper.get('#source-system-application-domain').text()).toContain(
      'No Application Domain',
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenLastCalledWith(
      expect.objectContaining({ application_domain_id: null, data_domain_id: null }),
    )
    const second = form()
    await tested(second)
    await chooseSelectOption(second, 'source-system-application-domain', 'Policy Administration')
    await second.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenLastCalledWith(
      expect.objectContaining({ application_domain_id: 9, data_domain_id: null }),
    )
  })
  it('preserves application context on edit and supports removal and reassignment', async () => {
    // Both domain fields may be populated; application edits must preserve the Data Domain.
    vi.mocked(listApplicationDomains).mockResolvedValue([applicationDomain])
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: {
          ...system,
          data_domain_id: 8,
          application_domain_id: 9,
          application_domain_name: 'Policy Administration',
        },
        sourceTypes: [],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    for (const [label, id] of [
      ['Policy Administration', 9],
      ['No Application Domain', null],
      ['Policy Administration', 9],
    ] as const) {
      await chooseSelectOption(wrapper, 'source-system-application-domain', label)
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(api.updateSourceSystem).toHaveBeenLastCalledWith(
        42,
        expect.objectContaining({ application_domain_id: id, data_domain_id: 8 }),
      )
    }
  })
  it('preserves the saved application name when loading fails and allows retry', async () => {
    // A failed choice lookup cannot clear application context during unrelated edits.
    vi.mocked(listApplicationDomains).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(SourceSystemForm, {
      props: {
        ...{ connectorConfigurations: connectorProfiles },
        system: {
          ...system,
          application_domain_id: 9,
          application_domain_name: 'Policy Administration',
        },
        sourceTypes: [],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('#source-system-application-domain').text()).toContain(
      'Policy Administration',
    )
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    vi.mocked(listApplicationDomains).mockResolvedValue([applicationDomain])
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry loading application domains')!
      .trigger('click')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenLastCalledWith(
      42,
      expect.objectContaining({ application_domain_id: 9 }),
    )
  })
})

// Application Domain owners use explicit server-provided branch choices, independently of Data Domain.
describe('owner source assignment', () => {
  it('automatically assigns a sole eligible domain without showing a dropdown', async () => {
    // The sole owner branch is visible context and is always included in the saved source.
    vi.mocked(api.getSourceSystemManagementOptions).mockResolvedValueOnce({
      can_create: true,
      allow_no_application_domain: false,
      application_domains: [{ id: 9, name: 'Policy Administration' }],
    })
    const wrapper = form()
    await tested(wrapper)
    expect(wrapper.find('button#source-system-application-domain').exists()).toBe(false)
    expect(wrapper.get('#source-system-application-domain').text()).toContain(
      'Policy Administration',
    )
    expect(wrapper.text()).toContain('Automatically assigned to your Application Domain.')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createSourceSystem).toHaveBeenCalledWith(
      expect.objectContaining({ application_domain_id: 9, data_domain_id: null }),
    )
  })
  it.each(['Child applications', 'Second owned domain'])(
    'requires a choice when %s is eligible',
    async (name) => {
      // Both descendants and additional owned domains require a deliberate assignment.
      vi.mocked(api.getSourceSystemManagementOptions).mockResolvedValueOnce({
        can_create: true,
        allow_no_application_domain: false,
        application_domains: [
          { id: 9, name: 'Policy Administration' },
          { id: 10, name },
        ],
      })
      const wrapper = form()
      await tested(wrapper)
      expect(wrapper.get('#source-system-application-domain').attributes('aria-required')).toBe(
        'true',
      )
      expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(api.createSourceSystem).not.toHaveBeenCalled()
      await chooseSelectOption(wrapper, 'source-system-application-domain', name)
      expect(wrapper.text()).not.toContain('No Application Domain')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(api.createSourceSystem).toHaveBeenCalledWith(
        expect.objectContaining({ application_domain_id: 10 }),
      )
    },
  )
})

// Editing optional ownership information must not activate or deactivate a source as a side effect.
it.each([true, false])(
  'omits lifecycle controls and status updates for an existing source (active=%s)',
  async (active) => {
    const wrapper = mount(SourceSystemForm, {
      props: {
        system: { ...system, is_active: active },
        connectorConfigurations: connectorProfiles,
        sourceTypes: [],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.find('#source-system-active').exists()).toBe(false)
    await wrapper.get('#source-system-description').setValue('Ownership metadata update')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateSourceSystem).toHaveBeenCalledWith(
      system.id,
      expect.objectContaining({ description: 'Ownership metadata update' }),
    )
    expect(vi.mocked(api.updateSourceSystem).mock.lastCall?.[1]).not.toHaveProperty('is_active')
  },
)
