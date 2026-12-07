import {
  replaySourceSettings,
  confirmSourceConnection,
  continueSourceRegistration,
} from '../fixtures/source-settings.mjs'
import mysqlConnectorConfiguration from '../fixtures/mysql-connector-configuration.json' with { type: 'json' }
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

const domain = {
  id: 8,
  name: 'Customer',
  description: 'Customer information',
  functional_owner_id: 1,
  parent_domain_id: null,
  icon: null,
}
async function mockCatalogue(page) {
  // Use the real application shell and clients without touching development records or credentials.
  const state = {
    failDomains: false,
    failApplicationDomains: false,
    failSave: false,
    writes: [],
    filters: [],
    systems: [
      {
        id: 42,
        code: 'enterprise_metadata',
        name: 'Enterprise Metadata',
        source_type: 'mysql',
        environment: 'Production',
        description: 'Operational metadata platform.',
        application_owner_id: null,
        external_url: null,
        data_domain_id: null,
        data_domain_name: null,
        is_active: true,
        asset_count: 0,
        created_at: '2026-10-23T08:00:00Z',
        updated_at: '2026-10-23T08:00:00Z',
      },
    ],
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname
    if (await replaySourceSettings(route)) return
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 1,
          username: 'admin',
          firstname: 'Alex',
          lastname: 'Owner',
          email: 'alex@example.test',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path.includes('/authorization/capabilities'))
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          edit: true,
          create: true,
          manage: true,
          scan: true,
          manage_assets: true,
          manage_ownership: true,
        },
      })
    if (path === '/api/domains')
      return route.fulfill(
        state.failDomains ? { status: 503, json: { detail: 'Unavailable' } } : { json: [domain] },
      )
    if (path === '/api/application-domains')
      return route.fulfill(
        state.failApplicationDomains
          ? { status: 503, json: { detail: 'Unavailable' } }
          : {
              json: [
                {
                  id: 9,
                  name: 'Policy Administration',
                  description: 'Application context',
                  application_domain_owner_id: 1,
                  parent_application_domain_id: null,
                },
              ],
            },
      )
    if (path === '/api/source-systems/management-options')
      return route.fulfill(
        state.failApplicationDomains
          ? { status: 503, json: { detail: 'Unavailable' } }
          : {
              json: {
                can_create: true,
                allow_no_application_domain: true,
                application_domains: [{ id: 9, name: 'Policy Administration' }],
              },
            },
      )
    if (path === '/api/users/identities') return route.fulfill({ json: [] })
    // Code uniqueness is checked independently before connection settings can be saved.
    if (path === '/api/source-systems/code-availability') {
      const code = url.searchParams.get('code')
      const systemId = Number(url.searchParams.get('system_id'))
      return route.fulfill({
        json: {
          code,
          available: !state.systems.some(
            (system) => system.code === code && system.id !== systemId,
          ),
        },
      })
    }
    if (path === '/api/source-systems/filter-options')
      return route.fulfill({
        json: {
          source_types: [{ code: 'mysql', name: 'MySQL' }],
          // Registered configuration profiles, rather than historical labels, enable connection setup.
          connector_configurations: [mysqlConnectorConfiguration],
          environments: ['Production'],
          data_domains: [{ id: 8, name: 'Customer' }],
        },
      })
    if (path === '/api/source-systems/connection/test')
      return route.fulfill({
        json: {
          success: true,
          checked_at: '2026-10-23T08:00:00Z',
          server_version: '8.4',
          latency_ms: 10,
        },
      })
    if (request.method() === 'PUT' && !path.endsWith('/setup')) return route.fulfill({ json: {} })
    if (
      (path === '/api/source-systems' && request.method() === 'POST') ||
      (/^\/api\/source-systems\/\d+$/.test(path) && request.method() === 'PATCH') ||
      (/^\/api\/source-systems\/\d+\/setup$/.test(path) && request.method() === 'PUT')
    ) {
      if (state.failSave)
        return route.fulfill({
          status: 409,
          json: { detail: 'The source system could not be saved. Try again.' },
        })
      const submitted = request.postDataJSON()
      const data = path.endsWith('/setup') ? submitted.source : submitted
      state.writes.push(data)
      const old =
        state.systems.find((system) => system.id === Number(path.split('/')[3])) ?? state.systems[0]
      const saved = {
        ...old,
        ...data,
        id: request.method() === 'POST' ? 43 : old.id,
        data_domain_name: data.data_domain_id === 8 ? 'Customer' : null,
        application_domain_name: data.application_domain_id === 9 ? 'Policy Administration' : null,
      }
      state.systems = [...state.systems.filter((system) => system.id !== saved.id), saved]
      return route.fulfill({ status: request.method() === 'POST' ? 201 : 200, json: saved })
    }
    if (path === '/api/source-systems') {
      state.filters.push(url.searchParams.get('data_domain_id'))
      const value = url.searchParams.get('data_domain_id')
      const systems = state.systems.filter(
        (system) =>
          value === null ||
          (value === 'null'
            ? system.data_domain_id === null
            : system.data_domain_id === Number(value)),
      )
      return route.fulfill({ json: { items: systems, total: systems.length } })
    }
    if (/^\/api\/source-systems\/\d+$/.test(path))
      return route.fulfill({
        json: {
          ...state.systems.find((system) => system.id === Number(path.split('/')[3])),
          connection_configured: false,
          credentials_configured: false,
          connection_health: 'not_configured',
          last_connection_test_at: null,
          sync_status: null,
          latest_sync_run: null,
          last_successful_sync_at: null,
          next_scheduled_sync_at: null,
          asset_counts: { database: 0, schema: 0, table: 0, view: 0, column: 0 },
          relationship_count: 0,
        },
      })
    if (path.endsWith('/assets') || path.endsWith('/sync-runs') || path.endsWith('/relationships'))
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 8 } })
    return route.fulfill({ json: [] })
  })
  return state
}
async function capture(page, name) {
  // Compare saved review images against the source-system design without replacing its references.
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: 'instant' }))
  await page.screenshot({ path: test.info().outputPath(`${name}.png`), fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
}
for (const width of [1536, 1200, 1024, 768, 390])
  for (const theme of ['light', 'dark']) {
    test(`${theme} ${width}: sharing selection, switching, details and filtering`, async ({
      page,
    }) => {
      // Exercise existing create/edit flows across desktop, landscape, portrait and mobile layouts.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await page.emulateMedia({ reducedMotion: 'no-preference' })
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      const state = await mockCatalogue(page)
      await privateAccessMode(page)
      await page.goto('/#admin/technical-metadata/source-systems')
      await expect(page.getByRole('heading', { name: 'Source Systems', exact: true })).toBeVisible()
      await page.getByRole('combobox', { name: 'Data Domain filter', exact: true }).click()
      await page.getByRole('radio', { name: 'Enterprise Shared Capability', exact: true }).click()
      await expect.poll(() => state.filters.at(-1)).toBe('null')
      await capture(page, `${theme}-${width}-overview-shared`)
      await page.getByRole('button', { name: 'Clear all', exact: true }).click()
      await page.getByRole('button', { name: 'New source system', exact: true }).click()
      await expect(page.locator('details.source-additional')).toHaveAttribute('open')
      await expect(page.locator('#source-system-data-domain')).toContainText('Unassigned')
      await page.locator('#source-system-name').fill('Customer Platform')
      await page.locator('#source-system-code').fill('customer_platform')
      await page.locator('#source-system-type').click()
      await page.getByRole('option', { name: 'MySQL', exact: true }).click()
      await page.locator('#source-system-data-domain').focus()
      await page.keyboard.press('Enter')
      await page.getByRole('option', { name: 'Customer', exact: true }).click()
      await expect(page.locator('#source-system-application-domain')).toContainText(
        'No Application Domain',
      )
      await page.locator('#source-system-application-domain').focus()
      await page.keyboard.press('Enter')
      const applicationDomainMenu = page.locator('#source-system-application-domain-listbox')
      await expect(applicationDomainMenu).toBeVisible()
      await expect
        .poll(() => applicationDomainMenu.evaluate((element) => getComputedStyle(element).rowGap))
        .not.toBe('0px')
      await page.getByRole('option', { name: 'Policy Administration', exact: true }).hover()
      await page.screenshot({
        path: test.info().outputPath(`${theme}-${width}-application-domain-menu.png`),
      })
      await page.getByRole('option', { name: 'Policy Administration', exact: true }).click()
      await continueSourceRegistration(page)
      await page.locator('#source-connection-host').fill('test.example')
      await page.locator('#source-connection-username').fill('metadata_reader')
      await page.locator('#source-connection-password').fill('synthetic-only-fixture')
      await page.getByRole('button', { name: 'Test connection', exact: true }).click()
      await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
      await capture(page, `${theme}-${width}-create-specific`)
      await page.getByRole('button', { name: 'Create source system', exact: true }).click()
      await expect(page).toHaveURL(/source-systems\/43$/)
      await expect(page.locator('.source-properties a[href="#domains/8"]')).toHaveText('Customer')
      expect(state.writes[0].data_domain_id).toBe(8)
      expect(state.writes[0].application_domain_id).toBe(9)
      await expect(page.locator('a[href="#application-domains/9"]')).toHaveText(
        'Policy Administration',
      )
      await capture(page, `${theme}-${width}-detail-specific`)
      await page.getByRole('link', { name: 'Settings', exact: true }).click()
      await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
      await expect(page.locator('details.source-additional')).toHaveAttribute('open')
      await expect(page.locator('#source-system-data-domain')).toContainText('Customer')
      await expect(page.locator('#source-system-application-domain')).toContainText(
        'Policy Administration',
      )
      await page.locator('#source-system-application-domain').click()
      await page.getByRole('option', { name: 'No Application Domain', exact: true }).click()
      await confirmSourceConnection(page)
      await page.getByRole('button', { name: 'Save changes', exact: true }).click()
      expect(state.writes.at(-1).application_domain_id).toBeNull()
      expect(state.writes.at(-1).data_domain_id).toBe(8)
      await page.getByRole('link', { name: 'Overview', exact: true }).first().click()
      await expect(page.locator('.source-properties').first()).toContainText(
        'No Application Domain',
      )
      await expect(page.locator('.source-properties a[href="#domains/8"]')).toHaveText('Customer')
      await capture(page, `${theme}-${width}-detail-no-application-domain`)
      await page.getByRole('link', { name: 'Settings', exact: true }).click()
      await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
      await expect(page.locator('details.source-additional')).toHaveAttribute('open')
      await page.locator('#source-system-data-domain').click()
      await page.getByRole('option', { name: 'Unassigned', exact: true }).click()
      await capture(page, `${theme}-${width}-edit-shared`)
      await confirmSourceConnection(page)
      await page.getByRole('button', { name: 'Save changes', exact: true }).click()
      await page.getByRole('link', { name: 'Overview', exact: true }).first().click()
      await expect(page.locator('.source-properties').first()).toContainText(
        'Shared data ownership',
      )
      expect(state.writes.at(-1).data_domain_id).toBeNull()
      await capture(page, `${theme}-${width}-detail-shared`)
      await privateAccessMode(page)
      await page.goto('/#admin/technical-metadata/source-systems')
      await page.getByRole('combobox', { name: 'Data Domain filter', exact: true }).click()
      await page.getByRole('radio', { name: 'Customer', exact: true }).click()
      await expect.poll(() => state.filters.at(-1)).toBe('8')
      await expect(
        page.getByText('No source systems match your search or filters.', { exact: true }),
      ).toBeVisible()
      expect(errors).toEqual([])
    })
  }
test('failed domain discovery and save preserve the existing association for retry', async ({
  page,
}) => {
  // A failed lookup cannot silently widen a domain-specific capability to enterprise scope.
  const state = await mockCatalogue(page)
  state.systems[0].data_domain_id = 8
  state.systems[0].data_domain_name = 'Customer'
  state.failDomains = true
  await privateAccessMode(page)
  await page.goto('/#admin/technical-metadata/source-systems/42/settings')
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Unable to load data domains')
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  await expect(page.locator('#source-system-data-domain')).toContainText('Customer')
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
  await capture(page, 'lookup-error-preserved-domain')
  state.failDomains = false
  await page.getByRole('button', { name: 'Retry loading data domains' }).click()
  await expect(page.locator('#source-system-data-domain')).toBeEnabled()
  state.failSave = true
  await confirmSourceConnection(page)
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('could not be saved')
  await capture(page, 'save-error-preserved-domain')
  await page.getByRole('button', { name: 'Back', exact: true }).click()
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  await expect(page.locator('#source-system-data-domain')).toContainText('Customer')
  state.failSave = false
  await confirmSourceConnection(page)
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page).toHaveURL(/source-systems\/42\/settings$/)
  expect(state.writes.at(-1).data_domain_id).toBe(8)
})

test('application domain lookup failure preserves context and supports retry', async ({ page }) => {
  // Lookup and save failures must never silently remove a saved application association.
  const state = await mockCatalogue(page)
  state.systems[0].application_domain_id = 9
  state.systems[0].application_domain_name = 'Policy Administration'
  state.failApplicationDomains = true
  await privateAccessMode(page)
  await page.goto('/#admin/technical-metadata/source-systems')
  await page.getByRole('button', { name: 'Edit Enterprise Metadata', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Unable to load application domains')
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  await expect(page.locator('#source-system-application-domain')).toContainText(
    'Policy Administration',
  )
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
  await capture(page, 'application-domain-lookup-error')
  state.failApplicationDomains = false
  await page.getByRole('button', { name: 'Retry loading application domains', exact: true }).click()
  await expect(page.locator('#source-system-application-domain')).toBeEnabled()
  state.failSave = true
  await confirmSourceConnection(page)
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('could not be saved')
  await page.getByRole('button', { name: 'Back', exact: true }).click()
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  await expect(page.locator('#source-system-application-domain')).toContainText(
    'Policy Administration',
  )
  state.failSave = false
  await confirmSourceConnection(page)
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page).toHaveURL(/source-systems\/42\/settings$/)
  expect(state.writes.at(-1).application_domain_id).toBe(9)
})
