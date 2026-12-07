import { test, expect } from '../fixtures/browser.mjs'
import { sourceOverview } from '../fixtures/sourceOverview.mjs'
import profiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }

const route = '/#admin/technical-metadata/source-systems/1/catalogs'
const catalogs = [
  {
    id: 20,
    name: 'customer_analytics',
    description: 'Governed customer analytics and reporting.',
    asset_type_code: 'catalog',
    status: 'active',
    last_seen_at: '2026-11-15T09:45:00Z',
    descendant_counts: { schema: 2, table: 7, view: 3, column: 100 },
    attributes: {},
  },
  {
    id: 30,
    name: 'finance',
    description: 'Financial reporting and planning.',
    asset_type_code: 'catalog',
    status: 'active',
    last_seen_at: '2026-11-15T09:45:00Z',
    descendant_counts: { schema: 1, table: 4, view: 1, column: 40 },
    attributes: {},
  },
]

async function catalogue(page) {
  const { state, unexpected } = await sourceOverview(page)
  state.source = {
    ...state.source,
    name: 'Customer Analytics Unity Catalog',
    source_type: 'unity_catalog',
    connector_configuration: profiles.find((profile) => profile.code === 'unity_catalog'),
    asset_counts: { catalog: 2, schema: 3, table: 11, view: 4, column: 140 },
  }
  const browser = { fail: false, empty: false, hold: null, queries: [] }
  await page.route('**/api/source-systems/1/assets?**', async (request) => {
    const query = new URL(request.request().url()).searchParams
    browser.queries.push(Object.fromEntries(query))
    if (query.get('asset_type_codes') === 'catalog')
      return request.fulfill({ json: { items: catalogs, total: catalogs.length } })
    if (browser.hold) await browser.hold
    if (browser.fail) return request.fulfill({ status: 503, json: { detail: 'Unavailable' } })
    const catalog =
      catalogs.find((item) => item.id === Number(query.get('container_id'))) ?? catalogs[0]
    const items =
      browser.empty || query.get('asset_type_codes') !== 'schema'
        ? []
        : [
            {
              ...catalog,
              id: catalog.id + 1,
              asset_type_code: 'schema',
              name: catalog.id === 20 ? 'customer_core' : 'financial_reporting',
              description: 'Curated reporting schema.',
            },
          ]
    return request.fulfill({ json: { items, total: items.length } })
  })
  await page.route('**/api/assets/20?**', (request) =>
    request.fulfill({
      json: {
        ...catalogs[0],
        asset_type: { id: 1, name: 'Catalog', code: 'catalog' },
        resolved_domain_kind: 'enterprise_shared',
        attributes: { items: [] },
        scan_eligible: true,
        external_qualified_name: 'customer_analytics',
      },
    }),
  )
  return { browser, unexpected }
}

test('catalog selection and linked schemas share the database browsing experience', async ({
  page,
}, testInfo) => {
  const { unexpected } = await catalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.addInitScript(() => localStorage.removeItem('marketplace-appearance'))
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [1024, 768],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto(route)
      const selected = page.getByRole('region', { name: 'Selected catalog', exact: true })
      await expect(selected.getByRole('heading', { name: 'customer_analytics' })).toBeVisible()
      await expect(selected.getByRole('link', { name: 'customer_core', exact: true })).toBeVisible()
      // Physical names open the stable Asset identity; chevrons still select local container contents.
      await expect(
        page.getByRole('link', { name: 'customer_analytics', exact: true }),
      ).toHaveAttribute('href', '#assets/20')
      await expect(
        selected.getByRole('link', { name: 'customer_core', exact: true }),
      ).toHaveAttribute('href', '#assets/21')
      await expect(page.getByRole('tab', { name: 'Schemas', exact: true })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await expect(page.locator('.source-selected-row')).toContainText('customer_analytics')
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      // Page navigation matches Asset detail: transparent, unboxed and using shared tab spacing.
      const navigation = await page.locator('.source-detail-shell').evaluate((element) => {
        const shell = getComputedStyle(element)
        const tabs = getComputedStyle(element.querySelector('.source-tabs'))
        return {
          background: shell.backgroundColor,
          border: shell.borderTopWidth,
          radius: shell.borderTopLeftRadius,
          gap: tabs.columnGap,
          sharedGap: shell.getPropertyValue('--space-5').trim(),
        }
      })
      expect(navigation.background).toBe('rgba(0, 0, 0, 0)')
      expect(navigation.border).toBe('0px')
      expect(navigation.radius).toBe('0px')
      expect(navigation.gap).toBe(navigation.sharedGap)
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
        .toBe(false)
      const geometry = await page.locator('.source-database-browser').evaluate((element) => {
        const root = element.querySelector('.source-asset-browser').getBoundingClientRect()
        const selected = element.querySelector('.source-selected-database').getBoundingClientRect()
        return {
          below: selected.top >= root.bottom,
          aligned: Math.abs(root.left - selected.left) < 2,
        }
      })
      expect(geometry).toEqual({ below: true, aligned: true })
      await page.screenshot({
        path: testInfo.outputPath(`catalogs-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  // Catalog row cells select local contents without following the Asset name link.
  const financeRow = page
    .locator('.source-database-browser > .source-asset-browser tbody tr')
    .filter({ has: page.getByRole('link', { name: 'finance', exact: true }) })
  await financeRow.locator('td').nth(2).click()
  await expect(page).toHaveURL(/browser_catalog_selected=30/)
  await expect(financeRow).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByRole('link', { name: 'financial_reporting', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'View customer_analytics', exact: true }).click()
  await page.getByRole('button', { name: 'View finance', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'finance', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'financial_reporting', exact: true })).toBeVisible()
  await expect(page).toHaveURL(/browser_catalog_selected=30/)
  await page.reload()
  await expect(page.locator('.source-selected-row')).toContainText('finance')
  await page.getByRole('button', { name: 'View customer_analytics', exact: true }).click()
  await page.getByRole('button', { name: 'View details', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Asset details', exact: true })).toContainText(
    'Enterprise shared',
  )
  await page.getByRole('button', { name: 'Close Asset details' }).click()
  await expect(page.getByRole('tab', { name: 'Schemas', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await page.getByRole('tab', { name: 'Views', exact: true }).click()
  await expect(page.getByRole('tabpanel')).toContainText('No views discovered yet')
  await page.getByRole('button', { name: 'View finance', exact: true }).click()
  await expect(page.getByRole('tab', { name: 'Schemas', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  // The source navigation keeps the full hierarchy in one Data Assets section.
  const navigation = page.getByRole('navigation', { name: 'Source system sections', exact: true })
  await expect(
    navigation.getByRole('link', { name: /^(Schemas|Tables & views|Columns|Relationships)/ }),
  ).toHaveCount(0)
  await navigation.getByRole('link', { name: 'Overview', exact: true }).click()
  await navigation.getByRole('link', { name: 'Data Assets', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Selected catalog', exact: true })).toBeVisible()
  expect(errors).toEqual([])
  expect(unexpected).toEqual([])
})

test('linked schema loading, failure recovery and empty results stay explicit', async ({
  page,
}, testInfo) => {
  const { browser } = await catalogue(page)
  let release
  browser.hold = new Promise((resolve) => (release = resolve))
  await page.goto(route)
  await expect(page.getByRole('status').filter({ hasText: 'Loading schemas' })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('schemas-loading.png'), fullPage: true })
  browser.fail = true
  release()
  await expect(page.getByRole('alert')).toContainText('Unable to load schemas')
  await page.screenshot({ path: testInfo.outputPath('schemas-error.png'), fullPage: true })
  browser.fail = false
  browser.empty = true
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByRole('tabpanel')).toContainText('No schemas discovered yet')
  await page.screenshot({ path: testInfo.outputPath('schemas-empty.png'), fullPage: true })
  expect(browser.queries.at(-1)).toMatchObject({
    asset_type_codes: 'schema',
    container_id: '20',
  })
})

test('catalog name-cell whitespace selects contents while the name link opens its Asset', async ({
  page,
}, testInfo) => {
  // A link must not stretch over blank row space intended to refresh the selected catalog panel.
  await catalogue(page)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto(`${route}?browser_catalog_selected=20`)
      await page.reload()
      await expect(page.locator('.source-selected-database h3')).toHaveText('customer_analytics')
      const rows = page.locator('.source-database-browser > .source-asset-browser tbody tr')
      const finance = rows.filter({ has: page.getByRole('link', { name: 'finance', exact: true }) })
      const cell = finance.locator('td').first()
      await cell.scrollIntoViewIfNeeded()
      const bounds = await cell.boundingBox()
      const link = finance.getByRole('link', { name: 'finance', exact: true })
      const nameBounds = await link.boundingBox()
      const blankX = bounds.width - 20
      expect(nameBounds.x + nameBounds.width).toBeLessThan(bounds.x + blankX)
      await cell.click({ position: { x: blankX, y: bounds.height / 2 } })
      await expect(page).toHaveURL(/source-systems\/1\/catalogs\?.*browser_catalog_selected=30/)
      const selected = page.locator('.source-selected-database')
      await expect(selected.getByRole('heading', { name: 'finance', exact: true })).toBeVisible()
      await expect(
        selected.getByRole('link', { name: 'financial_reporting', exact: true }),
      ).toBeVisible()
      await expect(finance).toHaveAttribute('aria-selected', 'true')
      // A different noninteractive row cell refreshes the panel back to the other catalog.
      await rows.first().locator('td').nth(2).click()
      await expect(
        selected.getByRole('heading', { name: 'customer_analytics', exact: true }),
      ).toBeVisible()
      await cell.click({ position: { x: blankX, y: bounds.height / 2 } })
      await expect(
        selected.getByRole('link', { name: 'financial_reporting', exact: true }),
      ).toBeVisible()
      await page.screenshot({
        path: testInfo.outputPath(`selection-${theme}-${width}.png`),
        fullPage: true,
      })
    }
  }
  // Navigation remains an ordinary Asset link with a distinct target from local row selection.
  await page.getByRole('link', { name: 'finance', exact: true }).click()
  await expect(page).toHaveURL(/#assets\/30$/)
})
