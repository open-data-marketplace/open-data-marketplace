import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'
// Headless Chrome hides native scrollbars by default; retain them for real track and thumb interaction coverage.
test.use({
  launchOptions: {
    ignoreDefaultArgs: ['--hide-scrollbars'],
    ...(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE
      ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE }
      : {}),
  },
})
const evidence = new URL('../../../test-results/marketplace-catalog-domains', import.meta.url)
  .pathname
// Only visibility changes; the revision-guarded save retains saved destinations for hidden domains.
for (const width of [1440, 390])
  for (const theme of ['light', 'dark'])
    test(`mapped Marketplace domains ${width} ${theme}`, async ({ page }) => {
      await mkdir(evidence, { recursive: true })
      await sourceScanHistoryFixture(page)
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme: theme })
      const domains = [
        { domain_id: 1, domain_name: 'Customer', within_domain: null, cross_domain: null },
        {
          domain_id: 2,
          domain_name: 'Finance',
          within_domain: 'existing_destination',
          cross_domain: null,
        },
        { domain_id: 3, domain_name: 'Human Resources', within_domain: null, cross_domain: null },
      ]
      let eligible = [1],
        saved
      await page.route('**/api/source-systems/42/marketplace-catalogs**', (route) => {
        if (route.request().url().includes('/available'))
          return route.fulfill({
            json: {
              catalogs: ['customer_prod', 'existing_destination'],
              eligible_domain_ids: eligible,
              catalogs_by_domain: eligible.length ? { 1: ['customer_prod'] } : {},
            },
          })
        if (route.request().method() === 'PUT') {
          saved = route.request().postDataJSON()
          return route.fulfill({ json: { revision: 'v2', domains: saved.domains } })
        }
        return route.fulfill({ json: { revision: 'v1', domains } })
      })
      await page.goto('/#admin/technical-metadata/source-systems/42/marketplace-catalogs')
      const table = page.locator('.marketplace-catalogs__table')
      await expect(table.locator('tbody tr')).toHaveCount(1)
      await expect(table).toContainText('Customer')
      await expect(table).not.toContainText('Finance')
      await expect(table).not.toContainText('Human Resources')
      await page.screenshot({
        path: `${evidence}/mapped-domains-${width}-${theme}.png`,
        fullPage: true,
      })
      await page
        .getByRole('button', {
          name: 'Customer within-domain catalog: Select a catalog',
          exact: true,
        })
        .click()
      await expect(
        page.getByRole('option', { name: 'existing_destination', exact: true }),
      ).toHaveCount(0)
      await page.getByRole('option', { name: 'customer_prod', exact: true }).click()
      await page.getByRole('button', { name: 'Save assignments', exact: true }).click()
      await expect(page.getByText('Catalog assignments saved.')).toBeVisible()
      expect(saved.domains.find((row) => row.domain_id === 2).within_domain).toBe(
        'existing_destination',
      )
      eligible = []
      await page.getByRole('button', { name: 'Refresh catalogs', exact: true }).click()
      await expect(table.locator('tbody tr')).toHaveCount(0)
      await expect(
        page.getByText('No Data Domains have catalogs assigned by the published mappings.'),
      ).toBeVisible()
      await page.screenshot({
        path: `${evidence}/empty-domains-${width}-${theme}.png`,
        fullPage: true,
      })
    })

for (const width of [1440, 390])
  for (const theme of ['light', 'dark'])
    test(`catalog scrollbar stays open and options stay domain-scoped ${width} ${theme}`, async ({
      page,
    }) => {
      // Force a visible native scrollbar so track clicks and thumb dragging reproduce the reported focus transition.
      await sourceScanHistoryFixture(page)
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      const customer = Array.from(
        { length: 200 },
        (_, index) => `customer_${String(index).padStart(3, '0')}`,
      )
      const domains = [
        { domain_id: 1, domain_name: 'Customer', within_domain: null, cross_domain: null },
      ]
      await page.route('**/api/source-systems/42/marketplace-catalogs**', (route) =>
        route.fulfill({
          json: route.request().url().includes('/available')
            ? {
                catalogs: [...customer, 'finance_only'],
                eligible_domain_ids: [1],
                catalogs_by_domain: { 1: customer },
              }
            : { revision: 'v1', domains },
        }),
      )
      await page.goto('/#admin/technical-metadata/source-systems/42/marketplace-catalogs')
      await page.addStyleTag({
        content:
          '.catalog-picker__results { scrollbar-gutter: stable; } .catalog-picker__results::-webkit-scrollbar { width: 16px; } .catalog-picker__results::-webkit-scrollbar-thumb { background: #888; } .catalog-picker__results::-webkit-scrollbar-track { background: #eee; }',
      })
      const picker = page.locator('.catalog-picker').first()
      await picker.getByRole('button').click()
      const list = picker.getByRole('listbox')
      await expect(picker.getByRole('status')).toHaveText('200 matches out of 200 catalogs')
      await expect(picker.getByRole('option', { name: 'finance_only', exact: true })).toHaveCount(0)
      const bounds = await list.boundingBox()
      expect(bounds).not.toBeNull()
      expect(
        await list.evaluate((element) => element.offsetWidth - element.clientWidth),
      ).toBeGreaterThan(0)
      await page.mouse.click(bounds.x + bounds.width - 8, bounds.y + bounds.height - 25)
      await expect(list).toBeVisible()
      await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
      await list.evaluate((element) => {
        element.scrollTop = 0
      })
      await picker.getByRole('combobox').focus()
      await page.mouse.move(bounds.x + bounds.width - 8, bounds.y + 8)
      await page.mouse.down()
      await page.mouse.move(bounds.x + bounds.width - 8, bounds.y + 150, { steps: 12 })
      await page.mouse.up()
      await expect(list).toBeVisible()
      await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
      await mkdir('../test-results/catalog-picker-domain-options', { recursive: true })
      await page.screenshot({
        path: `../test-results/catalog-picker-domain-options/scrollbar-${width}-${theme}.png`,
        fullPage: true,
      })
      await picker.getByRole('combobox').fill('finance')
      await expect(picker.getByText('No matching catalogs', { exact: true })).toBeVisible()
      await picker.getByRole('combobox').press('Escape')
      await expect(list).toHaveCount(0)
      await picker.getByRole('button').click()
      await page.mouse.click(5, 5)
      await expect(list).toHaveCount(0)
    })

// Match the approved compact destinations composition with representative mapped domains.
for (const [width, height, theme] of [
  [1440, 1089, 'light'],
  [1920, 1080, 'light'],
  [768, 1024, 'light'],
  [390, 900, 'light'],
  [1440, 900, 'dark'],
  [390, 900, 'dark'],
])
  test(`compact catalog destinations design ${width} ${theme}`, async ({ page }) => {
    await sourceScanHistoryFixture(page)
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (appearance) => localStorage.setItem('marketplace-appearance', appearance),
      theme,
    )
    const domains = [
      'Banking',
      'Customer',
      'Finance',
      'International',
      'Life & Pensions',
      'Non-Life',
      'Reinsurance',
      'Risk',
    ].map((domain_name, index) => ({
      domain_id: index + 1,
      domain_name,
      within_domain: null,
      cross_domain: null,
    }))
    await page.route('**/api/source-systems/42/marketplace-catalogs**', (route) =>
      route.fulfill({
        json: route.request().url().includes('/available')
          ? {
              catalogs: Array.from({ length: 3935 }, (_, index) => `catalog_${index}`),
              eligible_domain_ids: domains.map((row) => row.domain_id),
              catalogs_by_domain: Object.fromEntries(
                domains.map((row) => [row.domain_id, ['catalog_1']]),
              ),
            }
          : { revision: 'v1', domains },
      }),
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/marketplace-catalogs')
    await expect(page.locator('.marketplace-catalogs__table tbody tr')).toHaveCount(8)
    await expect(
      page.getByRole('heading', { name: 'Secure access for approved Use Case Activities' }),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: 'Save assignments', exact: true })).toBeDisabled()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    if (width >= 1440) {
      const row = await page.locator('.marketplace-catalogs__table tbody tr').first().boundingBox()
      expect(row.height).toBeLessThanOrEqual(48)
    }
    await mkdir('../test-results/marketplace-catalogs-redesign', { recursive: true })
    await page.screenshot({
      path: `../test-results/marketplace-catalogs-redesign/destinations-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByRole('searchbox', { name: 'Filter Data Domains' }).fill('Customer')
    await expect(page.locator('.marketplace-catalogs__table tbody tr')).toHaveCount(1)
  })

// Reuse the mapping page's exact loading dialog while Marketplace destinations fetch their own options.
for (const [width, theme] of [
  [1440, 'light'],
  [390, 'dark'],
])
  test(`Marketplace catalogs shared fetching popup ${width} ${theme}`, async ({ page }) => {
    await sourceScanHistoryFixture(page)
    await page.setViewportSize({ width, height: 900 })
    await page.addInitScript(
      (appearance) => localStorage.setItem('marketplace-appearance', appearance),
      theme,
    )
    let release
    let gate = new Promise((resolve) => {
      release = resolve
    })
    const domains = [
      { domain_id: 1, domain_name: 'Customer', within_domain: null, cross_domain: null },
    ]
    await page.route('**/api/source-systems/42/marketplace-catalogs**', async (route) => {
      if (route.request().url().includes('/available')) {
        await gate
        return route.fulfill({
          json: {
            catalogs: ['customer_prod'],
            eligible_domain_ids: [1],
            catalogs_by_domain: { 1: ['customer_prod'] },
          },
        })
      }
      return route.fulfill({ json: { revision: 'v1', domains } })
    })
    await page.goto('/#admin/technical-metadata/source-systems/42/marketplace-catalogs')
    const dialog = page.getByRole('dialog', { name: 'Fetching catalogs...' })
    await expect(dialog).toBeVisible()
    await expect(dialog).toContainText('Retrieving catalogs from Unity Catalog.')
    await expect(dialog).toContainText('This may take a few seconds.')
    await expect(dialog).toContainText('This window will close automatically.')
    await expect(dialog.getByRole('button')).toHaveCount(0)
    await mkdir('../test-results/marketplace-catalog-fetch-popup', { recursive: true })
    await page.screenshot({
      path: `../test-results/marketplace-catalog-fetch-popup/loading-${width}-${theme}.png`,
    })
    release()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.marketplace-catalogs__table tbody tr')).toHaveCount(1)
    gate = new Promise((resolve) => {
      release = resolve
    })
    await page.getByRole('button', { name: 'Refresh catalogs', exact: true }).click()
    await expect(dialog).toBeVisible()
    release()
    await expect(dialog).toHaveCount(0)
  })

test('Unity Catalog connection failures replace destinations with an actionable notice', async ({
  page,
}, testInfo) => {
  // A failed provider read presents one issue bar, even if saved assignment loading also fails.
  await sourceScanHistoryFixture(page)
  let unavailable = true
  await page.route('**/api/source-systems/42/marketplace-catalogs**', (route) => {
    if (unavailable)
      return route.fulfill({ status: 404, json: { detail: 'Source system connection not found' } })
    return route.fulfill({
      json: route.request().url().includes('/available')
        ? {
            catalogs: ['banking_prod'],
            eligible_domain_ids: [7],
            catalogs_by_domain: { 7: ['banking_prod'] },
          }
        : {
            revision: 'v1',
            domains: [
              { domain_id: 7, domain_name: 'Banking', within_domain: null, cross_domain: null },
            ],
          },
    })
  })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#admin/technical-metadata/source-systems/42/marketplace-catalogs')
      const notice = page.locator('.marketplace-catalogs__notice.source-error')
      await expect(notice).toHaveCount(1)
      await expect(notice).toContainText(
        'Catalogs could not be fetched from Unity Catalog. Check the source system configuration and try again.',
      )
      await expect(page.locator('.marketplace-catalogs__destinations')).toHaveCount(0)
      await expect(
        page.getByText('Source system connection not found', { exact: false }),
      ).toHaveCount(0)
      await expect(page.getByRole('dialog')).toHaveCount(0)
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      await page.screenshot({
        path: testInfo.outputPath(`connection-${theme}-${width}.png`),
        fullPage: true,
      })
    }
  }
  // Corrected configuration can be retried without leaving a stale assignment-loading error.
  unavailable = false
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.marketplace-catalogs__destinations')).toBeVisible()
  await expect(page.locator('.marketplace-catalogs__table')).toContainText('Banking')
  await expect(page.locator('.marketplace-catalogs__notice.source-error')).toHaveCount(0)
})
