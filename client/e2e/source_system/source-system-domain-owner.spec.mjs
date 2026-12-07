import { replaySourceSettings, confirmSourceConnection } from '../fixtures/source-settings.mjs'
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
async function mockCatalogue(page, role = 'guest') {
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
        application_domain_id: 9,
        application_domain_name: 'Policy Administration',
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
          role,
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path.includes('/authorization/capabilities'))
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          edit: role === 'admin',
          create: role === 'admin',
          manage: role === 'admin',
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
                can_create: role === 'admin',
                allow_no_application_domain: role === 'admin',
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
        application_domain_name:
          data.application_domain_id === 9 ? 'Policy Administration' : 'Claims Applications',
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
  await page.screenshot({ path: test.info().outputPath(`${name}.png`), fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
}

for (const width of [1536, 1024, 768, 390])
  for (const theme of ['light', 'dark']) {
    test(`${theme} ${width}: Application Domain owner cannot register a source`, async ({
      page,
    }) => {
      // Owners retain access to their branch while connection setup requires an administrator.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await mockCatalogue(page)
      await privateAccessMode(page)
      await page.goto('/#discover')
      await page.locator('.profile-menu summary').click()
      await page.getByRole('link', { name: 'Manage source systems', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'Source Systems', exact: true })).toBeVisible()
      await expect(page.getByText('Enterprise Metadata', { exact: true })).toBeVisible()
      await expect(page.getByRole('link', { name: 'Asset Types', exact: true })).toHaveCount(0)
      await expect(
        page.getByRole('button', { name: 'New source system', exact: true }),
      ).toHaveCount(0)
      await capture(page, `${theme}-${width}-overview`)

      await page.goto('/#admin/technical-metadata/source-systems/create')
      await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible()
      expect(state.writes).toEqual([])
    })
  }

test('administrator domain discovery disables saving while loading and supports retry after failure', async ({
  page,
}) => {
  // An unavailable scope lookup must preserve the saved domain and prevent an accidental reassignment.
  await mockCatalogue(page, 'admin')
  let release
  const pending = new Promise((resolve) => {
    release = resolve
  })
  const lookup = async (route) => {
    await pending
    return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
  }
  await page.route('**/api/source-systems/management-options', lookup)
  await privateAccessMode(page)
  await page.goto('/#admin/technical-metadata/source-systems')
  await page.getByRole('button', { name: 'Edit Enterprise Metadata', exact: true }).click()
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  await expect(page.locator('#source-system-application-domain')).toContainText(
    'Policy Administration',
  )
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
  await capture(page, 'owner-loading-preserves-domain')
  release()
  await expect(page.getByRole('alert')).toContainText('Unable to load application domains')
  await capture(page, 'owner-error-preserves-domain')
  await page.unroute('**/api/source-systems/management-options', lookup)
  await page.getByRole('button', { name: 'Retry loading application domains', exact: true }).click()
  await confirmSourceConnection(page)
  await expect(page.getByRole('button', { name: 'Save changes', exact: true })).toBeEnabled()
  await capture(page, 'owner-recovered-domain')
})
