import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// Live evidence uses a local development reader; no application records are created or modified.
const session = process.env.DOMAIN_QUALITY_BROWSER_SESSION
const output = process.env.E2E_ARTIFACT_DIR ?? '../test-results/domain-quality'
test.use({ storageState: session })
test.skip(!session, 'Requires DOMAIN_QUALITY_BROWSER_SESSION for a populated development catalogue')
let domainId
async function openDomain(page) {
  const response = await page.request.get('/api/domains?limit=1000')
  expect(response.ok()).toBe(true)
  const domains = await response.json()
  const banking = domains.find((domain) => domain.name === 'Banking')
  expect(banking).toBeTruthy()
  domainId = banking.id
  await page.goto(`/#domains/${domainId}`)
  await expect(page.getByRole('heading', { name: 'Banking', exact: true })).toBeVisible()
}

test('Domain quality toolbar aligns and wraps both inventories', async ({ page }) => {
  // Embedded filter controls share rows without overlap, including the mobile disclosure.
  test.setTimeout(120000)
  await mkdir(output, { recursive: true })
  await openDomain(page)
  await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
  await expect(page.locator('.domain-quality-metrics')).toHaveAttribute('aria-busy', 'false')
  const inventory = page.locator('.domain-quality-inventory')
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    for (const width of [1920, 1440, 768, 390]) {
      await page.setViewportSize({ width, height: width === 1920 ? 1080 : 900 })
      let assetsToolbar
      for (const view of ['Assets', 'Checks']) {
        const toggle = inventory.getByRole('button', { name: new RegExp(`^${view} \\d+`) })
        if (!(await toggle.isVisible()))
          await inventory.getByRole('button', { name: /^Filters/ }).click()
        await toggle.click()
        const filters = inventory.locator('.data-quality__filters')
        const disclosure = filters.getByRole('button', { name: /^Filters/ })
        if (
          (await disclosure.count()) &&
          (await disclosure.getAttribute('aria-expanded')) === 'false'
        )
          await disclosure.click()
        await expect(inventory.locator('.data-quality__table tbody tr').first()).toBeVisible()
        const metricsBox = await page.locator('.domain-quality-metrics').boundingBox()
        const layoutBox = await inventory
          .locator('.marketplace-detail-layout--filter')
          .boundingBox()
        expect(Math.abs(layoutBox.x - metricsBox.x)).toBeLessThan(1)
        expect(Math.abs(layoutBox.width - metricsBox.width)).toBeLessThan(1)
        const geometry = await filters.evaluate((element) => {
          const box = element.getBoundingClientRect()
          const controls = [...element.querySelectorAll('input,select,button')]
            .filter((control) => control.getBoundingClientRect().width > 0)
            .map((control) => control.getBoundingClientRect().toJSON())
          return {
            height: box.height,
            contained: controls.every(
              (control) => control.left >= box.left - 1 && control.right <= box.right + 1,
            ),
            separated: controls.every((control, index) =>
              controls
                .slice(index + 1)
                .every(
                  (other) =>
                    control.right <= other.left ||
                    other.right <= control.left ||
                    control.bottom <= other.top ||
                    other.bottom <= control.top,
                ),
            ),
            selects: [...element.querySelectorAll('select')].map((select) =>
              select.getBoundingClientRect().toJSON(),
            ),
          }
        })
        expect(geometry.contained).toBe(true)
        expect(geometry.separated).toBe(true)
        // Changing inventories must not move or restyle their shared search and view switch.
        const toolbar = await filters.evaluate((element) => {
          const panel = element.getBoundingClientRect()
          return ['.data-quality__search-control', '.domain-quality-switch'].map((selector) => {
            const control = element.querySelector(selector)
            const box = control.getBoundingClientRect()
            const style = getComputedStyle(control)
            return {
              x: box.x - panel.x,
              y: box.y - panel.y,
              width: box.width,
              height: box.height,
              font: style.font,
              color: style.color,
              background: style.backgroundColor,
              borderRadius: style.borderRadius,
            }
          })
        })
        if (view === 'Assets') assetsToolbar = toolbar
        else
          for (const [index, control] of toolbar.entries()) {
            const baseline = assetsToolbar[index]
            for (const property of ['x', 'y', 'width', 'height'])
              expect(Math.abs(control[property] - baseline[property])).toBeLessThan(1)
            for (const property of ['font', 'color', 'background', 'borderRadius'])
              expect(control[property]).toBe(baseline[property])
          }
        if (width >= 1440) {
          expect(geometry.height).toBeLessThan(160)
          expect(geometry.selects[0].top).toBe(geometry.selects[1].top)
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        await page.locator('.domain-quality-card').screenshot({
          path: `${output}/toolbar-${view.toLowerCase()}-${width}-${theme}.png`,
          animations: 'disabled',
        })
      }
    }
  }
})

test('Banking inventories, evidence, maturity drilldowns and responsive screenshots', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await mkdir(output, { recursive: true })
  await page.setViewportSize({ width: 1440, height: 1000 })
  await openDomain(page)
  await page.screenshot({ path: `${output}/overview-authenticated.png`, fullPage: true })
  const heroBefore = await page.locator('.domain-detail-hero').boundingBox()
  await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
  await expect(page.locator('.domain-maturity-metric')).toHaveCount(3)
  await expect(page.locator('.domain-quality-metrics')).toHaveAttribute('aria-busy', 'false')
  const heroAfter = await page.locator('.domain-detail-hero').boundingBox()
  expect(heroAfter).toEqual(heroBefore)
  await expect(page.locator('#quality-domain-filter-trigger')).toHaveCount(0)
  await page.locator('#quality-type-filter').selectOption({ label: 'Table' })
  await expect(page.locator('.data-quality__table tbody tr').first()).toContainText('Table')
  await page.locator('#quality-status-filter').selectOption('green')
  await expect(page.locator('.dq-score-trigger').first()).toBeVisible({ timeout: 30000 })
  await page.locator('.dq-score-trigger').first().click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByRole('dialog')).toContainText('Checks')
  await page.keyboard.press('Escape')
  await page
    .locator('.domain-quality-inventory')
    .getByRole('button', { name: 'Clear all', exact: true })
    .click()
  await expect(page.locator('#quality-type-filter')).toHaveValue('')
  await expect(page.locator('#quality-status-filter')).toHaveValue('')
  await expect(page.locator('.data-quality__table tbody tr').first()).toBeVisible()
  await page.locator('.domain-quality-heading h2').click()
  await page.screenshot({ path: `${output}/assets-desktop.png`, fullPage: true })
  for (const metric of await page.locator('.domain-maturity-metric').all()) {
    await metric.click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await expect(page.getByRole('dialog').getByRole('status')).toHaveCount(0)
    await expect(page.getByRole('dialog').getByRole('alert')).toHaveCount(0)
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog')).toHaveCount(0)
  }
  await page.getByRole('button', { name: /^Checks \d+/ }).click()
  await expect(page.locator('#checks-domain-trigger')).toHaveCount(0)
  await expect(page.locator('.quality-checks__history').first()).toBeVisible()
  await page.locator('#checks-severity').selectOption('critical')
  await page
    .locator('.domain-quality-inventory')
    .getByRole('button', { name: 'Clear all', exact: true })
    .click()
  await expect(page.locator('#checks-severity')).toHaveValue('')
  await page.locator('.quality-checks__history').first().click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByRole('dialog')).toContainText('Recent results')
  await page.keyboard.press('Escape')
  await page.screenshot({ path: `${output}/checks-desktop.png`, fullPage: true })
  for (const [width, height, theme] of [
    [1920, 1080, 'light'],
    [768, 1024, 'light'],
    [390, 844, 'light'],
    [390, 844, 'dark'],
    [1440, 1000, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await page.getByRole('button', { name: /^Assets \d+/ }).click()
    await expect(page.locator('.data-quality__table tbody tr').first()).toBeVisible()
    const main = await page.locator('.domain-quality-card').boundingBox()
    const sidebar = await page.locator('.domain-maturity-card').boundingBox()
    if (width <= 1100) expect(sidebar.y).toBeGreaterThan(main.y + main.height - 1)
    else {
      expect(Math.abs(main.y - sidebar.y)).toBeLessThan(1)
      expect(sidebar.width / (main.width + sidebar.width)).toBeCloseTo(0.28, 1)
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.locator('.domain-quality-heading h2').click()
    await page.screenshot({ path: `${output}/assets-${width}-${theme}.png`, fullPage: true })
    if (width === 390 && theme === 'light') {
      await page.getByRole('button', { name: /^Checks \d+/ }).click()
      await expect(page.locator('.quality-checks__history').first()).toBeVisible({ timeout: 30000 })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.locator('.domain-quality-heading h2').click()
      await page.screenshot({ path: `${output}/checks-390-light.png`, fullPage: true })
    }
  }
  await page.locator('.domain-maturity-card > a').click()
  await expect(page).toHaveURL(new RegExp(`data-management-maturity\\?domains=${domainId}`))
  expect(errors).toEqual([])
})

test('summary, inventory and maturity loading, empty and error states', async ({ page }) => {
  await openDomain(page)
  let release
  const gate = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/data-quality/overview?*', async (route) => {
    await gate
    await route.continue()
  })
  await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
  await expect(
    page
      .locator('.marketplace-loading-rows')
      .filter({ hasText: 'Loading Data Quality assessments…' }),
  ).toBeVisible()
  release()
  await expect(page.locator('.data-quality__table tbody tr').first()).toBeVisible()
  await page.unroute('**/api/data-quality/overview?*')
  await page.route('**/api/data-quality/overview?*', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    await route.fulfill({ json: { ...body, items: [], total: 0 } })
  })
  await page.locator('#quality-status-filter').selectOption('red')
  await expect(page.getByText('No Data Assets match these filters.')).toBeVisible()
  await page.unroute('**/api/data-quality/overview?*')
  await page.route('**/api/data-quality/overview?*', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Unavailable' } }),
  )
  await page.locator('#quality-status-filter').selectOption('amber')
  await expect(page.getByText('Data Quality information could not be loaded.')).toBeVisible()
  await page.unroute('**/api/data-quality/overview?*')
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByText('Data Quality information could not be loaded.')).toHaveCount(0)
  // The sidebar reports a failed read instead of showing stale percentages.
  await page.route('**/api/domains/*/maturity-summary', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Unavailable' } }),
  )
  await page.getByRole('tab', { name: 'Overview', exact: true }).click()
  await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
  await expect(page.getByText('Maturity indicators could not be loaded.')).toBeVisible()
})
