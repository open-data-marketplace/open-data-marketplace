import { privateAccessMode } from '../fixtures/browser.mjs'
import { test, expect } from '@playwright/test'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }
import responses from '../fixtures/page-header-responses.json' with { type: 'json' }
import connectorProfiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }
import { buttonContrasts } from '../fixtures/button-contrast.mjs'
import { replaySourceSettings } from '../fixtures/source-settings.mjs'

for (const theme of ['light', 'dark']) {
  test(`Source System creation retains landing geometry and supports direct navigation in ${theme}`, async ({
    page,
  }) => {
    test.setTimeout(120000)
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
    await page.addInitScript(() => localStorage.setItem('marketplace-appearance', 'system'))
    const unexpected = []
    let optionsUnavailable = false
    await page.route('**/api/**', async (route) => {
      if (await replaySourceSettings(route)) return
      const url = new URL(route.request().url())
      if (url.pathname === '/api/source-systems/code-availability')
        return route.fulfill({
          json: { code: url.searchParams.get('code'), available: true },
        })
      if (url.pathname === '/api/source-systems/filter-options' && optionsUnavailable)
        return route.fulfill({ status: 503, json: { detail: 'Connector options unavailable' } })
      const overrides = {
        '/api/branding/public': { ...brandingDefaults, revision: 1 },
        '/api/authorization/capabilities': { create: true, edit: true, scan: true },
        '/api/source-systems': { items: [], total: 0 },
        '/api/source-systems/filter-options': {
          source_types: [{ code: 'mysql', name: 'MySQL' }],
          connector_configurations: connectorProfiles.filter((profile) => profile.code === 'mysql'),
          environments: [],
        },
        '/api/source-systems/management-options': {
          can_create: true,
          allow_no_application_domain: true,
          application_domains: [],
        },
        '/api/domains': [],
        '/api/application-domains': [],
      }
      const response = responses[`${route.request().method()} ${url.pathname}${url.search}`]
      if (url.pathname in overrides) return route.fulfill({ json: overrides[url.pathname] })
      if (response) return route.fulfill({ status: response.status, json: response.body })
      unexpected.push(`${route.request().method()} ${url.pathname}`)
      return route.fulfill({ status: 501, json: { detail: 'Missing fixture' } })
    })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const listing = 'admin/technical-metadata/source-systems'
    const hero = page.locator('.technical-metadata-admin > .entity-hero--bleed')
    async function geometry() {
      return hero.evaluate((element) => {
        const bounds = element.getBoundingClientRect()
        const breadcrumb = element.querySelector('.app-breadcrumb__list').getBoundingClientRect()
        const title = element.querySelector('h1').getBoundingClientRect()
        return {
          left: bounds.left,
          top: bounds.top,
          width: bounds.width,
          breadcrumbLeft: breadcrumb.left,
          breadcrumbTop: breadcrumb.top,
          titleLeft: title.left,
          titleTop: title.top,
          image: getComputedStyle(element).getPropertyValue('--hero-image'),
        }
      })
    }
    for (const width of [390, 768, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1000 })
      await page.goto(`/#${listing}`)
      await expect(page.getByRole('button', { name: 'New source system' }).first()).toBeEnabled()
      const reference = await geometry()
      await page.getByRole('button', { name: 'New source system' }).first().click()
      await expect(page).toHaveURL(new RegExp(`#${listing}/create$`))
      await expect(page.getByRole('heading', { name: "Let's start with the basics" })).toBeVisible()
      await expect(
        hero.getByRole('heading', { name: 'Add new source system', exact: true }),
      ).toBeVisible()
      await expect(page.locator('.technical-metadata-tabs')).toHaveCount(0)
      expect(await geometry()).toEqual(reference)
      expect(reference.left).toBe(0)
      expect(reference.width).toBe(width)
      await expect(hero.locator('.app-breadcrumb--overlay [aria-current="page"]')).toHaveText(
        'New source system',
      )
      await expect(page.locator('h1')).toHaveCount(1)
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
      await page.screenshot({ path: test.info().outputPath(`source-create-${theme}-${width}.png`) })
      await page.goBack()
      await expect(page).toHaveURL(new RegExp(`#${listing}$`))
      await expect(page.locator('.technical-metadata-tabs')).toBeVisible()
      await expect(page.getByRole('button', { name: 'New source system' }).first()).toBeVisible()
      await page.goForward()
      await expect(page.getByRole('heading', { name: "Let's start with the basics" })).toBeVisible()
      await page.reload()
      await expect(page.getByRole('heading', { name: "Let's start with the basics" })).toBeVisible()
      await page.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(page).toHaveURL(new RegExp(`#${listing}$`))
    }
    await page.goto(`/#${listing}/create`)
    await expect(page.getByRole('heading', { name: "Let's start with the basics" })).toBeVisible()
    await page.locator('#source-system-name').fill('Connection draft')
    await page.locator('#source-system-code').fill('connection_draft')
    await page.locator('#source-system-type').click()
    await page.getByRole('option', { name: 'MySQL', exact: true }).click()
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(page.locator('#source-connection-password')).toHaveAttribute('type', 'password')
    await expect(
      page.getByRole('button', { name: 'Create source system', exact: true }),
    ).toBeDisabled()
    await page.reload()
    await expect(page.locator('#source-system-type')).toBeVisible({ timeout: 15000 })
    const ancestor = hero.getByRole('link', { name: 'Source systems', exact: true })
    await ancestor.focus()
    await expect(ancestor).toBeFocused()
    await page.locator('#source-system-name').fill('Unsaved source')
    await ancestor.click()
    const discard = page.getByRole('dialog', { name: 'Discard unsaved changes?', exact: true })
    await expect(discard).toBeVisible()
    await discard.getByRole('button', { name: 'Continue editing', exact: true }).click()
    await expect(page.locator('#source-system-name')).toHaveValue('Unsaved source')
    await ancestor.click()
    await discard.getByRole('button', { name: 'Discard changes', exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`#${listing}$`))
    optionsUnavailable = true
    await page.goto(`/#${listing}/create`)
    await expect(page.locator('.metadata-error')).toContainText(
      'Source system options could not be loaded',
    )
    await expect(hero).toBeVisible()
    await expect(page.locator('#source-system-type')).toHaveCount(0)
    await page.screenshot({
      path: test.info().outputPath(`source-create-options-error-${theme}.png`),
    })
    optionsUnavailable = false
    await page.getByRole('button', { name: 'Retry options', exact: true }).click()
    await expect(page.locator('#source-system-type')).toBeVisible()
    await expect(page.locator('.metadata-error')).toHaveCount(0)
    expect(errors).toEqual([])
    expect(unexpected).toEqual([])
  })
}

for (const colorScheme of ['light', 'dark']) {
  test(`technical metadata tabs match page navigation in ${colorScheme} mode`, async ({ page }) => {
    test.setTimeout(120000)
    await page.emulateMedia({ colorScheme })
    await page.addInitScript(() => localStorage.setItem('marketplace-appearance', 'system'))
    // Installation bootstrap and layout reads stay independent from a live API or account.
    await page.route('**/api/branding/public', (route) =>
      route.fulfill({ json: { ...brandingDefaults, revision: 1 } }),
    )
    // Layout checks do not require live generation or server credentials.
    await page.route('**/api/agent/readiness', (route) =>
      route.fulfill({ json: { ready: false, reason: 'missing_credentials' } }),
    )
    await page.route('**/api/authorization/capabilities?*', (route) =>
      route.fulfill({ json: { edit: true } }),
    )
    await page.route('**/api/auth/session', (route) =>
      route.fulfill({
        json: {
          id: 1,
          username: 'admin',
          firstname: 'Admin',
          lastname: 'User',
          email: 'admin@example.com',
          domain_id: null,
          roles_and_responsibilities: [],
          role: 'admin',
        },
      }),
    )
    // Exercise the same directed pairs and type-owned attributes in both presentation modes.
    const assetTypes = ['Schema', 'Table', 'View', 'Column'].map((name, index) => ({
      id: index + 10,
      code: name.toLowerCase(),
      name,
      is_active: true,
    }))
    await page.route('**/api/asset-types?*', (route) =>
      route.fulfill({ json: { items: assetTypes, total: assetTypes.length } }),
    )
    let relationshipsUnavailable = true
    let finishRelationships
    const relationshipReady = new Promise((resolve) => {
      finishRelationships = resolve
    })
    await page.route('**/api/asset-relationship-types?*', async (route) => {
      await relationshipReady
      if (relationshipsUnavailable) return route.fulfill({ status: 503, json: {} })
      const items = [
        {
          id: 21,
          code: 'contains',
          name: 'Contains',
          is_active: true,
          constraints: [
            [10, 11],
            [11, 13],
            [12, 13],
          ].map(([source, target]) => ({
            source_asset_type_id: source,
            target_asset_type_id: target,
          })),
        },
        { id: 22, code: 'related', name: 'Related', is_active: true, constraints: [] },
      ]
      return route.fulfill({ json: { items, total: items.length } })
    })
    await page.route('**/api/asset-types/*/attribute-types?*', (route) => {
      const items = new URL(route.request().url()).pathname.includes('/13/')
        ? [{ id: 1, name: 'Data Type', data_type: 'string', is_active: true }]
        : []
      return route.fulfill({ json: { items, total: items.length } })
    })
    // Typed account counters prevent unrelated session-expiry recovery during the layout audit.
    await page.route('**/api/data-products/ownership-tasks/me/summary', (route) =>
      route.fulfill({ json: { open: 0, completed: 0 } }),
    )
    await page.route('**/api/data-use-contracts/reviews/me/summary', (route) =>
      route.fulfill({ json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 } }),
    )
    await privateAccessMode(page)
    await page.goto('/#admin/technical-metadata/asset-types')
    const tabs = page.getByRole('navigation', { name: 'Metadata Configuration sections' })
    // Scan queue and Asset moves are peers of Sources and the technical metamodel tabs.
    await expect(tabs.getByRole('link')).toHaveCount(7)
    await expect(tabs.getByRole('link', { name: 'Move assets', exact: true })).toBeVisible()
    await expect(tabs.getByRole('link', { name: 'Scan queue' })).toBeVisible()
    await expect(
      page.locator('.marketplace-page-frame__content > .technical-metadata-tabs'),
    ).toBeVisible()
    await expect(tabs).not.toHaveClass(/marketplace-page-navigation--wrap/)

    for (const width of [1536, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 1000 })
      await tabs.evaluate((element) => {
        element.scrollLeft = 0
      })
      const layout = await tabs.evaluate((element) => {
        const bounds = element.getBoundingClientRect()
        return {
          overflowX: getComputedStyle(element).overflowX,
          linksOnOneRow: [...element.querySelectorAll('a')].every(
            (link) => Math.abs(link.getBoundingClientRect().top - bounds.top) < 1,
          ),
          pageFits: document.documentElement.scrollWidth <= innerWidth,
        }
      })
      expect(layout.overflowX).toBe('auto')
      expect(layout.linksOnOneRow).toBe(true)
      expect(layout.pageFits).toBe(true)
      await page.screenshot({ path: test.info().outputPath(`${width}-${colorScheme}.png`) })
      for (const link of await tabs.getByRole('link').all()) {
        await link.focus()
        await expect(link).toBeFocused()
        await expect(link).toBeInViewport()
      }
    }
    await expect(tabs.locator('[aria-current="page"]')).toHaveText('Asset Types')
    await page.setViewportSize({ width: 1440, height: 1080 })
    const metamodelRoute = '#admin/technical-metadata/metamodel-overview'
    await expect(
      tabs.getByRole('link', { name: 'Metamodel Overview', exact: true }),
    ).toHaveAttribute('href', metamodelRoute)
    // Open the overview as a cold entry after auditing focus on the tab strip.
    await page.goto('about:blank')
    await page.goto(`/${metamodelRoute}`)
    await expect(tabs.locator('[aria-current="page"]')).toHaveText('Metamodel Overview', {
      timeout: 20000,
    })
    const overview = page.getByRole('region', { name: 'Metamodel Overview', exact: true })
    await expect(overview.getByRole('status')).toContainText('Loading metamodel')
    finishRelationships()
    await expect(page.getByRole('alert')).toContainText('The metamodel could not be loaded')
    relationshipsUnavailable = false
    await page.getByRole('button', { name: 'Retry', exact: true }).click()

    const graph = page.getByRole('region', { name: 'Asset type graph' })
    const inspector = page.getByRole('complementary', { name: 'Column', exact: true })
    await expect(graph.locator('path[marker-end]')).toHaveCount(2)
    await expect(inspector.getByText('Data Type', { exact: true })).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('data-theme', colorScheme)
    const zoom = page.getByRole('group', { name: 'Graph zoom' })
    const zoomOut = zoom.getByRole('button', { name: 'Zoom out' })
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1080 })
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      await expect
        .poll(() => graph.evaluate((element) => element.scrollWidth <= element.clientWidth + 1))
        .toBe(true)
      // At minimum zoom, the inactive control still conveys its purpose in both themes.
      await zoomOut.click()
      await expect(zoomOut).toBeDisabled()
      const [limit] = await buttonContrasts(page, '.metamodel-graph__zoom button:disabled')
      expect(limit.ratio).toBeGreaterThanOrEqual(limit.minimum)
      await page.screenshot({
        fullPage: true,
        path: test.info().outputPath(`metamodel-graph-${colorScheme}-${width}.png`),
      })
      await zoom.getByRole('button', { name: 'Zoom in' }).click()
    }

    const node = graph.getByRole('button', { name: 'Table', exact: true })
    await node.focus()
    await expect(node).toBeFocused()
    await node.press('Enter')
    await expect(graph).toBeFocused()
    await expect(page.getByRole('heading', { name: 'Direct connections to Table' })).toBeVisible()
    await expect(page.getByText('No attribute definitions for this asset type.')).toBeVisible()

    const toggle = page.getByRole('group', { name: 'Metamodel view' })
    await toggle.getByRole('button', { name: 'Table' }).click()
    const table = page.getByRole('table')
    await expect(page.getByRole('combobox', { name: 'Find an asset type' })).toHaveText(
      'All asset types',
    )
    await expect(page.getByRole('combobox', { name: 'Relationship type' })).toHaveText(
      'All relationship types',
    )
    await expect(table.getByRole('row')).toHaveCount(4)
    await expect(page.locator('.metamodel__details')).toHaveCount(0)
    await expect(table.getByRole('row', { name: 'Schema Contains Table' })).toBeVisible()
    await expect(table.getByRole('row', { name: 'Table Contains Column' })).toBeVisible()
    await page.screenshot({
      fullPage: true,
      path: test.info().outputPath(`metamodel-table-${colorScheme}-390.png`),
    })
    await page.getByRole('combobox', { name: 'Relationship type' }).click()
    await page.getByRole('option', { name: 'Relationship type: Related' }).click()
    await expect(page.getByText('Unrestricted by asset type')).toBeVisible()
    await expect(page.getByText('No configured combinations match these filters.')).toBeVisible()

    // Reopening the Table resets its filters and restores full width.
    await page.setViewportSize({ width: 1440, height: 1080 })
    await toggle.getByRole('button', { name: 'Graph' }).click()
    await expect(page.getByRole('heading', { name: 'Direct connections to Table' })).toBeVisible()
    await expect(page.getByRole('combobox', { name: 'Relationship type' })).toHaveText(
      'Relationship type: Contains',
    )
    await toggle.getByRole('button', { name: 'Table' }).click()
    await expect(table.getByRole('row')).toHaveCount(4)
    await expect(page.locator('.technical-metadata-compact-hero')).toBeVisible()
    await expect(page.locator('.metamodel__details')).toHaveCount(0)
    expect((await table.locator('tbody tr').first().boundingBox()).height).toBeLessThan(42)
  })
}
