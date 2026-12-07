import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { sourceOverview } from '../fixtures/sourceOverview.mjs'
import profiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }

const evidence = process.env.SODA_EVIDENCE_DIR ?? '../test-results/soda-mapping-consolidation'
const profile = profiles.find((item) => item.code === 'soda')

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'light'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
  [1440, 900, 'dark'],
]) {
  test(`Soda connection configuration ${width} ${theme}`, async ({ page }) => {
    await mkdir(evidence, { recursive: true })
    await mkdir('../test-results/soda-quality-overview', { recursive: true })
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const { state } = await sourceOverview(page)
    await page.clock.setSystemTime(new Date('2026-11-21T13:00:00Z'))
    state.source = {
      ...state.source,
      name: 'Soda Data Cloud',
      code: 'soda_cloud',
      source_type: 'soda',
      connector_configuration: profile,
      description: 'Soda Cloud connection configuration.',
      asset_count: 0,
      asset_counts: {},
      relationship_count: 0,
      latest_sync_run: null,
      last_successful_sync_at: null,
      next_scheduled_sync_at: null,
      sync_status: null,
      connection_health: 'untested',
      last_connection_test_at: null,
      application_domain_id: null,
      application_domain_name: null,
      created_at: '2026-11-20T12:00:00Z',
      updated_at: '2026-11-20T12:00:00Z',
    }
    state.overview = {
      days: 30,
      period_started_at: '2026-10-22T13:00:00Z',
      as_of: '2026-11-21T13:00:00Z',
      scans_total: 0,
      scans_succeeded: 0,
      scans_partial: 0,
      assets_created: 0,
      quality_check_count: 0,
      quality_metrics_json: {},
      chart_scans: [],
      recent_scans: [],
      latest_completed_scan: null,
      last_successful_scan: null,
    }
    let failed = true
    let mapped = true
    let previewState = 'checks'
    let reconcileMode = 'missing'
    let retireRequests = 0
    const reconciliationToken = 'a'.repeat(64)
    let releasePreview
    const previewReady = new Promise((resolve) => {
      releasePreview = resolve
    })
    let localFailed = false
    let overviewFailed = false
    let savedTestUnavailable = width === 1440 && theme === 'light'
    let providerReads = 0
    let connection
    let schedule
    const bankId = 'd23f917d-db34-4ef9-9f1d-c3291a9144bb'
    const financeId = '35c8bf90-b31a-4cfb-8db0-09ed91e99611'
    const availableTargets = [
      { id: 12, name: 'UC · Banking Dev', available_catalogs: 55 },
      { id: 13, name: 'UC · Corporate Dev', available_catalogs: 2 },
    ]
    function catalog(id, name, target) {
      return {
        id,
        name,
        normalized_name: name,
        available: true,
        locator: `unity_catalog://${target}/${name}`,
      }
    }
    const inventories = {
      12: [
        catalog(5920, 'bank_frtdl_dev', 'banking'),
        ...Array.from({ length: 53 }, (_, i) => catalog(6000 + i, `catalog_${i + 1}`, 'banking')),
        catalog(5940, 'finance', 'banking'),
      ],
      13: [catalog(5930, 'finance', 'corporate'), catalog(5950, 'treasury', 'corporate')],
    }
    const sourceOptions = [
      { id: bankId, name: 'bnkfrtdldev', label: 'bnkfrtdl-dev' },
      { id: financeId, name: 'corporatefinancedev', label: 'corporate finance' },
    ]
    const mappingResults = sourceOptions.map((source, i) => ({
      ...source,
      catalog_asset_id: i ? 5930 : 5920,
      catalog_name: i ? 'finance' : 'bank_frtdl_dev',
      mapping_status: 'mapped',
      target_source_system_id: availableTargets[i].id,
      target_connection_name: availableTargets[i].name,
    }))
    let mapping = { revision: '1', targets: [], datasource_ids: [], results: [] }
    const writes = []
    const qualityRun = {
      id: 55,
      source_system_id: 1,
      trigger_type: 'manual',
      job_kind: 'quality',
      status: 'succeeded',
      scope_json: null,
      created_at: '2026-11-21T12:00:00Z',
      updated_at: '2026-11-21T12:00:02Z',
      started_at: '2026-11-21T12:00:00Z',
      completed_at: '2026-11-21T12:00:02Z',
      assets_discovered: 0,
      assets_created: 0,
      assets_updated: 0,
      assets_unchanged: 0,
      relationships_created: 0,
      assets_marked_missing: 0,
      schemas_discovered: 0,
      tables_discovered: 0,
      columns_discovered: 0,
      quality_metrics_json: {
        checks_seen: 8,
        checks_created: 3,
        checks_updated: 0,
        results_created: 3,
        results_duplicate: 2,
        results_skipped: 3,
        mapping_failures: 3,
      },
    }
    const browserErrors = []
    page.on('pageerror', (error) => browserErrors.push(error.message))
    await page.route('**/api/source-systems**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      const path = url.pathname.replace('/api', '')
      const json = (body) => route.fulfill({ json: body })
      if (path.endsWith('/reconciliation/preview')) {
        expect(request.method()).toBe('POST')
        if (reconcileMode === 'error')
          return route.fulfill({ status: 502, json: { detail: 'Soda inventory is incomplete' } })
        return json({
          catalog_asset_id: 5920,
          complete_inventory: true,
          missing_checks:
            reconcileMode === 'missing'
              ? [{ id: 21, name: 'Legacy customer check', asset_path: 'bank/schema/customers' }]
              : [],
          confirmation: reconcileMode === 'missing' ? reconciliationToken : null,
        })
      }
      if (path.endsWith('/reconciliation/retire')) {
        expect(request.method()).toBe('POST')
        expect(request.postDataJSON()).toEqual({ confirmation: reconciliationToken })
        retireRequests += 1
        reconcileMode = 'empty'
        return json({ retired_count: 1 })
      }
      // Return a read-only snapshot for the exact saved datasource selected in the table.
      if (path.endsWith('/d23f917d-db34-4ef9-9f1d-c3291a9144bb/import-preview')) {
        expect(request.method()).toBe('GET')
        await previewReady
        if (previewState === 'error')
          return route.fulfill({ status: 502, json: { detail: 'Soda is unavailable' } })
        return json({
          catalog_asset_id: 401,
          checks:
            previewState === 'empty'
              ? []
              : [
                  {
                    name: 'Customer ID is unique',
                    asset_path: 'bank/schema/customers/id',
                    evaluation: 'already_imported',
                    unavailable_rules: 1,
                  },
                  {
                    name: 'Email is valid',
                    asset_path: 'bank/schema/customers/email',
                    evaluation: 'skipped',
                    reason: 'column_missing',
                  },
                ],
        })
      }
      if (path === '/source-systems/1/sync' && request.method() === 'POST') {
        writes.push(path)
        state.source.latest_sync_run = qualityRun
        state.source.sync_status = 'succeeded'
        state.source.last_successful_sync_at = qualityRun.completed_at
        state.overview = {
          ...state.overview,
          scans_total: 1,
          scans_succeeded: 1,
          quality_check_count: 3,
          quality_metrics_json: qualityRun.quality_metrics_json,
          chart_scans: [qualityRun],
          recent_scans: [qualityRun],
          latest_completed_scan: qualityRun,
          last_successful_scan: qualityRun,
        }
        return json({ ...qualityRun, status: 'queued', completed_at: null })
      }
      if (path === '/source-systems/1/overview') {
        const days = Number(url.searchParams.get('days'))
        state.periods.push(days)
        return overviewFailed
          ? route.fulfill({ status: 503, json: { detail: 'Statistics unavailable' } })
          : json({ ...state.overview, days })
      }
      if (path === '/source-systems/1/sync-runs/55/events')
        return route.fulfill({
          contentType: 'text/event-stream',
          body: `event: progress\ndata: ${JSON.stringify({
            ...qualityRun,
            run_id: 55,
            sequence: 1,
            phase: 'completed',
            activities: [],
          })}\n\n`,
        })
      if (path === '/source-systems/1/sync-runs') return json({ items: [qualityRun], total: 1 })
      if (path === '/source-systems/filter-options')
        return json({
          source_types: [],
          connector_configurations: profiles,
          environments: [],
        })
      if (path === '/source-systems/management-options')
        return json({
          can_create: true,
          allow_no_application_domain: true,
          application_domains: [],
        })
      if (path === '/source-systems/code-availability')
        return json({ code: url.searchParams.get('code'), available: true })
      if (path === '/source-systems/soda/target-connections') return json(availableTargets)
      const targetCatalogs = /^\/source-systems\/soda\/target-connections\/(\d+)\/catalogs$/.exec(
        path,
      )
      if (targetCatalogs) return json(inventories[targetCatalogs[1]])
      if (path === `/source-systems/1/soda/catalog-mapping/${bankId}/break`) {
        expect(request.method()).toBe('POST')
        expect(request.postDataJSON()).toEqual({
          revision: mapping.revision,
          catalog_asset_id: 5920,
        })
        mapping = {
          ...mapping,
          revision: `${Number(mapping.revision) + 1}`,
          datasource_ids: [financeId],
          results: mapping.results.filter((item) => item.id !== bankId),
        }
        connection.connection_options_json = {
          ...connection.connection_options_json,
          datasource_ids: [financeId],
          catalog_asset_ids: { [financeId]: 5930 },
        }
        return json(mapping)
      }
      if (path === '/source-systems/1/soda/catalog-mapping') {
        if (request.method() === 'PUT') {
          if (failed)
            return route.fulfill({ status: 422, json: { detail: 'Mapping could not be verified' } })
          const draft = request.postDataJSON()
          expect(draft.revision).toBe(mapping.revision)
          if (draft.datasource_ids.length)
            expect(draft.selected_catalog_locators).toEqual({
              5920: 'unity_catalog://banking/bank_frtdl_dev',
              5930: 'unity_catalog://corporate/finance',
            })
          const results = mappingResults.filter((item) => draft.datasource_ids.includes(item.id))
          mapping = {
            revision: `${Number(mapping.revision) + 1}`,
            targets: draft.target_connections.map((target) => ({
              source_system_id: target.source_system_id,
              name: availableTargets.find((choice) => choice.id === target.source_system_id).name,
              catalogs: inventories[target.source_system_id].filter((row) =>
                target.selected_catalog_ids.includes(row.id),
              ),
            })),
            datasource_ids: draft.datasource_ids,
            results,
          }
          connection.connection_options_json = {
            target_connections: draft.target_connections,
            datasource_ids: draft.datasource_ids,
            catalog_asset_ids: Object.fromEntries(
              results.map((row) => [row.id, row.catalog_asset_id]),
            ),
            datasource_names: Object.fromEntries(results.map((row) => [row.id, row.name])),
          }
        }
        if (localFailed)
          return route.fulfill({
            status: 503,
            json: { detail: 'Saved catalog lookup unavailable' },
          })
        return json({
          ...mapping,
          results: mapping.results.map((row) =>
            mapped || row.id !== bankId
              ? row
              : {
                  ...row,
                  label: 'No catalog mapped',
                  catalog_asset_id: null,
                  catalog_name: null,
                  mapping_status: 'not_mapped',
                },
          ),
        })
      }
      if (path === '/source-systems/soda/datasources') {
        providerReads += 1
        return failed
          ? route.fulfill({ status: 422, json: { detail: 'Soda metadata authentication failed' } })
          : json(sourceOptions)
      }
      if (path === '/source-systems/1/soda/catalog-mapping/test') {
        providerReads += 1
        return json({ datasources: mappingResults })
      }
      if (path.endsWith('/connection/test')) {
        if (path === '/source-systems/1/connection/test' && connection) {
          if (savedTestUnavailable) {
            savedTestUnavailable = false
            return route.fulfill({ status: 503, json: { detail: 'Connection test unavailable' } })
          }
          connection.last_connection_test_status = failed ? 'failed' : 'succeeded'
          connection.last_connection_test_at = '2026-11-20T12:00:00Z'
          state.source.connection_health = connection.last_connection_test_status
          state.source.last_connection_test_at = connection.last_connection_test_at
        }
        return json({
          success: !failed,
          checked_at: '2026-11-20T12:00:00Z',
          error_code: failed ? 'authentication_failed' : null,
          latency_ms: 20,
        })
      }
      if (request.method() === 'POST' && path === '/source-systems') {
        writes.push(path)
        Object.assign(state.source, request.postDataJSON())
        return json(state.source)
      }
      // Soda reuses the ordinary Source System schedule on create and atomic edit.
      if (path === '/source-systems/1/schedule') {
        if (request.method() === 'PUT') {
          writes.push(path)
          schedule = {
            ...request.postDataJSON(),
            source_system_id: 1,
            next_run_at: '2026-11-21T14:00:00Z',
            updated_at: '2026-11-21T13:00:00Z',
          }
        }
        return schedule ? json(schedule) : route.fulfill({ status: 404 })
      }
      if (path === '/source-systems/1/setup' && request.method() === 'PUT') {
        const payload = request.postDataJSON()
        expect(payload.connection).toBeNull()
        expect(payload).not.toHaveProperty('lineage')
        schedule = { ...schedule, ...payload.schedule }
        return json(state.source)
      }
      if (path === '/source-systems/1/connection') {
        if (request.method() === 'PUT') {
          writes.push(path)
          const settings = request.postDataJSON()
          expect(settings).not.toHaveProperty('connection_options_json')
          delete settings.password
          connection = {
            ...settings,
            id: 1,
            source_system_id: 1,
            credentials_configured: true,
            connection_options_json: null,
            credential_version: 1,
            last_connection_test_at: null,
            last_connection_test_status: null,
            last_connection_test_message: null,
            created_at: '2026-11-20T12:00:00Z',
            updated_at: '2026-11-20T12:00:00Z',
          }
        }
        return json(connection)
      }
      return route.fallback()
    })
    await page.goto('/#admin/technical-metadata/source-systems/create')
    await page.locator('#source-system-type').click()
    await page.getByRole('option', { name: 'Soda Data Cloud', exact: true }).click()
    await page.locator('#source-system-name').fill('Soda Data Cloud')
    await page.locator('#source-system-code').fill('soda_cloud')
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Soda Data Cloud connection' })).toBeVisible()
    await expect(page.locator('#source-connection-port')).toHaveValue('443')
    await expect(page.getByLabel('API Key ID', { exact: false })).toBeVisible()
    await expect(page.getByLabel('API Key Secret *', { exact: true })).toBeVisible()
    await expect(page.locator('#source-connection-database')).toHaveCount(0)
    const automatic = page.getByRole('region', { name: 'Automatic scanning', exact: true })
    const toggle = automatic.getByRole('checkbox', { name: /Enable automatic scans/ })
    await expect(toggle).not.toBeChecked()
    await expect(automatic.getByText(/Soda runs the underlying checks/)).toBeVisible()
    await expect(page.locator('#connector-sidebar-title')).toHaveText('Soda Data Cloud')
    await page.locator('#source-connection-host').fill('https://cloud.soda.io/')
    await expect(page.getByRole('alert')).toContainText('without a URL scheme')
    await page.locator('#source-connection-host').fill('cloud.soda.io')
    await page.locator('#source-connection-username').fill('synthetic-id')
    await expect(page.getByRole('button', { name: 'Test connection', exact: true })).toBeDisabled()
    await page.locator('#source-connection-password').fill('synthetic-secret')
    await page.getByRole('button', { name: 'Test connection', exact: true }).click()
    await expect(page.locator('.source-test')).toContainText('Connection failed')
    await expect(page.locator('.source-test')).toContainText('API Key ID and API Key Secret')
    await expect(page.getByRole('button', { name: 'Load Soda datasources' })).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: 'Create source system', exact: true }),
    ).toBeDisabled()
    await page.screenshot({
      path: `${evidence}/soda-connection-error-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    failed = false
    await page.getByRole('button', { name: 'Test connection', exact: true }).click()
    await expect(page.locator('.source-test')).toContainText('Connection successful')
    await toggle.check()
    await automatic.getByLabel('Polling interval *', { exact: true }).fill('60')
    await page.screenshot({
      path: `${evidence}/soda-connection-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    await page.getByRole('button', { name: 'Create source system', exact: true }).click()
    if (width === 1440 && theme === 'light') {
      await expect(page.getByRole('alert')).toContainText('Connection settings were saved')
      await page.getByRole('button', { name: 'Retry saved connection test' }).click()
    }
    await expect(page.getByRole('heading', { name: 'New checks over time' })).toBeVisible()
    await expect(
      page.getByRole('heading', { name: 'No quality checks imported yet' }),
    ).toBeVisible()
    await page.screenshot({
      path: `../test-results/soda-quality-overview/empty-${width}-${theme}.png`,
      fullPage: true,
    })
    expect(providerReads).toBe(0)
    expect(connection.connection_options_json).toBeNull()
    expect(connection.last_connection_test_status).toBe('succeeded')
    await page
      .locator('.technical-metadata-tabs')
      .getByRole('link', { name: 'Catalog mapping' })
      .click()
    await expect(page).toHaveURL(/\/catalog-mapping$/)
    await expect(page.getByRole('heading', { name: 'Catalog mapping', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Save catalog mapping' })).toBeDisabled()
    failed = true
    await page.getByRole('button', { name: 'Load Soda datasources', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('Soda metadata authentication failed')
    failed = false
    async function addTarget(name) {
      await page.getByRole('button', { name: 'Add connection' }).click()
      await page.locator('#soda-add-connection').click()
      await page.getByRole('option', { name, exact: true }).click()
    }
    const configure = (name) =>
      page
        .getByRole('row')
        .filter({ hasText: name })
        .getByRole('button', { name: 'Configure catalogs' })
    const picker = page.getByRole('dialog', { name: 'Select catalogs' })
    const search = picker.getByLabel('Search catalogs')
    const apply = picker.getByRole('button', { name: 'Apply selection' })
    await addTarget('UC · Banking Dev')
    await addTarget('UC · Corporate Dev')
    await configure('UC · Banking Dev').click()
    await expect(picker).toContainText('55 available catalogs')
    await expect(picker.getByRole('checkbox')).toHaveCount(50)
    await picker.getByRole('checkbox', { name: 'bank_frtdl_dev', exact: true }).check()
    await search.fill('finance')
    await picker.getByRole('checkbox', { name: 'finance', exact: true }).check()
    await apply.click()
    await expect(configure('UC · Banking Dev')).toBeFocused()
    await configure('UC · Corporate Dev').click()
    const finance = picker.getByRole('checkbox', { name: 'finance', exact: true })
    const info = picker.getByRole('button', { name: 'Why is finance unavailable?' })
    await expect(finance).toBeDisabled()
    await info.focus()
    await expect(info).toHaveAccessibleDescription(/already selected in.*Banking Dev/)
    const hint = picker.locator('.soda-catalog-picker__explanation')
    await info.hover()
    await expect(hint).toHaveCSS('opacity', '1')
    await info.click()
    await expect(info).toHaveAttribute('aria-expanded', 'true')
    await expect(hint).toHaveCSS('opacity', '1')
    await page.screenshot({
      path: `${evidence}/soda-picker-${width}-${theme}.png`,
      animations: 'disabled',
    })
    await picker.getByRole('checkbox', { name: 'treasury', exact: true }).check()
    await picker.press('Escape')
    await configure('UC · Corporate Dev').click()
    await expect(picker.getByRole('checkbox', { name: 'treasury', exact: true })).not.toBeChecked()
    await picker.getByRole('button', { name: 'Cancel' }).click()
    await configure('UC · Banking Dev').click()
    await picker.getByRole('button', { name: 'Selected (2)' }).click()
    await finance.click()
    await expect(finance).toHaveCount(0)
    await apply.click()
    await configure('UC · Corporate Dev').click()
    await expect(finance).toBeEnabled()
    await finance.check()
    await apply.click()
    await expect(page.getByText('2 connections · 2 catalogs selected')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Save catalog mapping' })).toBeDisabled()
    await page.getByRole('button', { name: 'Load Soda datasources', exact: true }).click()
    await page.getByRole('checkbox', { name: 'bnkfrtdl-dev (bnkfrtdldev)' }).check()
    await page.getByRole('checkbox', { name: 'corporate finance (corporatefinancedev)' }).check()
    await page.getByRole('button', { name: 'Test mapping', exact: true }).click()
    const mappingPreview = page.getByRole('region', { name: 'Soda mapping preview' })
    await expect(mappingPreview.getByRole('button', { name: 'Preview import' })).toHaveCount(0)
    await expect(mappingPreview).toContainText('Mapped')
    await expect(mappingPreview.getByRole('columnheader')).toHaveText([
      'Soda datasource',
      'Target Unity Catalog connection',
      'Target catalog',
      'Status',
    ])
    await expect(mappingPreview.getByRole('cell')).toHaveText([
      'bnkfrtdldev',
      'UC · Banking Dev',
      'bank_frtdl_dev',
      'Mapped',
      'corporatefinancedev',
      'UC · Corporate Dev',
      'finance',
      'Mapped',
    ])
    await expect(mappingPreview.getByRole('link', { name: 'bank_frtdl_dev' })).toHaveAttribute(
      'href',
      '#assets/5920',
    )
    await page.getByRole('button', { name: 'Test mapping', exact: true }).hover()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({
      path: `${evidence}/soda-catalog-mapping-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    failed = true
    await page.getByRole('button', { name: 'Save catalog mapping' }).click()
    await expect(page.getByRole('alert')).toContainText('Mapping could not be verified')
    failed = false
    await page.getByRole('button', { name: 'Save catalog mapping' }).click()
    await expect(page.getByText('Catalog mapping saved.', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Scan quality', exact: true })).toBeEnabled()
    expect(connection.last_connection_test_status).toBe('succeeded')
    await page.reload()
    await expect(page.getByRole('region', { name: 'Saved Soda mappings' })).toContainText(
      'UC · Corporate Dev',
    )
    await page.getByRole('link', { name: 'Settings', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible()
    // Saved credentials and mapping links are available from the Connection side panel.
    await page.getByRole('button', { name: 'View details for Connection' }).click()
    await expect(page.getByRole('dialog', { name: 'Connection' })).toBeVisible()
    await expect(page.getByText('Configured (stored securely)', { exact: true })).toBeVisible()
    await expect(page.getByText('synthetic-id', { exact: true })).toBeVisible()
    expect(connection.connection_options_json.catalog_asset_ids).toEqual({
      [bankId]: 5920,
      [financeId]: 5930,
    })
    await expect(
      page.getByRole('link', { name: '2 Unity Catalog connections', exact: true }),
    ).toBeVisible()
    const readsAfterConfiguration = providerReads
    await expect(page.getByRole('link', { name: 'Data Sources', exact: true })).toHaveCount(0)
    await page.getByRole('link', { name: '2 Unity Catalog connections', exact: true }).click()
    await expect(page).toHaveURL(/\/catalog-mapping$/)
    await expect(page.getByRole('link', { name: 'bank_frtdl_dev', exact: true })).toHaveAttribute(
      'href',
      '#assets/5920',
    )
    await page.getByRole('link', { name: 'bank_frtdl_dev', exact: true }).focus()
    await expect(page.getByRole('link', { name: 'bank_frtdl_dev', exact: true })).toBeFocused()
    const savedMappings = page.getByRole('region', { name: 'Saved Soda mappings' })
    await expect(savedMappings.getByRole('columnheader')).toHaveText([
      'Soda datasource',
      'Target Unity Catalog connection',
      'Target catalog',
      'Status',
      'Actions',
    ])
    await expect(savedMappings.getByRole('cell').first()).toHaveText('bnkfrtdldev')
    await expect(savedMappings.getByRole('cell').nth(2)).toContainText('bank_frtdl_dev')
    await expect(savedMappings.getByRole('cell').nth(3)).toHaveText('Mapped')
    const rowActions = savedMappings.getByRole('row').filter({ hasText: 'bnkfrtdldev' })
    for (const name of ['Preview import', 'Reconcile checks']) {
      const bounds = await rowActions.getByRole('button', { name, exact: true }).boundingBox()
      expect(bounds?.height).toBe(32)
    }
    await expect(savedMappings.getByText('bnkfrtdldev', { exact: true })).toHaveAttribute(
      'title',
      bankId,
    )
    await page.screenshot({
      path: `${evidence}/saved-mappings-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    failed = true
    await page.reload()
    await expect(page.getByRole('link', { name: 'bank_frtdl_dev', exact: true })).toBeVisible()
    expect(providerReads).toBe(readsAfterConfiguration)
    localFailed = true
    await page.reload()
    await expect(page.getByRole('alert')).toContainText('Saved catalog lookup unavailable')
    await expect(savedMappings).toHaveCount(0)
    localFailed = false
    await page.getByRole('button', { name: 'Retry', exact: true }).click()
    await expect(savedMappings).toContainText('bank_frtdl_dev')
    mapped = false
    await page.reload()
    await expect(savedMappings).toContainText('Not mapped')
    await expect(
      savedMappings.getByRole('row').filter({ hasText: 'bnkfrtdldev' }).getByRole('button'),
    ).toHaveCount(0)
    await expect(page.getByRole('link', { name: 'bank_frtdl_dev', exact: true })).toHaveCount(0)
    await page.screenshot({
      path: `${evidence}/saved-mappings-unmapped-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    await page.getByRole('checkbox', { name: /No catalog mapped.*bnkfrtdldev/ }).click()
    await expect(page.getByRole('dialog', { name: 'Unselect datasource?' })).toHaveCount(0)
    await expect(page.getByText('Unsaved catalog mapping changes.')).toBeVisible()
    mapped = true
    await page.reload()
    await expect(page.getByRole('link', { name: 'bank_frtdl_dev', exact: true })).toBeVisible()
    expect(providerReads).toBe(readsAfterConfiguration)
    const previewButton = savedMappings
      .getByRole('row')
      .filter({ hasText: 'bnkfrtdldev' })
      .getByRole('button', { name: 'Preview import', exact: true })
    await previewButton.focus()
    await previewButton.press('Enter')
    const importPreview = page.getByRole('region', { name: 'Import preview', exact: true })
    await expect(importPreview.getByRole('status')).toContainText('Reading Soda checks')
    releasePreview()
    await expect(importPreview).toContainText('Column not found')
    await expect(importPreview).toContainText('Already imported')
    await expect(importPreview).toContainText('mapped Business Rule unavailable')
    await mkdir('../test-results/soda-import-preview', { recursive: true })
    await page.screenshot({
      path: `../test-results/soda-import-preview/preview-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    const closePreview = page.getByRole('button', { name: 'Close preview', exact: true })
    await closePreview.click()
    previewState = 'empty'
    await previewButton.click()
    await expect(importPreview).toContainText('No Soda checks found for this catalog')
    await closePreview.click()
    previewState = 'error'
    await previewButton.click()
    await expect(importPreview.getByRole('alert')).toContainText('Soda is unavailable')
    await closePreview.click()
    const reconcile = savedMappings
      .getByRole('row')
      .filter({ hasText: 'bnkfrtdldev' })
      .getByRole('button', { name: 'Reconcile checks', exact: true })
    const reconciliation = page.getByRole('region', { name: 'Reconcile checks', exact: true })
    const closeReconciliation = page.getByRole('button', { name: 'Close reconciliation' })
    const retire = reconciliation.getByRole('button', { name: 'Retire missing checks' })
    reconcileMode = 'error'
    await reconcile.click()
    await expect(reconciliation.getByRole('alert')).toContainText('Soda inventory is incomplete')
    await expect(retire).toHaveCount(0)
    await closeReconciliation.click()
    reconcileMode = 'missing'
    await reconcile.focus()
    await reconcile.press('Enter')
    await expect(reconciliation).toContainText('Legacy customer check')
    await mkdir('../test-results/soda-reconciliation', { recursive: true })
    await page.screenshot({
      path: `../test-results/soda-reconciliation/review-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    await retire.click()
    const retirementDialog = page.getByRole('dialog', { name: 'Retire checks?' })
    await expect(retirementDialog).toContainText('evaluation history')
    await retirementDialog.getByRole('button', { name: 'Cancel' }).click()
    expect(retireRequests).toBe(0)
    await retire.click()
    await retirementDialog.getByRole('button', { name: 'Retire checks', exact: true }).click()
    await expect(reconciliation.getByRole('status')).toContainText('1 check retired')
    expect(retireRequests).toBe(1)
    await closeReconciliation.click()
    await reconcile.click()
    await expect(reconciliation).toContainText('No missing checks found')
    await closeReconciliation.click()
    await expect(page.getByRole('button', { name: 'Scan metadata' })).toHaveCount(0)
    await expect(page.getByRole('link', { name: 'Filter Groups' })).toHaveCount(0)
    await page.getByRole('button', { name: 'Scan quality', exact: true }).click()
    const qualityDialog = page.getByRole('dialog')
    await expect(qualityDialog).toContainText('Quality scan progress')
    await expect(qualityDialog).toContainText('Results saved')
    await expect(qualityDialog).toContainText('Completed successfully')
    await expect(qualityDialog).not.toContainText('Processed scopes')
    await mkdir('../test-results/soda-scanning', { recursive: true })
    await page.screenshot({
      path: `../test-results/soda-scanning/quality-progress-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    await qualityDialog.getByRole('button', { name: 'Close Quality scan progress' }).click()
    await page.getByRole('link', { name: 'Scan history', exact: true }).click()
    await expect(page.getByRole('region', { name: 'Scan history' })).toContainText('Results saved')
    await page.getByRole('button', { name: 'Toggle details for scan 55' }).click()
    await expect(page.getByRole('region', { name: 'Scan history' })).toContainText(
      'Unmapped checks',
    )
    await page.screenshot({
      path: `../test-results/soda-scanning/quality-history-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    await page.getByRole('link', { name: 'Overview', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'New checks over time' })).toBeVisible()
    await expect(page.locator('.source-dashboard-kpis')).toContainText('Quality checks3')
    await expect(page.locator('.source-additions-total')).toContainText('+3')
    await expect(page.locator('.source-recent-scans')).toContainText('Results saved')
    await expect(page.locator('.source-dashboard')).not.toContainText('New assets')
    await expect(page.locator('.source-composition')).toContainText('Duplicates skipped')
    await page.screenshot({
      path: `../test-results/soda-quality-overview/populated-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByLabel('Scan statistics period').selectOption('7')
    await expect(page.locator('.source-composition')).toContainText('last 7 days')
    expect(state.periods.at(-1)).toBe(7)
    overviewFailed = true
    await page.getByLabel('Scan statistics period').selectOption('90')
    await expect(page.getByRole('alert')).toContainText('Unable to load scan statistics')
    await page.screenshot({
      path: `../test-results/soda-quality-overview/error-${width}-${theme}.png`,
      fullPage: true,
    })
    overviewFailed = false
    await page.getByRole('button', { name: 'Retry statistics' }).click()
    await expect(page.locator('.source-additions-total')).toContainText('+3')
    expect(writes).toEqual([
      '/source-systems',
      '/source-systems/1/connection',
      '/source-systems/1/schedule',
      '/source-systems/1/sync',
    ])
    expect(await page.locator('body').innerText()).not.toContain('synthetic-secret')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({
      path: `${evidence}/soda-settings-overview-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    await page.getByRole('link', { name: 'Settings', exact: true }).click()
    await expect(automatic).toContainText('60 minutes')
    await mkdir('../test-results/soda-scheduling', { recursive: true })
    await automatic.screenshot({
      path: `../test-results/soda-scheduling/settings-${width}-${theme}.png`,
      animations: 'disabled',
    })
    failed = false
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(page.locator('#source-connection-host')).toHaveValue('cloud.soda.io')
    await expect(page.locator('#source-connection-username')).toHaveValue('synthetic-id')
    await expect(page.locator('#source-connection-password')).toHaveValue('')
    await expect(page.locator('#source-connection-password')).toHaveAttribute(
      'placeholder',
      'Stored credential configured',
    )
    await expect(toggle).toBeChecked()
    await expect(automatic.getByLabel('Polling interval *', { exact: true })).toHaveValue('60')
    await expect(page.getByRole('button', { name: 'Add connection' })).toHaveCount(0)
    await page.getByRole('button', { name: 'Test connection', exact: true }).click()
    await expect(page.locator('.source-test')).toContainText('Connection successful')
    await toggle.uncheck()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await page.getByRole('link', { name: 'Settings', exact: true }).click()
    await expect(automatic.getByText('Schedule off', { exact: true })).toBeVisible()
    await page.goto('/#admin/technical-metadata/source-systems/1/catalog-mapping')
    await expect(page.getByText('2 connections · 2 catalogs selected')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Clear mapping' })).toHaveCount(0)
    const bankMapping = page
      .getByRole('region', { name: 'Saved Soda mappings' })
      .getByRole('row')
      .filter({ hasText: 'bnkfrtdldev' })
    const breakButton = bankMapping.getByRole('button', { name: 'Break mapping', exact: true })
    await breakButton.click()
    const breakDialog = page.getByRole('dialog', { name: 'Break mapping?' })
    await expect(breakDialog).toContainText('permanently removed')
    await page.screenshot({
      path: `${evidence}/break-mapping-${width}-${theme}.png`,
      animations: 'disabled',
    })
    await breakDialog.getByRole('button', { name: 'Cancel' }).click()
    await expect(breakButton).toBeFocused()
    expect(connection.connection_options_json.catalog_asset_ids[bankId]).toBe(5920)
    await breakButton.click()
    await breakDialog.getByRole('button', { name: 'Break mapping', exact: true }).click()
    await expect(page.getByText('Soda mapping broken and imported evidence removed.')).toBeVisible()
    await expect(bankMapping).toHaveCount(0)
    expect(connection.connection_options_json.catalog_asset_ids).toEqual({
      [financeId]: 5930,
    })
    await configure('UC · Corporate Dev').click()
    await finance.click()
    const catalogWarning = page.getByRole('dialog', { name: 'Unselect catalog?' })
    await expect(catalogWarning).toContainText('When you save')
    await page.screenshot({
      path: `${evidence}/unselect-catalog-${width}-${theme}.png`,
      animations: 'disabled',
    })
    await catalogWarning.getByRole('button', { name: 'Cancel' }).click()
    await expect(finance).toBeChecked()
    await expect(finance).toBeFocused()
    await finance.click()
    await catalogWarning.getByRole('button', { name: 'Unselect catalog', exact: true }).click()
    await expect(finance).not.toBeChecked()
    await picker.getByRole('button', { name: 'Cancel' }).click()

    await page.getByRole('button', { name: 'Load Soda datasources', exact: true }).click()
    const datasource = page.getByRole('checkbox', { name: /corporatefinancedev|corporate finance/ })
    await expect(datasource).toBeChecked()
    await datasource.click()
    const datasourceWarning = page.getByRole('dialog', { name: 'Unselect datasource?' })
    await expect(datasourceWarning).toContainText('permanently remove')
    await page.screenshot({
      path: `${evidence}/unselect-datasource-${width}-${theme}.png`,
      animations: 'disabled',
    })
    await datasourceWarning.getByRole('button', { name: 'Cancel' }).click()
    await expect(datasource).toBeChecked()
    await expect(datasource).toBeFocused()
    await datasource.click()
    await datasourceWarning
      .getByRole('button', { name: 'Unselect datasource', exact: true })
      .click()
    await expect(datasource).not.toBeChecked()
    await expect(
      page.getByText('Saving will permanently remove imported Soda evidence for 1 mapping.'),
    ).toBeVisible()
    expect(connection.connection_options_json.catalog_asset_ids).toEqual({ [financeId]: 5930 })
    await page.getByRole('button', { name: 'Save catalog mapping', exact: true }).click()
    await expect(page.getByText('Catalog mapping saved.')).toBeVisible()
    expect(connection.connection_options_json.catalog_asset_ids).toEqual({})
    expect(connection.last_connection_test_status).toBe('succeeded')
    expect(browserErrors).toEqual([])
  })
}
