import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

test('keeps the bottom of settings reachable in short and narrow viewports', async ({ page }) => {
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/settings-scrolling-screenshots'
  await mkdir(directory, { recursive: true })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Morgan',
          email: 'alex@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/admin/semantic-services')
      return route.fulfill({
        json: {
          checked_at: '2026-11-04T12:00:00Z',
          embedding_loaded_in_api: false,
          embedding: {
            state: 'not_configured',
            live: false,
            can_start: false,
            detail: 'No embedding configuration is present.',
          },
          indexing: {
            state: 'stopped',
            live: false,
            can_start: false,
            detail: 'No indexing worker is live.',
          },
          statistics: {
            data_products: 0,
            use_cases: 0,
            business_terms: 0,
            data_issues: 0,
            pending_jobs: 0,
            processing_jobs: 0,
            failed_jobs: 0,
          },
          active_model: null,
          model_revision: null,
          active_workers: 0,
          last_heartbeat_at: null,
          vector_store_ready: false,
        },
      })
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings', exact: true })
  const nav = dialog.getByRole('complementary', { name: 'Settings navigation' })
  await nav.getByRole('button', { name: 'Semantic services', exact: true }).click()
  const semantic = dialog.getByRole('region', { name: 'Semantic services', exact: true })
  const lastChecked = semantic.getByText(/Last checked/)
  await expect(lastChecked).toBeAttached()

  // Wheel scrolling must reveal the final status inside the dialog, not behind its clipped edge.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [1440, 500],
      [1024, 768],
      [390, 844],
      [390, 600],
    ]) {
      await page.setViewportSize({ width, height })
      await semantic.hover()
      await page.mouse.wheel(0, 5000)
      await expect(lastChecked, `${theme} ${width}x${height}`).toBeInViewport()
      await expect(dialog.getByRole('button', { name: 'Close settings' })).toBeInViewport()
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: `${directory}/settings-bottom-${theme}-${width}-${height}.png`,
      })
    }
  }
  await dialog.getByRole('button', { name: 'Close settings' }).click()
  await expect(dialog).not.toBeVisible()
  expect(errors).toEqual([])
})
