import { mkdir } from 'node:fs/promises'
import connectorProfiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import defaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

// Controlled UI contracts isolate rendering and button behavior from development scans.
const source = {
  connector_configuration: connectorProfiles[1],
  id: 42,
  code: 'ui_catalogs',
  name: 'Unity Catalog',
  source_type: 'unity_catalog',
  is_active: true,
  asset_count: 0,
  application_domain_id: null,
  data_domain_id: null,
  application_owner_id: null,
  description: null,
  created_at: '',
  updated_at: '',
  connection_configured: true,
  connection_health: 'succeeded',
  asset_counts: {},
  latest_sync_run: null,
}
const policy = {
  id: 2,
  source_system_id: 42,
  version: 2,
  revision: 1,
  status: 'draft',
  catalog_review_enabled: true,
  default_scan_action: 'exclude',
  unmatched_domain_action: 'unassigned',
  scope_rules: [],
  domain_rules: [],
  created_at: '',
  updated_at: '',
}
async function fixture(page) {
  const state = {
    editor: { revision: 0, base_policy_revision: 1, content: null },
    saved: 0,
    connectionConfigured: true,
    discovered: 0,
    inventoryReady: false,
    discoveryGate: null,
    query: [],
    failed: false,
    policy: structuredClone(policy),
    catalog: 'banking_data',
    decisionGate: null,
    decisionsStarted: 0,
  }
  state.deferDiscovery = () => {
    state.discoveryGate = new Promise((resolve) => {
      state.releaseDiscovery = () => {
        state.discoveryGate = null
        resolve()
      }
    })
  }
  state.deferDecisions = () => {
    state.decisionGate = new Promise((resolve) => {
      state.releaseDecisions = () => {
        state.decisionGate = null
        resolve()
      }
    })
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname
    const json = (value) => route.fulfill({ json: value })
    if (path === '/api/auth/session')
      return json({
        id: 1,
        username: 'controlled.admin',
        role: 'admin',
        firstname: 'UI',
        lastname: 'Administrator',
        roles_and_responsibilities: [],
      })
    if (path.includes('/authorization/capabilities'))
      return json({ edit: true, create: true, manage: true, scan: true })
    if (path === '/api/source-systems/code-availability')
      return json({
        code: url.searchParams.get('code'),
        available: url.searchParams.get('code') !== 'already_registered',
      })
    if (path === '/api/source-systems') return json({ items: [source], total: 1 })
    if (path.endsWith('/filter-options'))
      return json({
        source_types: [{ code: 'unity_catalog', name: 'Unity Catalog' }],
        connector_configurations: connectorProfiles,
        environments: [],
        data_domains: [],
      })
    if (path.endsWith('/management-options'))
      return json({ can_create: true, allow_no_application_domain: true, application_domains: [] })
    if (path === '/api/source-systems/42/setup') {
      state.saved++
      state.connectionConfigured = true
      state.setup = request.postDataJSON()
      state.connection = state.setup.connection
      return json(source)
    }
    if (path.endsWith('/catalog-discovery')) {
      state.discovered++
      if (state.discoveryGate) await state.discoveryGate
      if (state.failed)
        return route.fulfill({
          status: 502,
          json: { detail: 'Unable to fetch catalogs. Check connection permissions and retry.' },
        })
      state.inventoryReady = true
      return json({
        id: 25,
        status: 'succeeded',
        job_kind: 'discovery',
        containers_discovered: 1,
        assets_created: 0,
        assets_discovered: 0,
        conflicts: 0,
      })
    }
    if (path.endsWith('/catalog-editor')) {
      if (request.method() === 'PUT') {
        const data = request.postDataJSON()
        state.editor = { ...data, revision: state.editor.revision + 1 }
      }
      return json(state.editor)
    }
    if (path.endsWith('/catalog-review/preview'))
      return json({
        revision: state.policy.revision,
        matching: 1,
        newly_resolved: 1,
        already_resolved: 0,
        conflicts: 0,
        blocked: 0,
        leaving_assets: 0,
        domain_changes: 0,
        offset: 0,
        limit: 10,
        items: [
          {
            id: 1,
            name: state.catalog,
            before: 'needs_review',
            after: 'included',
            explanation: [],
          },
        ],
      })
    if (path.endsWith('/catalog-review') && request.method() === 'POST') {
      const operation = request.postDataJSON(),
        previous = structuredClone(state.policy)
      if (operation.operation === 'upsert') {
        const key = operation.key ?? '12345678-1234-1234-1234-123456789012',
          rule = operation.rule
        state.policy.scope_rules = [
          {
            ...rule,
            key: undefined,
            logical_key: key,
            kind: 'catalog',
            pattern: rule.expression || state.catalog,
            match: rule.match ?? 'exact',
            enabled: true,
          },
        ]
        state.policy.domain_rules =
          rule.action === 'include'
            ? [
                {
                  ...state.policy.scope_rules[0],
                  action: rule.domain_kind,
                  domain_id: rule.domain_id,
                },
              ]
            : []
      } else if (operation.operation === 'restore')
        state.policy = { ...state.policy, ...operation.restore }
      else if (operation.operation === 'delete') {
        state.policy.scope_rules = []
        state.policy.domain_rules = []
      } else state.policy.catalog_review_enabled = true
      state.policy.revision++
      return json({ policy: state.policy, previous, impact: { matching: 1, newly_resolved: 1 } })
    }
    if (path.endsWith('/catalog-review') || path.endsWith('/catalog-review/snapshot')) {
      // Setup fetches one complete inventory. Validation projects the candidate without saving it.
      const snapshot = path.endsWith('/snapshot')
      const candidate =
        (snapshot && request.method() === 'POST' && request.postDataJSON().restore) || state.policy
      state.decisionsStarted++
      if (state.decisionGate) await state.decisionGate
      state.query.push(Object.fromEntries(url.searchParams))
      const scope = candidate.scope_rules[0],
        domain = candidate.domain_rules[0]
      const stateName = scope
        ? scope.action === 'exclude'
          ? 'excluded'
          : 'included'
        : 'needs_review'
      const all = state.inventoryReady ? 1 : 0
      const category = url.searchParams.get('category')
      const items =
        all && (snapshot || category === 'all' || category === stateName)
          ? [
              {
                id: 1,
                name: state.catalog,
                identity: `unity_catalog://ui_catalogs/${state.catalog}`,
                state: stateName,
                decision: {
                  eligible: stateName === 'included',
                  domain_kind: domain?.action ?? 'unassigned',
                  domain_id: domain?.domain_id,
                  explanation: ['Controlled catalog decision'],
                },
              },
            ]
          : []
      return json({
        policy: state.policy,
        enabled: true,
        counts: {
          all,
          resolved: scope ? all : 0,
          included: stateName === 'included' ? all : 0,
          excluded: stateName === 'excluded' ? all : 0,
          needs_review: stateName === 'needs_review' ? all : 0,
          conflicts: 0,
        },
        items,
        total: items.length,
        rules: scope
          ? [
              {
                key: scope.logical_key,
                name: scope.name,
                action: scope.action,
                match: scope.match,
                expression: scope.pattern,
                names: [scope.pattern],
                domain_kind: domain?.action,
                domain_id: domain?.domain_id,
                matching_catalogs: all,
              },
            ]
          : [],

        domains: [{ id: 2, name: 'Finance' }],
        allow_shared: true,
        allow_unassigned: true,
      })
    }
    if (path.endsWith('/containers')) {
      state.decisionsStarted++
      if (state.decisionGate) await state.decisionGate
      state.query.push(Object.fromEntries(url.searchParams))
      const items = state.inventoryReady
        ? [
            {
              id: 1,
              name: state.catalog,
              qualified_name: `ui_catalogs.${state.catalog}`,
              kind: 'catalog',
              state: 'pending',
              parent_id: null,
              canonical_identity: `ui_catalogs.${state.catalog}`,
              decision: {
                eligible: false,
                domain_kind: state.policy.domain_rules.length ? 'domain' : 'unassigned',
                domain_id: state.policy.domain_rules.length ? 2 : null,
                pending: true,
                explanation: ['No inclusion rule'],
              },
              status: 'pending',
              pending_review: true,
              pending_reason: 'review',
              domain_action: 'unassigned',
              domain_name: null,
              assignment_source: 'Default',
              explanation: 'No inclusion rule',
              reasons: ['No inclusion rule'],
              children_count: 0,
              catalog_only: true,
              enumeration_complete: false,
              newly_discovered: true,
            },
          ]
        : []
      return json({
        items,
        total: items.length,
        summary: {
          included: 0,
          excluded: 0,
          pending: items.length,
          conflicting: 0,
          unmapped: 0,
          newly_discovered: items.length,
        },
        domain_summary: [],
      })
    }
    if (path === '/api/domains') return json([{ id: 2, name: 'Finance' }])
    if (path === '/api/source-systems/42/scan-policies/2' && request.method() === 'PUT') {
      state.policy = {
        ...state.policy,
        ...request.postDataJSON(),
        revision: state.policy.revision + 1,
      }
      return json(state.policy)
    }
    if (path.endsWith('/scan-policies')) return json([state.policy])
    if (/\/connection\/test(?:-draft)?$/.test(path))
      return json({ success: true, checked_at: '2026-11-09T10:00:00Z', latency_ms: 5 })
    if (path.endsWith('/connection'))
      return json(
        state.connectionConfigured
          ? {
              id: 1,
              source_system_id: 42,
              connector_type: 'unity_catalog',
              host: state.connection?.host ?? 'localhost',
              port: 8081,
              username: '',
              credentials_configured: false,
              is_enabled: true,
              connection_options_json: { protocol: 'http', authentication: 'none' },
            }
          : null,
      )
    if (path.endsWith('/lineage-settings') || path.includes('/lineage-capabilities/'))
      return json({
        import_lineage: false,
        provider: 'native',
        capability: {
          supported: false,
          fixture_available: true,
          reason: 'Native lineage unavailable',
        },
      })
    if (path.endsWith('/schedule')) return route.fulfill({ status: 404, json: {} })
    if (path.endsWith('/sync-runs')) return json({ items: [], total: 0 })
    if (path === '/api/source-systems/42') return json(source)
    return json([])
  })
  await privateAccessMode(page)
  return state
}
for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Unity catalog scope ${width} ${theme}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    await page.route('**/api/source-systems/42/connection', (route) =>
      route.fulfill({
        json: {
          id: 1,
          source_system_id: 42,
          connector_type: 'unity_catalog',
          host: 'workspace.azuredatabricks.net',
          port: 443,
          username: '',
          credentials_configured: true,
          is_enabled: true,
          connection_options_json: { protocol: 'https', authentication: 'bearer' },
        },
      }),
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    const optionalSettings = page.getByRole('button', { name: /^Optional settings/ })
    const scanScope = page.locator('.unity-scan-scope')
    const scanAll = scanScope.getByRole('checkbox', { name: 'Scan all catalogs and assets' })
    await expect(optionalSettings).toBeVisible()
    await expect(scanAll).toBeVisible()
    await expect(scanAll).not.toBeChecked()
    const credentials = await page.locator('.source-auth-row--unity').boundingBox()
    const scope = await scanScope.boundingBox()
    const optional = await optionalSettings.boundingBox()
    expect(scope.y).toBeGreaterThanOrEqual(credentials.y + credentials.height)
    expect(optional.y).toBeGreaterThanOrEqual(scope.y + scope.height)
    await scanAll.focus()
    await page.keyboard.press('Space')
    await expect(scanAll).toBeChecked()
    await page.locator('.source-form').screenshot({ path: testInfo.outputPath('scan-scope.png') })
    await page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
      .click()
    await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect
      .poll(() => state.setup?.connection.connection_options_json.scan_all_catalogs)
      .toBe(true)
    expect(state.setup.connection).not.toHaveProperty('password')
  })

  test(`Unity REST connection optional settings ${width} ${theme}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    await page.route('**/api/source-systems/42/connection', (route) =>
      route.fulfill({
        json: {
          id: 1,
          source_system_id: 42,
          connector_type: 'unity_catalog',
          // A standalone REST endpoint retains inline settings; Databricks has its own settings dialog.
          host: 'catalog.example.test',
          port: 443,
          username: '',
          credentials_configured: true,
          is_enabled: true,
          connection_options_json: {
            protocol: 'https',
            authentication: 'bearer',
            include_view_definitions: true,
            request_starts_per_second: 10,
          },
        },
      }),
    )
    await page.route('**/api/source-systems/42/schedule', (route) =>
      route.fulfill({
        json: { is_enabled: true, interval_minutes: 1440, timezone: 'UTC' },
      }),
    )
    await page.route('**/api/source-systems/42/lineage-settings', (route) =>
      route.fulfill({
        json: {
          import_lineage: true,
          provider: 'native',
          fixture: null,
          capability: { supported: true, reason: 'Unity native lineage' },
        },
      }),
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    const panel = page.getByRole('region', { name: 'Optional settings', exact: true })
    const protocol = page.locator('#source-option-protocol')
    await expect(protocol).toBeVisible()
    await expect(protocol).toHaveCount(1)
    await expect(protocol).toContainText('HTTPS')
    await expect(page.getByText('Connector options', { exact: true })).toHaveCount(0)
    // Transport remains beside the endpoint on desktop and follows it on mobile.
    const fields = await Promise.all(
      ['source-connection-host', 'source-connection-port', 'source-option-protocol'].map((id) =>
        page.locator(`#${id}`).boundingBox(),
      ),
    )
    if (width > 700) {
      expect(fields[0].x).toBeLessThan(fields[1].x)
      expect(fields[1].x).toBeLessThan(fields[2].x)
      expect(Math.max(...fields.map(({ y }) => y))).toBeLessThan(
        Math.min(...fields.map(({ y, height }) => y + height)),
      )
    } else {
      expect(fields[0].y + fields[0].height).toBeLessThanOrEqual(fields[1].y)
      expect(fields[1].y + fields[1].height).toBeLessThanOrEqual(fields[2].y)
    }
    await expect(panel).toBeVisible()
    await expect(panel.locator('details')).not.toHaveAttribute('open')
    await expect(page.getByLabel('Request starts per second', { exact: true })).toBeHidden()
    await expect(page.getByLabel('Enable automatic scans', { exact: true })).toBeHidden()
    await mkdir('../test-results/unity-connection', { recursive: true })
    await page.locator('.source-form').screenshot({
      path: `../test-results/unity-connection/collapsed-${width}-${theme}.png`,
    })
    await panel.locator('summary').focus()
    await page.keyboard.press('Enter')
    await expect(panel.locator('details')).toHaveAttribute('open', '')
    await expect(
      page.getByRole('heading', { name: 'Unity Catalog (REST) connection' }),
    ).toBeVisible()
    await expect(page.getByText('Saved connection loaded', { exact: true })).toBeVisible()
    await protocol.click()
    await page.getByRole('option', { name: 'HTTP (local development)', exact: true }).click()
    await expect(protocol).toContainText('HTTP (local development)')
    await protocol.click()
    await page.getByRole('option', { name: 'HTTPS', exact: true }).click()
    for (const label of [
      'Collect view definitions',
      'Import declared lineage',
      'Enable automatic scans',
    ]) {
      await expect(page.getByRole('checkbox', { name: label, exact: true })).toHaveCount(1)
      await expect(panel.getByRole('checkbox', { name: label, exact: true })).toBeChecked()
    }
    await expect(page.getByRole('heading', { name: 'Scan settings', exact: true })).toHaveCount(0)
    await expect(page.getByLabel('Request starts per second', { exact: true })).toHaveCount(1)
    await expect(page.getByLabel('Polling interval *', { exact: true })).toHaveCount(1)
    await expect(page.locator('#source-connection-password')).toHaveValue('')
    await mkdir('../test-results/unity-connection', { recursive: true })
    await page.locator('.source-form').screenshot({
      path: `../test-results/unity-connection/step-two-${width}-${theme}.png`,
    })
    expect(await panel.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true)
    await page.getByLabel('Enable automatic scans', { exact: true }).uncheck()
    await expect(page.getByLabel('Polling interval *', { exact: true })).toBeDisabled()
    await page.getByLabel('Enable automatic scans', { exact: true }).check()
    await expect(page.getByLabel('Polling interval *', { exact: true })).toHaveValue('1440')
    await page.getByLabel('Polling interval *', { exact: true }).fill('120')
    await expect(panel.getByText('Every 2 hours', { exact: true })).toBeVisible()
    await panel.locator('summary').click()
    await expect(page.getByLabel('Polling interval *', { exact: true })).toBeHidden()
    await panel.locator('summary').click()
    await expect(page.getByLabel('Polling interval *', { exact: true })).toHaveValue('120')
    await page.getByRole('button', { name: 'Back', exact: true }).click()
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await panel.locator('summary').click()
    await expect(page.getByLabel('Polling interval *', { exact: true })).toHaveValue('120')
    await page.getByLabel('Request starts per second', { exact: true }).fill('12')
    await page.getByRole('checkbox', { name: 'Collect view definitions', exact: true }).uncheck()
    await page.getByRole('checkbox', { name: 'Import declared lineage', exact: true }).uncheck()
    await page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
      .click()
    await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await page.getByRole('link', { name: 'Mapping Catalogs', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Mapping Catalogs', exact: true })).toBeVisible()
    expect(state.setup.connection).not.toHaveProperty('password')
    expect(state.setup.connection.connection_options_json).toMatchObject({
      request_starts_per_second: 12,
      include_view_definitions: false,
    })
    expect(state.setup.schedule).toMatchObject({ is_enabled: true, interval_minutes: 120 })
    expect(state.setup.lineage).toMatchObject({ import_lineage: false, provider: 'native' })
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`catalog discovery and search layout ${width} ${theme}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await page.locator('#source-connection-host').fill('updated.localhost')
    await page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
      .click()
    state.deferDiscovery()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await page.getByRole('link', { name: 'Mapping Catalogs', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Mapping Catalogs', exact: true })).toBeVisible()
    expect(state.saved).toBe(1)
    const loadingDialog = page.getByRole('dialog', { name: 'Fetching catalogs...', exact: true })
    await expect(loadingDialog).toBeVisible()
    await expect(
      page.getByText(
        'No catalogs discovered yet. Discover catalogs to fetch names without importing assets.',
        { exact: true },
      ),
    ).not.toBeVisible()

    await loadingDialog.screenshot({ path: testInfo.outputPath(`loading-${width}-${theme}.png`) })
    state.releaseDiscovery()
    await expect(
      page
        .getByRole('region', { name: 'Catalog worklist' })
        .getByText('banking_data', { exact: true }),
    ).toBeVisible()
    expect(state.discovered).toBe(1)
    const requests = state.decisionsStarted
    const search = page.getByRole('searchbox', { name: 'Search catalogs', exact: true })
    const control = page.locator('.scan-search')
    await search.focus()
    const geometry = await search.evaluate((input) => {
      const box = input.getBoundingClientRect(),
        parent = input.parentElement.getBoundingClientRect(),
        icon = input.previousElementSibling.getBoundingClientRect()
      return {
        border: getComputedStyle(input).borderWidth,
        outline: getComputedStyle(input.parentElement).outlineStyle,
        inside: box.right <= parent.right && box.left >= icon.right,
        centered: Math.abs((box.top + box.bottom) / 2 - (icon.top + icon.bottom) / 2) < 2,
      }
    })
    expect(geometry).toEqual({ border: '0px', outline: 'solid', inside: true, centered: true })

    await control.locator('..').screenshot({
      path: testInfo.outputPath(`search-${width}-${theme}.png`),
    })
    await page.screenshot({
      path: testInfo.outputPath(`mapping-${width}-${theme}.png`),
      fullPage: true,
    })
    const catalog = page.getByText('banking_data', { exact: true })
    await search.fill('no-matching-catalog')
    await expect(catalog).not.toBeVisible()
    await search.fill('banking')
    await expect(catalog).toBeVisible()
    expect(state.decisionsStarted).toBe(requests)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    state.failed = true
    await page.getByRole('button', { name: 'Refresh discovery', exact: true }).click()
    const errorDialog = page.getByRole('dialog', { name: "Couldn't fetch catalogs", exact: true })
    await expect(errorDialog).toBeVisible()
    await expect(errorDialog.getByRole('button', { name: 'Retry fetching' })).toBeEnabled()
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
  [1920, 1080, 'dark'],
]) {
  test(`duplicate code blocks setup ${width} ${theme}`, async ({ page }, testInfo) => {
    // Real form rendering uses controlled availability responses; database race checks run separately in MySQL.
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    state.connectionConfigured = false
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    const next = page.getByRole('button', { name: 'Next', exact: true })
    await expect(next).toBeEnabled()
    const code = page.locator('#source-system-code')
    await code.fill('already_registered')
    await expect(code).toHaveAttribute('aria-invalid', 'true')
    await expect(next).toBeDisabled()
    await expect(
      page.getByText('This code is already used by another source system.', { exact: true }),
    ).toBeVisible()
    expect(state.saved).toBe(0)
    await code.focus()
    await expect(code).toBeFocused()

    await page
      .locator('#source-system-code')
      .locator('..')
      .screenshot({ path: testInfo.outputPath(`duplicate-${width}-${theme}.png`) })
    await code.fill('available_local')
    await expect(code).not.toHaveAttribute('aria-invalid', 'true')
    await expect(next).toBeEnabled()
    await code.fill('ui_catalogs')
    await expect(next).toBeEnabled()
    await next.click()
    await page.locator('#source-connection-host').fill('localhost')
    await page.locator('#source-connection-port').fill('8081')
    // Unity keeps Protocol in the main connection row.
    await page.locator('#source-option-protocol').click()
    await page.getByRole('option', { name: 'HTTP (local development)', exact: true }).click()
    await page.locator('#source-authentication').click()
    await page.getByRole('option', { name: 'None (local server)', exact: true }).click()
    await page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
      .click()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await page.getByRole('link', { name: 'Mapping Catalogs', exact: true }).click()
    await expect.poll(() => state.saved).toBe(1)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`changing a catalog domain stays in place ${width} ${theme}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    // Hold the server decision request to expose table replacement independently of provider latency.
    const state = await fixture(page)
    state.catalog = 'archive_finance_2025'
    state.inventoryReady = true
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    await page.getByRole('link', { name: 'Mapping Catalogs', exact: true }).click()
    const editor = page.locator('.rule-editor-panel')
    await editor.getByRole('textbox', { name: 'Rule name', exact: true }).fill('Finance catalogs')
    await editor.getByRole('combobox', { name: 'Match type', exact: true }).selectOption('glob')
    await editor
      .getByRole('textbox', { name: 'Catalog name/expression', exact: true })
      .fill('archive*')
    await editor.getByRole('combobox', { name: 'Data domain', exact: true }).click()
    await page.getByRole('radio', { name: 'Finance', exact: true }).click()
    const original = await editor.elementHandle()
    const before = state.decisionsStarted
    await editor.getByRole('button', { name: 'Stage rule', exact: true }).click()
    expect(state.decisionsStarted).toBe(before)
    state.deferDecisions()
    try {
      await page.getByRole('button', { name: 'Validate staged rules', exact: true }).click()
      await expect.poll(() => state.decisionsStarted).toBeGreaterThan(before)
      expect(await original.evaluate((element) => element.isConnected)).toBe(true)
    } finally {
      state.releaseDecisions()
    }
    await expect(page.getByText('1 of 1 catalogs resolved', { exact: true })).toBeVisible()
    await expect(page.getByRole('tab', { name: /^Rules\s+1$/, exact: true })).toBeVisible()

    await page.getByRole('region', { name: 'Catalog resolution workspace' }).screenshot({
      path: testInfo.outputPath(`mapping-${width}-${theme}.png`),
    })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

test('automatic catalog failure stays on mappings and retries without setup', async ({ page }) => {
  // A failed direct request must not strand the user on an empty screen or restart a worker-backed job.
  const state = await fixture(page)
  state.failed = true
  await page.goto('/#admin/technical-metadata/source-systems/42/settings')
  await page.getByRole('link', { name: 'Mapping Catalogs', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Mapping Catalogs', exact: true })).toBeVisible()
  const errorDialog = page.getByRole('dialog', { name: "Couldn't fetch catalogs", exact: true })
  await expect(errorDialog).toBeVisible()
  const retry = errorDialog.getByRole('button', { name: 'Retry fetching', exact: true })
  await expect(retry).toBeEnabled()
  expect(state.discovered).toBe(1)
  state.failed = false
  await retry.click()
  await expect(
    page
      .getByRole('region', { name: 'Catalog worklist' })
      .getByText('banking_data', { exact: true }),
  ).toBeVisible()
  expect(state.discovered).toBe(2)
  expect(state.saved).toBe(0)
})

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`resuming setup never shows publication warnings ${width} ${theme}`, async ({
    page,
  }, testInfo) => {
    // Hold restoration of the saved editor until loading and warning states can be inspected.
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    let editorRequested = false
    let releaseEditor
    const editorReady = new Promise((resolve) => {
      releaseEditor = resolve
    })
    await page.route('**/catalog-editor', async (route) => {
      editorRequested = true
      await editorReady
      await route.fallback()
    })
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    try {
      await expect(
        page.getByRole('heading', { name: 'Review the basics', exact: true }),
      ).toBeVisible()
      expect(editorRequested).toBe(false)
      await expect(
        page.getByText(/The preview must be refreshed before publication/),
      ).not.toBeVisible()
      await expect(
        page.getByRole('heading', { name: 'Domain assignment preview', exact: true }),
      ).not.toBeVisible()
      await expect(
        page.getByRole('button', { name: 'Refresh preview', exact: true }),
      ).not.toBeVisible()
      await expect(
        page.getByRole('button', { name: 'Back to mappings', exact: true }),
      ).not.toBeVisible()

      await page.locator('.scan-workflow').screenshot({
        path: testInfo.outputPath(`loading-${width}-${theme}.png`),
      })
    } finally {
      releaseEditor()
    }
    await expect(
      page.getByRole('heading', { name: 'Review the basics', exact: true }),
    ).toBeVisible()
    await expect(page).toHaveURL(/source-systems\/42\/edit$/)
    await expect(page.locator('.source-tabs, .scan-steps, .metadata-editor__header')).toHaveCount(0)
    await expect(page.locator('details.source-additional')).toHaveAttribute('open')
    for (const id of [
      'name',
      'code',
      'type',
      'environment',
      'data-domain',
      'application-domain',
      'application-owner',
    ])
      await expect(page.locator(`#source-system-${id}`)).toBeDisabled()
    await expect(page.locator('#source-system-url')).toBeEnabled()
    await expect(page.locator('#source-system-description')).toBeEnabled()
    await expect(
      page.getByText(/The preview must be refreshed before publication/),
    ).not.toBeVisible()
    await expect(page.locator('#source-system-name')).toHaveValue('Unity Catalog')
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(page.locator('#source-connection-host')).toHaveValue('localhost')
    await expect(page.locator('#source-connection-port')).toHaveValue('8081')
    await expect(page.locator('#source-authentication')).toContainText('None')
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page).toHaveURL(/settings$/)
    expect(state.saved).toBe(0)
    await page.getByRole('link', { name: 'Mapping Catalogs', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Mapping Catalogs', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Back to connection', exact: true })).toHaveCount(
      0,
    )
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`source editor has independent input borders ${width} ${theme}`, async ({
    page,
  }, testInfo) => {
    // Both edit entry points use the same standalone banner and guided form.
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    await fixture(page)
    await page.goto('/#admin/technical-metadata/source-systems')
    await page.getByRole('button', { name: 'Edit Unity Catalog', exact: true }).click()
    const editor = page.locator('.scan-workflow')
    await expect(
      editor.getByRole('heading', { name: 'Review the basics', exact: true }),
    ).toBeVisible()

    await page.screenshot({
      path: testInfo.outputPath(`page-${width}-${theme}.png`),
      fullPage: false,
    })
    await editor.screenshot({
      path: testInfo.outputPath(`form-${width}-${theme}.png`),
    })
    expect(await editor.evaluate((element) => getComputedStyle(element).borderTopWidth)).toBe('0px')
    const code = page.locator('#source-system-code')
    const inputBorder = await code.evaluate((element) => getComputedStyle(element).borderTopWidth)
    expect(Number.parseFloat(inputBorder)).toBeGreaterThan(0)
    // Saved identity is intentionally not focusable; descriptive fields retain visible keyboard focus.
    await expect(code).toBeDisabled()
    await expect(page.locator('details.source-additional')).toHaveAttribute('open')
    const url = page.locator('#source-system-url')
    await url.focus()
    await expect(url).toBeFocused()
    expect(await url.evaluate((element) => getComputedStyle(element).outlineStyle)).not.toBe('none')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`catalog rule action segments hide native radios ${width} ${theme}`, async ({ page }) => {
    // Loading must not expose native radios over the Include/Exclude labels.
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    await fixture(page)
    let releaseWorklist
    const worklistReady = new Promise((resolve) => {
      releaseWorklist = resolve
    })
    await page.route('**/catalog-review/snapshot', async (route) => {
      await worklistReady
      await route.fallback()
    })
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    const actions = page.getByRole('group', { name: 'Action', exact: true })
    const include = actions.getByRole('radio', { name: 'Include', exact: true })
    const exclude = actions.getByRole('radio', { name: 'Exclude', exact: true })
    await expect(include).toBeDisabled()
    await expect(exclude).toBeDisabled()
    for (const radio of [include, exclude]) {
      expect(await radio.evaluate((input) => getComputedStyle(input).clipPath)).toBe('inset(50%)')
    }
    const evidence = '../test-results/rule-action-segments'
    await mkdir(evidence, { recursive: true })
    await actions.screenshot({ path: `${evidence}/disabled-${width}-${theme}.png` })
    releaseWorklist()
    await expect(include).toBeEnabled()
    await actions.locator('label').filter({ hasText: 'Exclude' }).click()
    await expect(exclude).toBeChecked()
    await expect(include).not.toBeChecked()
    await expect(actions.locator('label.is-active')).toHaveText('Exclude')
    await expect(page.getByRole('combobox', { name: 'Data domain', exact: true })).toHaveCount(0)
    await exclude.focus()
    await page.keyboard.press('ArrowLeft')
    await expect(include).toBeChecked()
    await expect(include).toBeFocused()
    await expect(actions.locator('label.is-active')).toHaveText('Include')
    expect(
      await actions
        .locator('label.is-active')
        .evaluate((label) => getComputedStyle(label).outlineStyle),
    ).toBe('solid')
    await expect(page.getByRole('combobox', { name: 'Data domain', exact: true })).toBeVisible()
    await actions.screenshot({ path: `${evidence}/focused-${width}-${theme}.png` })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

// Alternate-brand rendering is controlled UI evidence, never a change to installation settings.
for (const [width, height, theme] of [
  [1440, 1000, 'light'],
  [390, 844, 'dark'],
]) {
  test(`catalog worklist blue branding and keyboard ${width} ${theme}`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    state.inventoryReady = true
    await page.route('**/api/branding/public', (route) =>
      route.fulfill({ json: { ...defaults, preset: 'blue', revision: 1 } }),
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    await page.getByRole('link', { name: 'Mapping Catalogs', exact: true }).click()
    await expect(page.getByText('banking_data', { exact: true })).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('data-brand', 'blue')
    const editor = page.locator('.rule-editor-panel')
    await editor.getByRole('textbox', { name: 'Rule name', exact: true }).fill('Keyboard preview')
    await editor.getByRole('combobox', { name: 'Match type', exact: true }).selectOption('glob')
    await editor
      .getByRole('textbox', { name: 'Catalog name/expression', exact: true })
      .fill('bank*')
    await editor.getByRole('combobox', { name: 'Data domain', exact: true }).click()
    await page.getByRole('radio', { name: 'Unassigned', exact: true }).click()
    const stage = editor.getByRole('button', { name: 'Stage rule', exact: true })
    await stage.focus()
    await expect(stage).toBeFocused()
    const colors = await stage.evaluate((button) => ({
      actual: getComputedStyle(button).backgroundColor,
      expected: getComputedStyle(document.documentElement).getPropertyValue('--action-bg').trim(),
    }))
    expect(colors.actual).not.toBe('rgb(204, 78, 0)')
    await page.keyboard.press('Enter')
    await expect(page.getByRole('tab', { name: /^Rules\s+1$/, exact: true })).toBeVisible()
    const validate = page.getByRole('button', { name: 'Validate staged rules', exact: true })
    await validate.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByText(/Staged rules validated against the server/)).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)

    await page.screenshot({
      path: testInfo.outputPath(`blue-${width}-${theme}.png`),
      fullPage: true,
    })
  })
}
