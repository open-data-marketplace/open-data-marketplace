import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'
const evidence =
  process.env.SCAN_HISTORY_EVIDENCE ||
  new URL('../../../test-results/scan-history-ui/legacy', import.meta.url).pathname

// All writes are intercepted by the UI fixture; this suite never starts a real source scan.
test('compact history filtering, disclosure, pagination and source actions', async ({ page }) => {
  await mkdir(evidence, { recursive: true })
  const state = await sourceScanHistoryFixture(page)
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  await page.goto('/#admin/technical-metadata/source-systems/42/history')
  await page.getByRole('button', { name: 'View scan activity and lineage history' }).click()
  await expect(page.locator('.scan-row')).toHaveCount(8)
  await expect(page.locator('.scan-details-row')).toHaveCount(0)
  await expect(page.locator('.scan-kpi').nth(1)).toContainText('4m 53s')
  await expect(page.locator('.scan-kpi').nth(2)).toContainText('8,371')
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: `${evidence}/desktop-collapsed.png`, fullPage: true })
  const first = page.getByRole('button', { name: 'Toggle details for scan 17', exact: true })
  await first.focus()
  await page.keyboard.press('Enter')
  await expect(first).toHaveAttribute('aria-expanded', 'true')
  await expect(page.locator('#scan-details-17')).toContainText(
    'Previously imported relationships are preserved.',
  )
  await expect(page.locator('#scan-details-17 .source-lineage-result')).toHaveCount(0)
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: `${evidence}/desktop-expanded.png`, fullPage: true })
  await page.getByRole('button', { name: 'Toggle details for scan 16', exact: true }).click()
  await expect(page.locator('#scan-details-17')).toHaveCount(0)
  await expect(page.locator('#scan-details-16')).toContainText('20 observations')
  await expect(page.locator('#scan-details-16')).toContainText('9 unsupported')
  await page.getByText('View scan details', { exact: false }).click()
  await expect(page.locator('#scan-details-16')).toContainText('Views')
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: `${evidence}/desktop-lineage.png`, fullPage: true })
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page.locator('.scan-row')).toHaveCount(8)
  await expect(
    page.getByRole('button', { name: 'Toggle details for scan 9', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Toggle details for scan 9', exact: true }).click()
  await expect(page.locator('#scan-details-9')).toContainText('provider_unavailable')
  await page.getByRole('combobox', { name: 'Filter scans by status' }).selectOption('cancelled')
  await expect(page.locator('.scan-row')).toHaveCount(1)
  await expect(page.locator('.scan-row')).toContainText('Cancelled')
  await expect(page.locator('.scan-kpi').first()).toContainText('Succeeded')
  await page.getByRole('combobox', { name: 'Filter scans by status' }).selectOption('')
  await page.getByRole('searchbox', { name: 'Search scans', exact: true }).fill('Scheduled')
  await expect(page.locator('.scan-row')).toHaveCount(1)
  await expect(
    page.getByRole('button', { name: 'Toggle details for scan 6', exact: true }),
  ).toBeVisible()
  await page.getByRole('searchbox', { name: 'Search scans', exact: true }).fill('no-match')
  await expect(page.getByText('No scans match your filters.')).toBeVisible()
  await page.getByRole('searchbox', { name: 'Search scans', exact: true }).fill('')
  await expect(page.locator('.scan-row')).toHaveCount(8)
  await page.getByRole('button', { name: 'Refresh scan history', exact: true }).click()
  await expect(page.locator('.scan-row')).toHaveCount(8)
  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'About this source' })).toBeVisible()
  await page.getByRole('link', { name: 'Scan history', exact: true }).click()
  await page.getByRole('button', { name: 'View scan activity and lineage history' }).click()
  await expect(page.locator('.scan-row')).toHaveCount(8)
  await page.getByRole('button', { name: 'Test connection', exact: true }).click()
  await expect.poll(() => state.tested).toBe(1)
  await page.getByRole('button', { name: 'Scan metadata', exact: true }).click()
  await expect.poll(() => state.submitted).toBe(1)
  await expect(page.getByRole('dialog')).toBeVisible()
  expect(errors).toEqual([])
})

test('history loading, empty and retry states', async ({ page }) => {
  const state = await sourceScanHistoryFixture(page)
  const reference = state.rows
  state.rows = []
  state.source.latest_sync_run = null
  let release
  state.historyGate = new Promise((resolve) => {
    release = resolve
  })
  await page.goto('/#admin/technical-metadata/source-systems/42/history')
  await page.getByRole('button', { name: 'View scan activity and lineage history' }).click()
  await expect(page.getByText('Loading scan history…')).toBeVisible()
  release()
  state.historyGate = null
  await expect(page.getByText('No scans have been queued yet.')).toBeVisible()
  state.failHistory = true
  await page.getByRole('button', { name: 'Refresh scan history', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Unable to load complete scan history')
  state.failHistory = false
  state.rows = reference
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.scan-row')).toHaveCount(8)
})
for (const [width, height] of [
  [1600, 1000],
  [1366, 768],
  [1440, 900],
  [1920, 1080],
  [768, 1024],
  [390, 844],
])
  for (const theme of ['light', 'dark']) {
    test(`history layout ${width} ${theme}`, async ({ page }) => {
      await mkdir(evidence, { recursive: true })
      await page.setViewportSize({ width, height })
      await page.addInitScript((v) => localStorage.setItem('marketplace-appearance', v), theme)
      await sourceScanHistoryFixture(page)
      await page.goto('/#admin/technical-metadata/source-systems/42/history')
      await page.getByRole('button', { name: 'View scan activity and lineage history' }).click()
      await expect(page.locator('.scan-row')).toHaveCount(8)
      await page.getByRole('button', { name: 'Toggle details for scan 17', exact: true }).click()
      // The evidence panel has matching visible gaps above and below its background.
      const gaps = await page.locator('.scan-details-row > td').evaluate((cell) => {
        const bounds = cell.getBoundingClientRect()
        const panel = cell.querySelector('.scan-execution-details').getBoundingClientRect()
        return {
          above: panel.top - bounds.top,
          below: bounds.bottom - panel.bottom,
        }
      })
      expect(gaps.above).toBeGreaterThan(0)
      expect(gaps.below).toBeCloseTo(gaps.above, 1)
      const sizes = await page.evaluate(() => ({
        width: document.documentElement.clientWidth,
        scroll: document.documentElement.scrollWidth,
        rows: [...document.querySelectorAll('.scan-row')].map(
          (n) => n.getBoundingClientRect().height,
        ),
      }))
      expect(sizes.scroll).toBeLessThanOrEqual(sizes.width)
      for (const row of sizes.rows) expect(row).toBeLessThanOrEqual(50)
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({ path: `${evidence}/history-${width}-${theme}.png`, fullPage: true })
      await page.reload()
      await expect(page.locator('.scan-details-row')).toHaveCount(0)
    })
  }

test('optional relationship failure cannot block source, history or retry', async ({ page }) => {
  await mkdir(evidence, { recursive: true })
  await sourceScanHistoryFixture(page)
  const errors = []
  page.on('pageerror', () => errors.push('pageerror'))
  await page.route('**/api/source-systems/42/relationship-count', (route) =>
    route.fulfill({ json: { count: null, status: 'unavailable' } }),
  )
  await page.goto('/#admin/technical-metadata/source-systems/42')
  await expect(
    page.getByRole('button', { name: 'Retry relationship count', exact: true }),
  ).toBeVisible()
  await expect(page.getByText('Unavailable', { exact: true })).toBeVisible()
  await page.screenshot({ path: `${evidence}/optional-count-unavailable.png`, fullPage: true })
  await page.route('**/api/source-systems/42/relationship-count', (route) =>
    route.fulfill({ json: { count: 104601, status: 'available' } }),
  )
  await page.getByRole('button', { name: 'Retry relationship count' }).click()
  await expect(
    page.getByRole('button', { name: 'Retry relationship count', exact: true }),
  ).toHaveCount(0)
  await page.goto('/#admin/technical-metadata/source-systems/42/history')
  await page.getByRole('button', { name: 'View scan activity and lineage history' }).click()
  await expect(page.locator('.scan-row')).toHaveCount(8)
  expect(errors).toEqual([])
})

for (const theme of ['light', 'dark']) {
  test(`unavailable relationship count at narrow viewport ${theme}`, async ({ page }) => {
    await mkdir(evidence, { recursive: true })
    await sourceScanHistoryFixture(page)
    await page.setViewportSize({ width: 390, height: 844 })
    await page.emulateMedia({ colorScheme: theme })
    await page.route('**/api/source-systems/42/relationship-count', (route) =>
      route.fulfill({ json: { count: null, status: 'unavailable' } }),
    )
    await page.goto('/#admin/technical-metadata/source-systems/42')
    const retry = page.getByRole('button', { name: 'Retry relationship count', exact: true })
    await expect(retry).toBeVisible()
    await retry.scrollIntoViewIfNeeded()
    await expect(page.getByText('Unavailable', { exact: true })).toBeVisible()
    await page.screenshot({ path: `${evidence}/optional-count-390-${theme}.png`, fullPage: true })
  })
}
