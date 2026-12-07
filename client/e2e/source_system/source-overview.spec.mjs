import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { sourceOverview, overview } from '../fixtures/sourceOverview.mjs'
import profiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }

const evidence = new URL('../../../test-results/source-overview-implementation/', import.meta.url)
  .pathname
const route = '/#admin/technical-metadata/source-systems/1'
// A shared timezone makes the static mockup comparison reproducible.
test.use({ timezoneId: 'UTC' })

test('empty metadata overview keeps the header scan action across themes and viewports', async ({
  page,
}, testInfo) => {
  const { state, unexpected } = await sourceOverview(page)
  state.source = {
    ...state.source,
    asset_count: 0,
    asset_counts: { database: 0, schema: 0, table: 0, view: 0, column: 0 },
    sync_status: null,
    last_successful_sync_at: null,
  }
  state.overview = {
    ...overview,
    scans_total: 0,
    scans_succeeded: 0,
    scans_partial: 0,
    assets_created: 0,
    chart_scans: [],
    recent_scans: [],
    latest_completed_scan: null,
    last_successful_scan: null,
  }
  await page.addInitScript(() => localStorage.removeItem('marketplace-appearance'))
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto(route)
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await expect(page.getByRole('heading', { name: 'Checks incomplete' })).toBeVisible({
        timeout: 30000,
      })
      const scan = page.getByRole('button', { name: 'Scan metadata', exact: true })
      await expect(scan).toHaveCount(1)
      await expect(scan).toBeVisible()
      await expect(page.locator('.source-first-scan')).toHaveCount(0)
      await expect(page.getByText('No completed scans in this period.')).toBeVisible()
      await scan.focus()
      await expect(scan).toBeFocused()
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
      await page.screenshot({ path: testInfo.outputPath(`empty-${width}-${theme}.png`) })
    }
  }
  expect(unexpected).toEqual([])
})

test('Source section links use shared page spacing and remain keyboard reachable on mobile', async ({
  page,
}, testInfo) => {
  const { state, unexpected } = await sourceOverview(page)
  await page.route('**/api/source-systems/1/lineage-settings', (route) =>
    route.fulfill({
      json: { import_lineage: false, provider: 'native', capability: { supported: true } },
    }),
  )
  state.source = {
    ...state.source,
    source_type: 'unity_catalog',
    connector_configuration: profiles.find((profile) => profile.code === 'unity_catalog'),
    asset_counts: { catalog: 32, schema: 62, table: 238, view: 0, column: 1948 },
    relationship_count: 2248,
  }
  await page.addInitScript(() => localStorage.removeItem('marketplace-appearance'))
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1246, 1440, 1920, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto(route)
      const navigation = page.getByRole('navigation', { name: 'Source system sections' })
      // Unity administrators can also navigate to Marketplace catalog assignments.
      await expect(navigation.getByRole('link')).toHaveCount(8)
      await expect(navigation.getByRole('link', { name: 'Marketplace catalogs' })).toBeVisible()
      await expect(navigation.getByRole('link', { name: 'Data Assets', exact: true })).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      // Top-level sections use shared page spacing; nested inventory sections alone are compact.
      expect(await navigation.evaluate((element) => getComputedStyle(element).columnGap)).toBe(
        '24px',
      )
      const geometry = await navigation.getByRole('link').evaluateAll((links) => {
        const first = links[0].getBoundingClientRect()
        const second = links[1].getBoundingClientRect()
        return { gap: second.left - first.right, height: first.height }
      })
      expect(geometry.gap).toBeCloseTo(24)
      expect(geometry.height).toBeGreaterThanOrEqual(44)
      expect(await navigation.evaluate((element) => getComputedStyle(element).overflowX)).toBe(
        'auto',
      )
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
      const settings = navigation.getByRole('link', { name: 'Settings', exact: true })
      await navigation.getByRole('link', { name: 'Overview', exact: true }).focus()
      for (let index = 0; index < 7; index++) await page.keyboard.press('Tab')
      await expect(settings).toBeFocused()
      await expect(settings).toBeInViewport()
      await settings.hover()
      await page.screenshot({ path: testInfo.outputPath(`tabs-${width}-${theme}.png`) })
      await settings.press('Enter')
      await expect(page).toHaveURL(/\/settings$/)
      await expect(settings).toHaveAttribute('aria-current', 'page')
    }
  }
  // Loading Source System styles preserves another entity's shared section navigation.
  await page.route('**/api/data-products/1/reviews?*', (request) =>
    request.fulfill({
      json: {
        product_name: 'Product',
        product_revision: '1',
        latest_submission: null,
        latest_completed: null,
        history: [],
        total: 0,
        selected: null,
        dimensions: [],
        can_retry: false,
      },
    }),
  )
  await page.goto('/#products/1')
  const productNavigation = page.locator(
    '.marketplace-page-navigation[data-navigation-scope="page"]',
  )
  await expect(productNavigation).toBeVisible()
  expect(await productNavigation.evaluate((element) => getComputedStyle(element).columnGap)).toBe(
    '24px',
  )
  expect(unexpected).toEqual([])
})

// Desktop concept geometry extends to tablet/mobile without hiding operational evidence.
test('approved Source Overview composition across viewports and themes', async ({ page }) => {
  const { unexpected } = await sourceOverview(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await mkdir(evidence, { recursive: true })
  await page.addInitScript(() => localStorage.removeItem('marketplace-appearance'))
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1448, 1086],
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto(route)
      await expect(page.getByRole('heading', { name: 'Latest checks passed' })).toBeVisible()
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await expect(page.locator('.source-dashboard-kpis')).toContainText('+248')
      await expect(page.locator('.source-additions-chart')).toBeVisible()
      await expect(page.locator('.source-recent-scans tbody tr')).toHaveCount(3)
      // Responsive navigation and web fonts settle after the data rows render.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
        .toBe(false)
      if (width > 1100) {
        const geometry = await page
          .locator('.source-dashboard-kpis > section')
          .evaluateAll((nodes) =>
            nodes.map((node) => ({
              top: node.getBoundingClientRect().top,
              width: node.getBoundingClientRect().width,
            })),
          )
        expect(new Set(geometry.map((item) => item.top)).size).toBe(1)
        expect(
          Math.max(...geometry.map((item) => item.width)) -
            Math.min(...geometry.map((item) => item.width)),
        ).toBeLessThan(2)
      }
      await page.screenshot({ path: `${evidence}/overview-${width}-${theme}.png`, fullPage: true })
    }
  }
  await page.setViewportSize({ width: 1448, height: 1086 })
  await page.emulateMedia({ colorScheme: 'light' })
  await page.goto(route)
  await expect(page.locator('.source-dashboard-kpis')).toContainText('+248')
  await page.getByRole('button', { name: 'Scan metadata', exact: true }).hover()
  await page.screenshot({ path: `${evidence}/scan-action-hover.png`, fullPage: true })
  const historyLink = page.getByRole('link', { name: 'View scan history' })
  await historyLink.focus()
  await expect(historyLink).toBeFocused()
  expect(await historyLink.evaluate((element) => getComputedStyle(element).outlineStyle)).toBe(
    'solid',
  )
  await page.screenshot({ path: `${evidence}/history-link-focus.png`, fullPage: true })
  expect(errors).toEqual([])
  expect(unexpected).toEqual([])
})

test('Overview period selection, error recovery, states and navigation', async ({ page }) => {
  const { state } = await sourceOverview(page)
  await page.setViewportSize({ width: 1448, height: 1086 })
  await page.goto(route)
  await expect(page.locator('.source-dashboard-kpis')).toContainText('+248')
  await page.getByLabel('Scan statistics period').selectOption('7')
  await expect.poll(() => state.periods.at(-1)).toBe(7)
  await expect(page.locator('.source-dashboard-kpis')).toContainText('last 7 days')
  state.fail = true
  await page.getByLabel('Scan statistics period').selectOption('90')
  await expect(page.getByRole('alert')).toContainText('Unable to load scan statistics')
  await page.screenshot({ path: `${evidence}/statistics-error.png`, fullPage: true })
  state.fail = false
  await page.getByRole('button', { name: 'Retry statistics' }).click()
  await expect(page.locator('.source-dashboard-kpis')).toContainText('+248')
  // Partial, untested, empty, loading and unauthorized views must not imply success.
  state.source = { ...state.source, connection_health: 'failed' }
  await page.reload()
  await expect(page.getByText('Test failed', { exact: true })).toBeVisible()
  await page.screenshot({ path: `${evidence}/connection-failed.png`, fullPage: true })
  state.source = {
    ...state.source,
    connection_health: 'succeeded',
    sync_status: 'partially_succeeded',
  }
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Source needs attention' })).toBeVisible()
  await page.screenshot({ path: `${evidence}/partial-scan.png`, fullPage: true })
  state.source = { ...state.source, sync_status: 'running', latest_sync_run: null }
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Metadata scan in progress' })).toBeVisible()
  state.source = {
    ...state.source,
    sync_status: null,
    connection_health: 'untested',
    asset_count: 0,
    last_successful_sync_at: null,
  }
  state.overview = {
    ...overview,
    scans_total: 0,
    scans_succeeded: 0,
    scans_partial: 0,
    assets_created: 0,
    chart_scans: [],
    recent_scans: [],
    latest_completed_scan: null,
    last_successful_scan: null,
  }
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Checks incomplete' })).toBeVisible()
  await expect(page.getByText('No completed scans in this period.')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'No metadata discovered yet' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Scan metadata', exact: true })).toHaveCount(1)
  await page.screenshot({ path: `${evidence}/empty-source.png`, fullPage: true })
  let release
  state.hold = new Promise((resolve) => {
    release = resolve
  })
  await page.reload()
  await expect(
    page.getByRole('status').filter({ hasText: 'Loading scan statistics' }),
  ).toBeAttached()
  await page.screenshot({ path: `${evidence}/statistics-loading.png`, fullPage: true })
  release()
  state.hold = null
  state.source = { ...state.source, is_active: false }
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Source system inactive' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Scan metadata', exact: true })).toBeDisabled()
  await page.screenshot({ path: `${evidence}/source-inactive.png`, fullPage: true })
  await page.getByRole('link', { name: 'View scan history' }).focus()
  await expect(page.getByRole('link', { name: 'View scan history' })).toBeFocused()
  await page.getByRole('link', { name: 'View scan history' }).press('Enter')
  await expect(page).toHaveURL(/\/history$/)
  state.admin = false
  await page.goto(route)
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Catalogue composition' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Scan metadata', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Test connection', exact: true })).toHaveCount(0)
  await expect(
    page.getByRole('navigation', { name: 'Source system sections' }).getByRole('link', {
      name: 'Settings',
      exact: true,
    }),
  ).toHaveCount(0)
  // Domain owners can start saved scans while connection administration remains hidden.
  state.owner = true
  state.source = { ...state.source, is_active: true }
  await page.reload()
  await expect(
    page.getByRole('button', { name: 'Scan metadata', exact: true }).first(),
  ).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Test connection', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Edit description', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Edit description', exact: true }).click()
  await page.getByLabel('Description', { exact: true }).fill('Owner-maintained source description')
  await page.screenshot({ path: `${evidence}/description-editor.png`, fullPage: true })
  await page.getByRole('button', { name: 'Save description', exact: true }).click()
  await expect(page.locator('.marketplace-page-header .source-description')).toHaveText(
    'Owner-maintained source description',
  )
  expect(state.writes).toEqual([{ description: 'Owner-maintained source description' }])
})
