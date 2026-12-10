import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

const directory = process.env.E2E_ARTIFACT_DIR ?? '../test-results/extensive-api-review/portal'

test('covers every current API area and documents writes and conditional publication', async ({
  page,
}) => {
  // Use the deployed contract but isolate account and catalogue calls; examples are never submitted.
  await mkdir(directory, { recursive: true })
  const schema = await (await page.request.get('/api/openapi.json')).json()
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/openapi.json') return route.fulfill({ json: schema })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
        },
      })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  for (const width of [1600, 390]) {
    await page.setViewportSize({ width, height: width === 1600 ? 1000 : 844 })
    for (const theme of ['light', 'dark']) {
      await page.goto('/#developer-portal')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const overview = page.locator('.developer-portal__capabilities')
      await expect(overview.getByRole('button')).toHaveCount(9)
      await expect(
        overview.getByRole('button', { name: 'View Lineage API', exact: true }),
      ).toBeVisible()
      await expect(
        overview.getByRole('button', { name: 'View Manual Asset maintenance API', exact: true }),
      ).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: `${directory}/overview-${width}-${theme}.png`, fullPage: true })
      await overview
        .getByRole('button', { name: 'View Manual Asset maintenance API', exact: true })
        .click()
      await page
        .getByRole('navigation', { name: 'API endpoints', exact: true })
        .getByRole('link', { name: 'Create Asset', exact: true })
        .click()
      const request = page.locator('[data-reference-request]')
      await expect(request).toContainText('REPLACE_WITH_SOURCE_CODE')
      await expect(request).toContainText('--data-binary')
      await expect(request).toContainText('"global_asset_name"')
      await expect(request).toContainText('"asset_type": "table"')
      await page.screenshot({
        path: `${directory}/manual-write-${width}-${theme}.png`,
        fullPage: true,
      })
      await page.goto('/#developer-portal?section=guides&guide=publish-product')
      await expect(
        page.getByRole('code').filter({ hasText: 'REPLACE_WITH_OWNER_USERNAME' }).first(),
      ).toBeVisible()
      await expect(page.getByRole('article')).toContainText(
        'draft-only integration keeps an acknowledged draft',
      )
      await expect(page.locator('pre').first()).toContainText('Idempotency-Key: $IDEMPOTENCY_KEY')
      await page.screenshot({
        path: `${directory}/publishing-${width}-${theme}.png`,
        fullPage: true,
      })
    }
  }
  expect(errors).toEqual([])
})
