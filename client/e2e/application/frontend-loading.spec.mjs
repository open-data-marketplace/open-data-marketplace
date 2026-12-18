import { privateAccessMode } from '../fixtures/browser.mjs'
import { test, expect } from '@playwright/test'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { sourceOverview } from '../fixtures/sourceOverview.mjs'

async function catalogueApi(page, signedIn = true) {
  // Isolate page delivery from catalogue contents and authentication provider availability.
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/auth/session')
      return route.fulfill({
        status: 200,
        json: signedIn
          ? {
              id: 7,
              username: 'alex',
              firstname: 'Alex',
              lastname: 'Example',
              email: 'alex@example.test',
              role: 'admin',
              is_disabled: false,
              roles_and_responsibilities: [],
            }
          : null,
      })
    if (path === '/api/admin/users')
      return route.fulfill({
        json: { items: [], total: 0, catalogue_total: 0, offset: 0, limit: 25 },
      })
    if (path === '/api/auth/providers') return route.fulfill({ json: { local: true, oidc: false } })
    if (path.includes('/authorization/capabilities'))
      return route.fulfill({
        json: { resource_type: 'domain', create: true, manage: true, edit: true, items: [] },
      })
    if (path === '/api/data-products/discovery')
      return route.fulfill({
        json: {
          items: [],
          total: 0,
          catalogue_total: 0,
          facets: { domains: [], statuses: {}, types: {}, certifications: {} },
          quality_counts: { green: 0, amber: 0, red: 0, unknown: 0 },
        },
      })
    // Even an empty portfolio uses the current summary contract so its KPI header renders normally.
    if (path === '/api/use-cases/overview')
      return route.fulfill({
        json: {
          items: [],
          total: 0,
          offset: 0,
          limit: 20,
          summary: {
            total_use_cases: 0,
            critical_use_cases: 0,
            critical_with_dq_risks: 0,
            expected_annual_value: {
              amount: null,
              currency: null,
              complete: false,
              eligible_benefits: 0,
              excluded_benefits: 0,
              use_cases_without_eligible_value: 0,
              reason: 'No annual value has been registered.',
            },
          },
        },
      })
    if (path === '/api/asset-attribute-types/options')
      return route.fulfill({ json: { data_types: ['string'] } })
    if (/asset-types|relationship-types|asset-attribute-types/.test(path))
      return route.fulfill({ json: { items: [], total: 0 } })
    return route.fulfill({ json: [] })
  })
}

for (const [route, endpoint] of [
  ['products', '/api/data-products/discovery'],
  ['use-cases', '/api/use-cases/overview'],
  ['glossary', '/api/glossaries'],
  ['assets', '/api/data-quality/overview'],
  ['data-quality', '/api/data-quality/overview'],
  ['business-rules', '/api/business-rules'],
  ['data-issues', '/api/data-issues'],
  ['logical-data-models', '/api/logical-data-models'],
  ['users', '/api/admin/users'],
]) {
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 390]) {
      test(`single collection loading message: ${route}, ${theme}, ${width}px`, async ({
        page,
      }, testInfo) => {
        // Hold only the primary result read; independent filter requests can settle normally.
        await uxCatalogue(page)
        await privateAccessMode(page)
        await page.route('**/api/auth/session', (request) =>
          request.fulfill({
            json: {
              id: 7,
              username: 'alex',
              firstname: 'Alex',
              lastname: 'Example',
              email: 'alex@example.test',
              role: 'admin',
              is_disabled: false,
              roles_and_responsibilities: [],
            },
          }),
        )
        if (route === 'assets' || route === 'data-quality') {
          await page.route('**/api/asset-types?**', (request) =>
            request.fulfill({ json: { items: [], total: 0 } }),
          )
        }
        if (route === 'data-issues') {
          await page.route('**/api/data-issues**', (request) => {
            const path = new URL(request.request().url()).pathname
            if (path === '/api/data-issues/summary')
              return request.fulfill({
                json: {
                  total: 0,
                  by_status: {},
                  by_closure_outcome: {},
                  blocked: 0,
                  overdue: 0,
                  unassigned: 0,
                  awaiting_verification: 0,
                },
              })
            if (path === '/api/data-issues/filter-options')
              return request.fulfill({ json: { domains: [], owners: [] } })
            if (path === '/api/data-issues')
              return request.fulfill({ json: { items: [], total: 0, offset: 0, limit: 25 } })
            return request.fallback()
          })
        }
        await page.emulateMedia({ colorScheme: theme })
        await page.setViewportSize({ width, height: 900 })
        let release
        const requested = page.waitForRequest(
          (request) => new URL(request.url()).pathname === endpoint,
        )
        const pending = new Promise((resolve) => {
          release = resolve
        })
        await page.route(
          (url) => url.pathname === endpoint,
          async (request) => {
            await pending
            await request.fallback()
          },
        )
        try {
          await page.goto(`/#${route}`)
          await requested
          const loading = page
            .locator('[role="status"]:visible')
            .filter({ hasText: /Loading/i })
            .or(page.getByRole('status', { name: /Loading/i }))
          await expect(loading).toHaveCount(1)
          await expect(loading).toBeVisible()
          await expect(loading).not.toHaveAttribute('aria-label', 'Loading your content')
          if (route === 'products') {
            await expect(loading).toHaveText('Loading data products...')
            await expect(page.getByText('Loading catalog…', { exact: true })).toHaveCount(0)
          }
          await page.screenshot({
            path: testInfo.outputPath(`${route}-${theme}-${width}.png`),
            fullPage: true,
          })
        } finally {
          release()
        }
      })
    }
  }
}

for (const theme of ['light', 'dark']) {
  for (const width of [1440, 390]) {
    test(`single Source Overview loading message: ${theme}, ${width}px`, async ({
      page,
    }, testInfo) => {
      // One overview request fills several cards and the recent-scans table.
      const { state } = await sourceOverview(page)
      let release
      state.hold = new Promise((resolve) => {
        release = resolve
      })
      await page.emulateMedia({ colorScheme: theme })
      await page.setViewportSize({ width, height: 900 })
      const requested = page.waitForRequest(
        (request) => new URL(request.url()).pathname === '/api/source-systems/1/overview',
      )
      try {
        await page.goto('/#admin/technical-metadata/source-systems/1')
        await requested
        const message = page.getByText('Loading scan statistics…', { exact: true })
        await expect(message).toHaveCount(1)
        await expect(message).toBeVisible()
        await expect(page.getByText('Loading scans…', { exact: true })).toHaveCount(0)
        await page.screenshot({
          path: testInfo.outputPath(`source-${theme}-${width}.png`),
          fullPage: true,
        })
        state.hold = null
        release()
        await expect(message).toHaveCount(0)
        await expect(page.locator('.source-dashboard-kpis')).toContainText('+248')
      } finally {
        release()
      }
    })
  }
}

test('downloads selected pages and administrator tabs on demand', async ({ page }) => {
  // Catalogue browsing must not request graph, agent or administrator modules at startup.
  await catalogueApi(page)
  const requests = []
  const errors = []
  page.on('request', (request) => requests.push(request.url()))
  page.on('pageerror', (error) => errors.push(error.message))
  await privateAccessMode(page)
  await page.goto('/#discover')
  await expect(page.getByRole('heading', { name: 'Discover trusted data' })).toBeVisible()
  await page.waitForLoadState('networkidle')
  expect(
    requests.some((url) =>
      /AssetLineagePanel|GlossaryGraphPanel|AgentPage\.vue|agentChat\.ts|ServerSettingsDialog\.vue|UsersOverview\.vue|elk\.bundled|vue-flow/.test(
        url,
      ),
    ),
  ).toBe(false)
  await page.evaluate(() => {
    location.hash = 'users'
  })
  await expect(page.getByRole('heading', { name: 'Marketplace users' })).toBeVisible()
  expect(requests.some((url) => url.includes('UsersOverview.vue'))).toBe(true)
  await page.evaluate(() => {
    location.hash = 'admin/technical-metadata/asset-types'
  })
  await expect(
    page.getByRole('navigation', { name: 'Metadata Configuration sections' }),
  ).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Asset Types', exact: true })).toBeVisible()
  expect(requests.some((url) => url.includes('AttributeDefinitionsAdminPage.vue'))).toBe(false)
  await page.getByRole('link', { name: 'Attribute Definitions', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Attribute Definitions', exact: true }),
  ).toBeVisible()
  expect(requests.some((url) => url.includes('AttributeDefinitionsAdminPage.vue'))).toBe(true)
  expect(errors).toEqual([])
})

test('announces a slow page download and recovers from a failed download', async ({ page }) => {
  // Keep navigation available while a selected page is downloading or temporarily unavailable.
  await catalogueApi(page)
  await privateAccessMode(page)
  await page.goto('/#discover')
  await expect(page.getByRole('heading', { name: 'Discover trusted data' })).toBeVisible()
  let release
  const held = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/src/components/data_domain/DomainsDiscovery.vue*', async (route) => {
    await held
    await route.abort('failed')
  })
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await page.locator('.more-panel a[href="#domains"]').click()
  await expect(
    page.getByRole('status', { name: 'Loading your content', exact: true }),
  ).toBeVisible()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await expect(
        page.getByRole('status', { name: 'Loading your content', exact: true }),
      ).toBeVisible()
      await page.screenshot({
        path: test.info().outputPath(`deferred-loading-${theme}-${width}.png`),
      })
    }
  }
  release()
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      const reload = page.getByRole('button', { name: 'Reload page', exact: true })
      await reload.hover()
      await page.keyboard.press('Tab')
      await reload.focus()
      await expect(reload).toBeFocused()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: test.info().outputPath(`deferred-error-${theme}-${width}.png`),
      })
    }
  }
  await page.unroute('**/src/components/data_domain/DomainsDiscovery.vue*')
  await page.getByRole('button', { name: 'Reload page', exact: true }).press('Enter')
  await expect(page.getByRole('heading', { name: 'Data domains', exact: true })).toBeVisible()
})

test('preserves catalogue pages across responsive themes', async ({ page }) => {
  // Compare the existing heroes and navigation after changing only their delivery format.
  await catalogueApi(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'warning' && message.text().includes('[Vue warn]'))
      errors.push(message.text())
  })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      for (const route of ['discover', 'domains', 'glossary', 'products', 'use-cases']) {
        await privateAccessMode(page)
        await page.goto(`/#${route}`)
        await expect(page.locator('h1')).toBeVisible()
        await page.waitForLoadState('networkidle')
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        await page.screenshot({ path: test.info().outputPath(`${route}-${theme}-${width}.png`) })
      }
    }
  }
  expect(errors).toEqual([])
})

test('keeps sign-in independent of catalogue modules', async ({ page }) => {
  // Visitors who need to sign in download neither the authenticated shell nor graph tools.
  await catalogueApi(page, false)
  const requests = []
  page.on('request', (request) => requests.push(request.url()))
  await privateAccessMode(page)
  await page.goto('/')
  await expect(page.getByLabel('Username', { exact: true })).toBeVisible()
  await page.waitForLoadState('networkidle')
  expect(requests.some((url) => /WelcomePage\.vue|AssetLineagePanel|elk\.bundled/.test(url))).toBe(
    false,
  )
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await expect(page.getByLabel('Username', { exact: true })).toBeVisible()
      await page.screenshot({ path: test.info().outputPath(`login-${theme}-${width}.png`) })
    }
  }
})
