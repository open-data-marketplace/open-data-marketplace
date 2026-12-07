import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'

// Connection checks must retain the current source page and its measured result notification.
for (const [width, theme] of [
  [1440, 'light'],
  [390, 'dark'],
])
  test(`connection feedback stays inline ${width} ${theme}`, async ({ page }) => {
    await sourceScanHistoryFixture(page)
    await page.setViewportSize({ width, height: 900 })
    await page.emulateMedia({ colorScheme: theme })
    let succeed = true
    await page.route('**/api/source-systems/42/connection/test', (route) =>
      route.fulfill({
        json: {
          success: succeed,
          checked_at: '2026-11-28T20:00:00Z',
          latency_ms: 42.4,
          sanitized_message: succeed ? 'Connection succeeded' : 'Connection failed',
        },
      }),
    )
    await page.goto('/#admin/technical-metadata/source-systems/42')
    const heading = page.getByRole('heading', {
      name: 'Unity Catalog robustness 20261113',
      exact: true,
    })
    await expect(heading).toBeVisible()
    // Observe DOM identity and requests so a hidden/remounted hero or a full refresh cannot pass unnoticed.
    await heading.evaluate((node) => (node.dataset.retained = 'true'))
    const reads = []
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/source-systems/42') reads.push(request.url())
    })
    const button = page.getByRole('button', { name: 'Test connection', exact: true })
    await button.click()
    const notice = page.locator('.source-notice')
    await expect(notice).toContainText('Connection successful · 42 ms')
    await expect(heading).toHaveAttribute('data-retained', 'true')
    await expect(page.locator('.source-detail-page')).toHaveAttribute('aria-busy', 'false')
    expect(reads).toEqual([])
    await mkdir('../test-results/connection-test-feedback', { recursive: true })
    await notice.screenshot({
      path: `../test-results/connection-test-feedback/result-${width}-${theme}.png`,
    })
    await page.getByRole('button', { name: 'Dismiss notification' }).click()
    await expect(notice).toHaveCount(0)
    succeed = false
    await button.click()
    await expect(notice).toContainText('Connection failed. Check the saved connection settings.')
    await expect(heading).toHaveAttribute('data-retained', 'true')
    expect(reads).toEqual([])
  })
